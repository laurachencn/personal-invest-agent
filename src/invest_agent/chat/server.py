"""Local HTTP + SSE server for the chat console (Starlette + uvicorn).

Endpoints (see docs/03-CHAT-AGENT.md for the full contract):

* ``GET  /api/health``          service + backend + snapshot metadata
* ``GET  /api/suggestions``     suggested questions (snapshot-aware)
* ``POST /api/chat``            ``{message, session_id?, stream?, attachment_text?}`` -> SSE or JSON
* ``POST /api/screenshot``      ``{image_base64, filename?}`` -> local OCR text + field hints
* ``POST /api/asr``             ``{audio_base64, format?}`` -> local speech-to-text (faster-whisper)
* ``DELETE /api/session/{sid}`` forget one session's in-memory history
* ``GET  /api/metrics``         turn telemetry: summary + recent turns (``?limit=``)
* ``GET  /metrics``             local observability dashboard (apps/web/metrics.html)
* ``GET  /``                    serves apps/web/index.html (demo page) when present

Local demo only: no auth, binds 127.0.0.1 by default. Do not expose publicly.
"""
from __future__ import annotations

import asyncio
import base64
import binascii
import json
import logging
import re
import time
import uuid
from pathlib import Path
from typing import Any, AsyncIterator

from starlette.applications import Starlette
from starlette.middleware.cors import CORSMiddleware
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response, StreamingResponse
from starlette.routing import Route

from ..config import repo_root
from .engine import (
    MAX_ATTACHMENT_CHARS,
    MAX_ATTACHMENTS,
    MAX_TOTAL_ATTACHMENT_CHARS,
    ChatEngine,
    ChatInputError,
    MAX_MESSAGE_CHARS,
    sanitize_session_id,
    sse_encode,
    validate_attachment,
    validate_attachments,
    validate_message,
)
from .asr import (
    ALLOWED_FORMATS as ASR_FORMATS,
    ASRError,
    ASRUnavailable,
    asr_available,
    asr_model_name,
    transcribe_audio_bytes,
)
from .intake import MAX_IMAGE_BYTES, ScreenshotError, analyze_screenshot, ocr_available
from .telemetry import Telemetry, instrument_turn

log = logging.getLogger(__name__)

SERVICE_NAME = "invest-agent-chat"
LOCK_WAIT_S = 45.0
OCR_TIMEOUT_S = 90.0
ASR_TIMEOUT_S = 120.0
MAX_AUDIO_BYTES = 8 * 1024 * 1024
MAX_AUDIO_BASE64_CHARS = 12 * 1024 * 1024
MIN_AUDIO_BYTES = 240
# SSE keep-alive: iOS WeChat drops a chunked response that stays silent for
# ~1 min, and a local 7B model can think 40-120 s after a tool call.
HEARTBEAT_S = 5.0
METRICS_PAGE_NAME = "metrics.html"
SSE_HEADERS = {
    "Cache-Control": "no-cache, no-transform",
    "X-Accel-Buffering": "no",
    "Connection": "keep-alive",
}
# Resumable turns: a streaming request's turn runs detached from the HTTP
# connection, so an iOS WeChat `request:fail interrupted` can reattach with
# `turn_id` + `since=<last seq>` and get the remaining events without re-running
# the model.
TURN_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
TURN_TTL_S = 300.0
MAX_CACHED_TURNS = 12


def _engine(request: Request) -> ChatEngine:
    return request.app.state.engine


async def health(request: Request) -> JSONResponse:
    engine = _engine(request)
    return JSONResponse(
        {
            "ok": True,
            "service": SERVICE_NAME,
            "backend": engine.backend_info(),
            "snapshot": engine.meta(),
            "limits": {
                "max_message_chars": engine.max_message_chars,
                "max_attachment_chars": MAX_ATTACHMENT_CHARS,
                "max_attachments": MAX_ATTACHMENTS,
                "max_total_attachment_chars": MAX_TOTAL_ATTACHMENT_CHARS,
                "voice_max_bytes": MAX_AUDIO_BYTES,
                "timeout_s": engine.timeout_s,
                "history_turns": engine.store.max_turns,
            },
            "features": {
                "screenshot_ocr": ocr_available(),
                "screenshot_max_bytes": MAX_IMAGE_BYTES,
                "multi_screenshot": True,
                "native_tables": True,
                "voice_input": asr_available(),
                "asr_model": asr_model_name() if asr_available() else "",
                "resumable_turns": True,
                "sse_heartbeat_s": float(getattr(request.app.state, "heartbeat_s", HEARTBEAT_S)),
                "metrics_endpoint": "/api/metrics",
            },
        }
    )


async def suggestions(request: Request) -> JSONResponse:
    engine = _engine(request)
    return JSONResponse({"suggestions": engine.suggestions(), "snapshot": engine.meta()})


async def _read_json(request: Request) -> dict[str, Any] | None:
    try:
        body = await request.json()
    except Exception:  # noqa: BLE001
        return None
    return body if isinstance(body, dict) else None


async def stream_with_heartbeat(
    events: AsyncIterator[dict[str, Any]],
    *,
    heartbeat_s: float = HEARTBEAT_S,
) -> AsyncIterator[str]:
    """Turn wire events into SSE frames, emitting ``: ping`` while silent.

    SSE comments are ignored by both clients (web + mini program) but keep
    the TCP connection busy so mobile network stacks do not drop it.
    """
    queue: asyncio.Queue[Any] = asyncio.Queue()
    end = object()

    async def pump() -> None:
        try:
            async for ev in events:
                queue.put_nowait(ev)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001
            log.exception("SSE stream failed")
            queue.put_nowait(
                {"type": "error", "code": "upstream", "message": f"服务异常：{str(e)[:200]}"}
            )
        finally:
            queue.put_nowait(end)

    task = asyncio.create_task(pump())
    try:
        while True:
            try:
                item = await asyncio.wait_for(queue.get(), timeout=heartbeat_s)
            except TimeoutError:
                yield ": ping\n\n"
                continue
            if item is end:
                break
            yield sse_encode(item)
    finally:
        if not task.done():
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass


def sanitize_turn_id(value: Any) -> str:
    if isinstance(value, str) and TURN_ID_RE.match(value.strip()):
        return value.strip()
    return "t" + uuid.uuid4().hex[:16]


class TurnJob:
    """One chat turn decoupled from the HTTP connection that started it."""

    def __init__(self, turn_id: str) -> None:
        self.turn_id = turn_id
        self.events: list[dict[str, Any]] = []
        self.done = False
        self.created = time.monotonic()
        self.updated = self.created
        self.task: asyncio.Task[Any] | None = None
        self._waiters: set[asyncio.Queue[dict[str, Any] | None]] = set()

    def publish(self, ev: dict[str, Any]) -> None:
        item = dict(ev)
        item["seq"] = len(self.events) + 1
        self.events.append(item)
        self.updated = time.monotonic()
        for q in list(self._waiters):
            q.put_nowait(item)
        if item.get("type") in ("done", "error"):
            self.finish()

    def finish(self) -> None:
        if self.done:
            return
        self.done = True
        for q in list(self._waiters):
            q.put_nowait(None)


class TurnRegistry:
    """Bounded in-memory cache of recent turn jobs (TTL based purge)."""

    def __init__(self, *, max_jobs: int = MAX_CACHED_TURNS, ttl_s: float = TURN_TTL_S) -> None:
        self._jobs: dict[str, TurnJob] = {}
        self._max_jobs = max_jobs
        self._ttl_s = ttl_s

    def get(self, turn_id: str) -> TurnJob | None:
        return self._jobs.get(turn_id) if turn_id else None

    def create(self, turn_id: str) -> TurnJob:
        self._purge()
        job = TurnJob(turn_id)
        self._jobs[turn_id] = job
        while len(self._jobs) > self._max_jobs:
            finished = sorted((j.updated, tid) for tid, j in self._jobs.items() if j.done)
            pool = finished or sorted((j.created, tid) for tid, j in self._jobs.items())
            self._jobs.pop(pool[0][1], None)
        return job

    def _purge(self) -> None:
        now = time.monotonic()
        for tid, j in list(self._jobs.items()):
            limit = self._ttl_s if j.done else self._ttl_s * 4
            if now - j.updated > limit:
                self._jobs.pop(tid, None)

    def __len__(self) -> int:
        return len(self._jobs)


async def job_events(job: TurnJob, since: int = 0) -> AsyncIterator[dict[str, Any]]:
    """Yield a job's events with ``seq > since``, then follow it live."""
    q: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
    job._waiters.add(q)
    try:
        last = max(0, min(int(since or 0), len(job.events)))
        while True:
            # seq is 1-based and contiguous: index ``last`` is the next event
            while len(job.events) > last:
                ev = job.events[last]
                last = int(ev["seq"])
                yield ev
            if job.done:
                return
            await q.get()
    finally:
        job._waiters.discard(q)


async def _run_turn(
    job: TurnJob,
    events: AsyncIterator[dict[str, Any]],
    lock: asyncio.Lock,
) -> None:
    """Consume one engine turn into the job regardless of client connections."""
    try:
        async for ev in events:
            job.publish(ev)
    except asyncio.CancelledError:
        job.publish({"type": "error", "code": "cancelled", "message": "服务正在停止，本轮已取消"})
        raise
    except Exception as e:  # noqa: BLE001
        log.exception("turn producer failed")
        job.publish({"type": "error", "code": "upstream", "message": f"服务异常：{str(e)[:200]}"})
    finally:
        job.finish()
        try:
            lock.release()
        except RuntimeError:
            pass


async def metrics(request: Request) -> JSONResponse:
    tel: Telemetry = request.app.state.telemetry
    try:
        limit = int(request.query_params.get("limit") or 40)
    except ValueError:
        limit = 40
    return JSONResponse(
        {
            "ok": True,
            "summary": tel.summary(),
            "records": tel.recent(limit),
        }
    )


async def metrics_page(request: Request) -> Response:
    path = request.app.state.metrics_page
    if path and Path(path).exists():
        return FileResponse(str(path), media_type="text/html; charset=utf-8")
    return JSONResponse(
        {"ok": True, "service": SERVICE_NAME, "hint": "观测页未安装（apps/web/metrics.html 缺失）；数据在 /api/metrics"}
    )


async def chat(request: Request) -> Response:
    engine = _engine(request)
    body = await _read_json(request)
    if body is None:
        return JSONResponse({"error": "请求体必须是 JSON 对象", "code": "bad_request"}, status_code=400)
    try:
        attachment = validate_attachment(body.get("attachment_text"))
        attachments = validate_attachments(body.get("attachments"))
        if attachment:
            # legacy single-attachment field: keep working alone or before the list
            attachments = [attachment] + [a for a in attachments if a != attachment]
        raw_message = body.get("message", "")
        if isinstance(raw_message, str) and not raw_message.strip() and attachments:
            message = ""
        else:
            message = validate_message(raw_message, max_chars=engine.max_message_chars)
    except ChatInputError as e:
        return JSONResponse({"error": str(e), "code": e.code}, status_code=400)
    session_id = sanitize_session_id(body.get("session_id"))

    accept = request.headers.get("accept", "")
    want_stream = bool(body.get("stream", "application/json" not in accept))

    lock: asyncio.Lock = request.app.state.turn_lock
    wait_s = float(getattr(request.app.state, "lock_wait_s", LOCK_WAIT_S))

    telemetry: Telemetry = request.app.state.telemetry
    model_name = str((engine.backend_info() or {}).get("model") or "")

    def tracked() -> AsyncIterator[dict[str, Any]]:
        return instrument_turn(
            engine.turn(message, session_id, attachment_text="", attachments=attachments),
            telemetry=telemetry,
            session_id=session_id,
            message_chars=len(message or ""),
            has_attachment=bool(attachments),
            attachment_count=len(attachments),
            stream=want_stream,
            model=model_name,
        )

    async def acquire_lock() -> JSONResponse | None:
        try:
            await asyncio.wait_for(lock.acquire(), timeout=wait_s)
        except TimeoutError:
            return JSONResponse(
                {"error": "当前有另一个提问正在生成，请稍候再试", "code": "busy", "session_id": session_id},
                status_code=503,
            )
        return None

    if not want_stream:
        busy = await acquire_lock()
        if busy is not None:
            return busy
        events: list[dict[str, Any]] = []
        try:
            async for ev in tracked():
                events.append(ev)
        finally:
            lock.release()
        final = events[-1] if events else {"type": "error", "code": "empty", "message": "Agent 没有返回内容"}
        if final.get("type") != "done":
            code = str(final.get("code") or "upstream")
            status = 504 if code == "timeout" else (502 if code in ("upstream", "empty") else 400)
            return JSONResponse(
                {"error": final.get("message") or "Agent 运行失败", "code": code, "session_id": session_id},
                status_code=status,
            )
        return JSONResponse(
            {
                "reply": final["reply"],
                "session_id": final["session_id"],
                "tools": final.get("tools") or [],
                "tables": final.get("tables") or [],
                "meta": final.get("meta") or {},
                "usage": final.get("usage") or {},
            }
        )

    # Streaming: turns are resumable. A request with an existing ``turn_id``
    # reattaches to that cached turn (replaying events after ``since``) instead
    # of starting a new model run; a new ``turn_id`` starts a detached turn.
    turn_id = sanitize_turn_id(body.get("turn_id"))
    try:
        since = max(0, int(body.get("since") or 0))
    except (TypeError, ValueError):
        since = 0
    registry: TurnRegistry = request.app.state.turns
    job = registry.get(turn_id)
    if job is None:
        busy = await acquire_lock()
        if busy is not None:
            return busy
        job = registry.create(turn_id)
        effective_since = 0
        job.task = asyncio.create_task(_run_turn(job, tracked(), lock))
    else:
        effective_since = since
    heartbeat_s = float(getattr(request.app.state, "heartbeat_s", HEARTBEAT_S))

    async def gen() -> AsyncIterator[str]:
        async for frame in stream_with_heartbeat(job_events(job, effective_since), heartbeat_s=heartbeat_s):
            yield frame

    return StreamingResponse(gen(), media_type="text/event-stream", headers=SSE_HEADERS)


async def screenshot(request: Request) -> JSONResponse:
    """Run local OCR on a base64 product screenshot and return text + hints."""
    body = await _read_json(request)
    if body is None:
        return JSONResponse({"error": "请求体必须是 JSON 对象", "code": "bad_request"}, status_code=400)
    try:
        result = await asyncio.wait_for(
            asyncio.to_thread(analyze_screenshot, body.get("image_base64"), body.get("filename")),
            timeout=OCR_TIMEOUT_S,
        )
    except ScreenshotError as e:
        return JSONResponse({"error": str(e), "code": e.code}, status_code=e.status)
    except TimeoutError:
        return JSONResponse(
            {"error": f"截图识别超时（>{int(OCR_TIMEOUT_S)} 秒），请重试或改用文字输入", "code": "timeout"},
            status_code=504,
        )
    except Exception:  # noqa: BLE001 - never leak internals; log and degrade
        log.exception("screenshot OCR failed")
        return JSONResponse({"error": "截图识别失败，请改用文字输入", "code": "upstream"}, status_code=502)
    return JSONResponse({"ok": True, **result})


def _decode_audio_base64(raw: Any) -> tuple[bytes | None, JSONResponse | None]:
    """Validate the base64 audio payload; returns (bytes, None) or (None, error response)."""
    if not isinstance(raw, str) or not raw.strip():
        return None, JSONResponse({"error": "语音数据为空", "code": "bad_request"}, status_code=400)
    s = raw.strip()
    if s.startswith("data:"):
        head, _, rest = s.partition(",")
        if ";base64" not in head:
            return None, JSONResponse({"error": "语音数据格式不正确", "code": "bad_request"}, status_code=400)
        s = rest
    s = "".join(s.split())
    if len(s) > MAX_AUDIO_BASE64_CHARS:
        return None, JSONResponse(
            {"error": f"语音过长（最大 {MAX_AUDIO_BYTES // (1024 * 1024)} MB），请控制在 60 秒内", "code": "too_large"},
            status_code=413,
        )
    try:
        data = base64.b64decode(s, validate=True)
    except (binascii.Error, ValueError):
        return None, JSONResponse({"error": "语音数据不是合法的 base64", "code": "bad_request"}, status_code=400)
    if len(data) < MIN_AUDIO_BYTES:
        return None, JSONResponse({"error": "录音太短，请按住多说一会儿", "code": "too_short"}, status_code=400)
    if len(data) > MAX_AUDIO_BYTES:
        return None, JSONResponse(
            {"error": f"语音过长（最大 {MAX_AUDIO_BYTES // (1024 * 1024)} MB），请控制在 60 秒内", "code": "too_large"},
            status_code=413,
        )
    return data, None


async def asr(request: Request) -> JSONResponse:
    """Transcribe a short voice clip locally (faster-whisper) -> plain text for the input box."""
    body = await _read_json(request)
    if body is None:
        return JSONResponse({"error": "请求体必须是 JSON 对象", "code": "bad_request"}, status_code=400)
    data, err_resp = _decode_audio_base64(body.get("audio_base64"))
    if err_resp is not None:
        return err_resp
    fmt = str(body.get("format") or body.get("filename") or "webm").strip().lower().lstrip(".")
    fmt = re.sub(r"[^a-z0-9]", "", fmt)
    if fmt not in ASR_FORMATS:
        return JSONResponse(
            {"error": f"不支持的音频格式：{fmt or '未知'}", "code": "bad_request"},
            status_code=400,
        )
    try:
        text = await asyncio.wait_for(
            asyncio.to_thread(transcribe_audio_bytes, data, fmt, language=str(body.get("language") or "zh")),
            timeout=ASR_TIMEOUT_S,
        )
    except ASRUnavailable as e:
        return JSONResponse({"error": str(e), "code": "asr_unavailable"}, status_code=503)
    except TimeoutError:
        return JSONResponse(
            {"error": f"语音识别超时（>{int(ASR_TIMEOUT_S)} 秒），请缩短录音后重试", "code": "timeout"},
            status_code=504,
        )
    except ASRError as e:
        return JSONResponse({"error": str(e), "code": "asr_failed"}, status_code=502)
    except Exception:  # noqa: BLE001 - never leak internals; log and degrade
        log.exception("asr failed")
        return JSONResponse({"error": "语音识别失败，请改用文字输入", "code": "asr_failed"}, status_code=502)
    text = str(text or "").strip()
    if len(text) > MAX_MESSAGE_CHARS:
        text = text[:MAX_MESSAGE_CHARS]
    if not text:
        return JSONResponse(
            {"error": "没有识别到语音内容，请靠近麦克风再说一次", "code": "no_speech"},
            status_code=422,
        )
    return JSONResponse({"ok": True, "text": text, "chars": len(text), "model": asr_model_name()})


async def session_reset(request: Request) -> JSONResponse:
    sid = sanitize_session_id(request.path_params.get("session_id"))
    _engine(request).store.reset(sid)
    return JSONResponse({"ok": True, "session_id": sid})


async def index_page(request: Request) -> Response:
    path = request.app.state.web_index
    if path and Path(path).exists():
        return FileResponse(str(path), media_type="text/html; charset=utf-8")
    return JSONResponse({"ok": True, "service": SERVICE_NAME, "hint": "见 docs/03-CHAT-AGENT.md"})


def create_app(
    engine: ChatEngine | None = None,
    *,
    web_index: str | Path | None = None,
    telemetry: Telemetry | None = None,
    heartbeat_s: float = HEARTBEAT_S,
    metrics_html: str | Path | None = None,
) -> Starlette:
    """Build the Starlette app. ``engine`` is injectable for tests."""
    if engine is None:
        from .msagent import MsAgentBackend

        engine = ChatEngine(MsAgentBackend())
    if web_index is None:
        candidate = repo_root() / "apps" / "web" / "index.html"
        web_index = candidate if candidate.exists() else None
    if metrics_html is None:
        candidate = repo_root() / "apps" / "web" / METRICS_PAGE_NAME
        metrics_html = candidate if candidate.exists() else None

    routes = [
        Route("/", index_page, methods=["GET"]),
        Route("/metrics", metrics_page, methods=["GET"]),
        Route("/api/health", health, methods=["GET"]),
        Route("/api/suggestions", suggestions, methods=["GET"]),
        Route("/api/metrics", metrics, methods=["GET"]),
        Route("/api/chat", chat, methods=["POST"]),
        Route("/api/screenshot", screenshot, methods=["POST"]),
        Route("/api/asr", asr, methods=["POST"]),
        Route("/api/session/{session_id}", session_reset, methods=["DELETE"]),
    ]
    app = Starlette(routes=routes)
    app.state.engine = engine
    app.state.turn_lock = asyncio.Lock()
    app.state.turns = TurnRegistry()
    app.state.lock_wait_s = LOCK_WAIT_S
    app.state.web_index = web_index
    app.state.metrics_page = metrics_html
    app.state.telemetry = telemetry or Telemetry()
    app.state.heartbeat_s = heartbeat_s
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=["*"],
    )
    return app


def run_server(
    host: str = "127.0.0.1",
    port: int = 8787,
    *,
    model: str | None = None,
    data_dir: str | Path | None = None,
    engine: ChatEngine | None = None,
) -> None:
    """Run the chat server (blocking). Used by ``invest-agent chat-server``."""
    import uvicorn

    from ..config import data_home
    from .engine import read_snapshot_safe
    from .msagent import MsAgentBackend

    page = None
    home = data_home(data_dir)
    for candidate in (home / "index.html", repo_root() / "apps" / "web" / "index.html"):
        if candidate.exists():
            page = candidate
            break
    if engine is None:
        engine = ChatEngine(
            MsAgentBackend(model=model, data_dir=home),
            snapshot_provider=lambda: read_snapshot_safe(home / "snapshot.json"),
        )
    telemetry = Telemetry(home / "logs" / "chat_turns.jsonl")
    app = create_app(engine, web_index=page, telemetry=telemetry)
    print(
        f"个人研究台 · 对话服务  http://{host}:{port}  "
        f"(API: /api/health, /api/chat, /api/metrics; 观测页: /metrics)"
    )
    if host in ("0.0.0.0", "::"):
        print("注意：已绑定所有网卡，仅限可信局域网使用；本服务没有鉴权，不要暴露到公网。")
    uvicorn.run(app, host=host, port=port, log_level="warning")
