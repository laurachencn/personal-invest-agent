"""Local HTTP + SSE server for the chat console (Starlette + uvicorn).

Endpoints (see docs/03-CHAT-AGENT.md for the full contract):

* ``GET  /api/health``          service + backend + snapshot metadata
* ``GET  /api/suggestions``     suggested questions (snapshot-aware)
* ``POST /api/chat``            ``{message, session_id?, stream?, attachment_text?}`` -> SSE or JSON
* ``POST /api/screenshot``      ``{image_base64, filename?}`` -> local OCR text + field hints
* ``DELETE /api/session/{sid}`` forget one session's in-memory history
* ``GET  /api/metrics``         turn telemetry: summary + recent turns (``?limit=``)
* ``GET  /metrics``             local observability dashboard (apps/web/metrics.html)
* ``GET  /``                    serves apps/web/index.html (demo page) when present

Local demo only: no auth, binds 127.0.0.1 by default. Do not expose publicly.
"""
from __future__ import annotations

import asyncio
import json
import logging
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
    sanitize_session_id,
    sse_encode,
    validate_attachment,
    validate_attachments,
    validate_message,
)
from .intake import MAX_IMAGE_BYTES, ScreenshotError, analyze_screenshot, ocr_available
from .telemetry import Telemetry, instrument_turn

log = logging.getLogger(__name__)

SERVICE_NAME = "invest-agent-chat"
LOCK_WAIT_S = 45.0
OCR_TIMEOUT_S = 90.0
# SSE keep-alive: iOS WeChat drops a chunked response that stays silent for
# ~1 min, and a local 7B model can think 40-120 s after a tool call.
HEARTBEAT_S = 5.0
METRICS_PAGE_NAME = "metrics.html"
SSE_HEADERS = {
    "Cache-Control": "no-cache, no-transform",
    "X-Accel-Buffering": "no",
    "Connection": "keep-alive",
}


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
                "timeout_s": engine.timeout_s,
                "history_turns": engine.store.max_turns,
            },
            "features": {
                "screenshot_ocr": ocr_available(),
                "screenshot_max_bytes": MAX_IMAGE_BYTES,
                "multi_screenshot": True,
                "native_tables": True,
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
    try:
        await asyncio.wait_for(lock.acquire(), timeout=wait_s)
    except TimeoutError:
        return JSONResponse(
            {"error": "当前有另一个提问正在生成，请稍候再试", "code": "busy", "session_id": session_id},
            status_code=503,
        )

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

    if not want_stream:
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

    heartbeat_s = float(getattr(request.app.state, "heartbeat_s", HEARTBEAT_S))

    async def gen():
        try:
            async for frame in stream_with_heartbeat(tracked(), heartbeat_s=heartbeat_s):
                yield frame
        finally:
            lock.release()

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
        Route("/api/session/{session_id}", session_reset, methods=["DELETE"]),
    ]
    app = Starlette(routes=routes)
    app.state.engine = engine
    app.state.turn_lock = asyncio.Lock()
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
