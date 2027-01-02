"""Framework-agnostic chat orchestration (no starlette / ms-agent imports).

Responsibilities
----------------
* validate the user message and sanitize the session id
* keep a short in-memory history per session (never persisted to disk)
* normalize backend events into the chat wire protocol
* frame events as Server-Sent Events (SSE)

The LLM backend is injected as a ``ChatBackend`` (an async generator yielding
``tool`` / ``delta`` / ``error`` events), so unit tests can plug in a fake.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import uuid
from typing import Any, AsyncIterator, Callable, Protocol

from ..config import data_home

log = logging.getLogger(__name__)

MAX_MESSAGE_CHARS = 500
MAX_ATTACHMENT_CHARS = 1500
MAX_HISTORY_TURNS = 6
MAX_SESSIONS = 64
DEFAULT_TIMEOUT_S = 150.0
SESSION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
DEFAULT_ATTACHMENT_QUESTION = "我发了一张产品截图，请识别是什么产品，并结合我的持仓和换仓规则帮我看看。"
ATTACHMENT_MARKER = "[用户上传了产品截图，以下为本地 OCR 识别文本（可能有识别误差）]"

TOOL_LABELS: dict[str, str] = {
    "get_portfolio_overview": "查组合概览",
    "list_holdings": "查持仓明细",
    "get_gaps": "查档位缺口",
    "screen_products": "筛候选产品",
    "lookup_product": "查产品",
    "get_lookthrough": "查重仓股穿透",
    "advise_holding": "单品换仓体检",
    "get_holding_advice": "查持仓换仓建议",
    "get_wealth_ranking": "查四渠道安全系数排名",
}


class ChatInputError(ValueError):
    """Bad user input (mapped to HTTP 400 / SSE error code ``bad_request``)."""

    code = "bad_request"


def validate_message(text: Any, *, max_chars: int = MAX_MESSAGE_CHARS) -> str:
    """Return the trimmed message or raise ``ChatInputError``."""
    if not isinstance(text, str):
        raise ChatInputError("消息格式不正确")
    t = text.strip()
    if not t:
        raise ChatInputError("消息不能为空")
    if len(t) > max_chars:
        raise ChatInputError(f"消息过长（最多 {max_chars} 字）")
    return t


def validate_attachment(text: Any, *, max_chars: int = MAX_ATTACHMENT_CHARS) -> str:
    """Validate the optional OCR text attached to a chat turn (empty is allowed)."""
    if text is None:
        return ""
    if not isinstance(text, str):
        raise ChatInputError("附件文本格式不正确")
    t = text.strip()
    if len(t) > max_chars:
        raise ChatInputError(f"截图识别文本过长（最多 {max_chars} 字）")
    return t


def _ocr_hints(att: str) -> str:
    """Extract code / held days / amount from OCR text so small models need not guess."""
    from ..core.resolver import parse_intake

    h = parse_intake(att)
    parts = []
    if h.get("code_hint"):
        parts.append(f"product_code={h['code_hint']}")
    if h.get("held_days") is not None:
        parts.append(f"held_days={h['held_days']}")
    if h.get("amount_cny") is not None:
        parts.append(f"amount_cny={h['amount_cny']}")
    return "；".join(parts)


def compose_user_message(message: str, attachment_text: str = "") -> str:
    """Combine typed question + OCR block + parsed hints for the backend."""
    msg = (message or "").strip()
    att = (attachment_text or "").strip()
    if not att:
        return msg
    question = msg or DEFAULT_ATTACHMENT_QUESTION
    out = f"{question}\n\n{ATTACHMENT_MARKER}\n{att}"
    hints = _ocr_hints(att)
    if hints:
        out += f"\n[OCR 结构化字段] {hints}"
    return out


def sanitize_session_id(value: Any) -> str:
    """Return a safe session id; generate a new one when missing/invalid."""
    if isinstance(value, str) and SESSION_ID_RE.match(value.strip()):
        return value.strip()
    return "s" + uuid.uuid4().hex[:16]


def friendly_tool_name(raw: str) -> str:
    """``invest---list_holdings`` -> ``list_holdings``."""
    name = str(raw or "")
    for sep in ("---", "__", "."):
        if sep in name:
            name = name.split(sep)[-1]
    return name.strip()


class ChatBackend(Protocol):
    """What the engine needs from an LLM backend."""

    name: str

    def describe(self) -> dict[str, Any]:  # pragma: no cover - protocol
        ...

    async def stream(
        self, history: list[dict[str, str]], message: str
    ) -> AsyncIterator[dict[str, Any]]:  # pragma: no cover - protocol
        """Yield normalized events: ``tool`` (start/done), ``delta``, ``error``."""
        ...


class SessionStore:
    """In-memory conversation history keyed by session id (bounded, not persisted)."""

    def __init__(self, max_turns: int = MAX_HISTORY_TURNS, max_sessions: int = MAX_SESSIONS):
        self.max_turns = max_turns
        self.max_sessions = max_sessions
        self._sessions: dict[str, list[dict[str, str]]] = {}

    def history(self, session_id: str) -> list[dict[str, str]]:
        return [dict(m) for m in self._sessions.get(session_id, [])]

    def append_turn(self, session_id: str, user_text: str, assistant_text: str) -> None:
        h = self._sessions.setdefault(session_id, [])
        h.append({"role": "user", "content": user_text})
        h.append({"role": "assistant", "content": assistant_text})
        keep = self.max_turns * 2
        if len(h) > keep:
            del h[:-keep]
        # evict least-recently-created sessions (never the one just written)
        while len(self._sessions) > self.max_sessions and next(iter(self._sessions)) != session_id:
            self._sessions.pop(next(iter(self._sessions)))

    def reset(self, session_id: str) -> None:
        self._sessions.pop(session_id, None)

    def clear(self) -> None:
        self._sessions.clear()

    def __len__(self) -> int:
        return len(self._sessions)


def read_snapshot_safe(path: Any | None = None) -> dict[str, Any]:
    """Read snapshot.json, returning ``{}`` when missing or unreadable."""
    p = path or (data_home() / "snapshot.json")
    try:
        with open(p, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001 - missing snapshot is a normal demo state
        return {}


def sse_encode(event: dict[str, Any]) -> str:
    """Frame one event as a Server-Sent Events ``data:`` line block."""
    return "data: " + json.dumps(event, ensure_ascii=False, separators=(",", ":")) + "\n\n"


class ChatEngine:
    """Orchestrates one chat turn: history -> backend stream -> wire events."""

    def __init__(
        self,
        backend: ChatBackend,
        *,
        store: SessionStore | None = None,
        snapshot_provider: Callable[[], dict[str, Any]] | None = None,
        timeout_s: float = DEFAULT_TIMEOUT_S,
        max_message_chars: int = MAX_MESSAGE_CHARS,
    ):
        self.backend = backend
        self.store = store or SessionStore()
        self.snapshot_provider = snapshot_provider or read_snapshot_safe
        self.timeout_s = timeout_s
        self.max_message_chars = max_message_chars

    # -- snapshot-derived metadata -----------------------------------------
    def _snapshot(self) -> dict[str, Any]:
        try:
            s = self.snapshot_provider() or {}
            return s if isinstance(s, dict) else {}
        except Exception:  # noqa: BLE001
            log.exception("snapshot_provider failed")
            return {}

    def meta(self) -> dict[str, Any]:
        s = self._snapshot()
        m = s.get("meta") or {}
        advice = (s.get("advice") or {}).get("items") or []
        return {
            "ready": bool(s),
            "as_of": m.get("as_of"),
            "mode": m.get("mode"),
            "has_ranking": bool(s.get("ranking")),
            "has_advice": bool(advice),
            "disclaimer": m.get("disclaimer", ""),
        }

    def suggestions(self) -> list[str]:
        s = self._snapshot()
        out = ["我的组合有哪些档位缺口？该补什么候选？"]
        advice = (s.get("advice") or {}).get("items") or []
        if advice:
            first = advice[0] or {}
            pr = first.get("product") or {}
            code = pr.get("product_code")
            days = first.get("held_days")
            if code and days is not None:
                out.append(f"我持有 {code} 已经 {days} 天，要不要换？")
        if s.get("ranking"):
            out.append("R2 理财里安全系数最高的有哪些？")
        out.append("我持仓里的银行理财有哪些？近 1 年收益如何？")
        if s.get("ranking"):
            out.append("R3 综合推荐里有哪些产品？")
        return out[:5]

    def backend_info(self) -> dict[str, Any]:
        try:
            info = self.backend.describe()
        except Exception:  # noqa: BLE001
            info = {"backend": getattr(self.backend, "name", "unknown")}
        return info

    # -- turn ---------------------------------------------------------------
    async def turn(
        self, message: str, session_id: str, attachment_text: str = ""
    ) -> AsyncIterator[dict[str, Any]]:
        """Yield wire events for one user turn.

        ``message`` may be empty when ``attachment_text`` (OCR of a product
        screenshot) is present; the two are composed into one user message.
        """
        user_text = compose_user_message(message, attachment_text)
        if not user_text:
            raise ChatInputError("消息不能为空")
        history = self.store.history(session_id)
        tool_entries: list[dict[str, Any]] = []
        chunks: list[str] = []
        usage = {"prompt_tokens": 0, "completion_tokens": 0}
        err: dict[str, str] | None = None

        yield {"type": "start", "session_id": session_id}

        try:
            async with asyncio.timeout(self.timeout_s):
                async for raw in self.backend.stream(history, user_text):
                    kind = raw.get("type")
                    if kind == "tool":
                        phase = raw.get("phase")
                        name = raw.get("name") or ""
                        label = raw.get("label") or TOOL_LABELS.get(name, name)
                        if phase == "start":
                            entry = {"name": name, "label": label, "ok": None}
                            tool_entries.append(entry)
                            yield {
                                "type": "tool",
                                "phase": "start",
                                "name": name,
                                "label": label,
                                "arguments": raw.get("arguments") or {},
                            }
                        elif phase == "done":
                            ok = bool(raw.get("ok", True))
                            for entry in reversed(tool_entries):
                                if entry["name"] == name and entry["ok"] is None:
                                    entry["ok"] = ok
                                    break
                            yield {"type": "tool", "phase": "done", "name": name, "label": label, "ok": ok}
                    elif kind == "delta":
                        text = raw.get("text") or ""
                        if text:
                            chunks.append(text)
                            yield {"type": "delta", "text": text}
                    elif kind == "usage":
                        # per-LLM-step token accounting from the backend (optional)
                        usage["prompt_tokens"] += int(raw.get("prompt_tokens") or 0)
                        usage["completion_tokens"] += int(raw.get("completion_tokens") or 0)
                    elif kind == "error":
                        err = {"code": str(raw.get("code") or "upstream"), "message": str(raw.get("message") or "Agent 运行失败")}
                        break
        except TimeoutError:
            err = {"code": "timeout", "message": f"本地模型响应超时（>{int(self.timeout_s)} 秒），请重试或换一个更具体的问题"}
        except asyncio.CancelledError:
            # client disconnected: release resources and do not persist a partial turn
            raise
        except Exception as e:  # noqa: BLE001
            log.exception("chat backend failed")
            err = {"code": "upstream", "message": f"Agent 运行异常：{str(e)[:200]}"}

        if err:
            yield {"type": "error", **err}
            return

        reply = "".join(chunks).strip()
        if not reply:
            yield {"type": "error", "code": "empty", "message": "Agent 没有返回内容，请重试"}
            return

        self.store.append_turn(session_id, user_text, reply)
        yield {
            "type": "done",
            "session_id": session_id,
            "reply": reply,
            "tools": tool_entries,
            "meta": self.meta(),
            "usage": usage,
        }
