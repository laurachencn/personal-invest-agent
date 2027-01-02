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
from .tables import (
    build_advice_table,
    build_compare_table,
    extract_markdown_tables,
    strip_pipe_tables,
    trim_reply_for_table,
)

log = logging.getLogger(__name__)

MAX_MESSAGE_CHARS = 500
MAX_ATTACHMENT_CHARS = 1500
MAX_ATTACHMENTS = 9
MAX_TOTAL_ATTACHMENT_CHARS = 9000
MAX_HISTORY_TURNS = 6
MAX_SESSIONS = 64
DEFAULT_TIMEOUT_S = 150.0
SESSION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
DEFAULT_ATTACHMENT_QUESTION = "我发了一张产品截图，请识别是什么产品，并结合我的持仓和换仓规则帮我看看。"
DEFAULT_MULTI_ATTACHMENT_QUESTION = "我发了产品截图，请识别有哪些产品，并对比它们和推荐候选的 1/3/6/12 个月收益。"
ATTACHMENT_MARKER = "[用户上传了产品截图，以下为本地 OCR 识别文本（可能有识别误差）]"
# Tools whose JSON result is rendered server-side as a native table/list event.
# The model still receives the tool result, but the wire table is deterministic.
TABLE_BUILDERS = {
    "compare_holdings": build_compare_table,
    "advise_holding": build_advice_table,
    "get_holding_advice": build_advice_table,
}
TABLE_FALLBACK_REPLY = "对比结果见下方表格（数据来自本地工具，仅作个人研究记录，不构成投资建议）。"
ADVICE_FALLBACK_REPLY = "换仓候选见下方列表（数据来自本地工具，仅作个人研究记录，不构成投资建议）。"

TOOL_LABELS: dict[str, str] = {
    "get_portfolio_overview": "查组合概览",
    "list_holdings": "查持仓明细",
    "get_gaps": "查档位缺口",
    "screen_products": "筛候选产品",
    "lookup_product": "查产品",
    "get_lookthrough": "查重仓股穿透",
    "advise_holding": "单品换仓体检",
    "compare_holdings": "对比阶段收益",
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


def validate_attachments(
    value: Any,
    *,
    max_count: int = MAX_ATTACHMENTS,
    max_chars: int = MAX_ATTACHMENT_CHARS,
    max_total: int = MAX_TOTAL_ATTACHMENT_CHARS,
) -> list[str]:
    """Validate the optional list of OCR texts (one per screenshot); ``[]`` when absent."""
    if value is None:
        return []
    if not isinstance(value, list):
        raise ChatInputError("附件列表格式不正确")
    if len(value) > max_count:
        raise ChatInputError(f"最多上传 {max_count} 张截图")
    out: list[str] = []
    for item in value:
        text = item.get("text") if isinstance(item, dict) else item
        if isinstance(item, dict) and "text" not in item:
            raise ChatInputError("附件文本格式不正确")
        t = validate_attachment(text, max_chars=max_chars)
        if t:
            out.append(t)
    if sum(len(t) for t in out) > max_total:
        raise ChatInputError(f"截图识别文本合计过长（最多 {max_total} 字），请减少截图数量")
    return out


def _ocr_hints(attachments: list[str]) -> str:
    """Extract code(s) / held days / amount from OCR texts so small models need not guess."""
    from ..core.resolver import extract_products, parse_intake

    texts = [t for t in (attachments or []) if str(t or "").strip()]
    if not texts:
        return ""
    parsed = [parse_intake(t) for t in texts]
    parts: list[str] = []
    if len(texts) == 1:
        h = parsed[0]
        if h.get("code_hint"):
            parts.append(f"product_code={h['code_hint']}")
        if h.get("held_days") is not None:
            parts.append(f"held_days={h['held_days']}")
        if h.get("amount_cny") is not None:
            parts.append(f"amount_cny={h['amount_cny']}")
        return "；".join(parts)

    codes: list[str] = []
    for h in parsed:
        c = h.get("code_hint")
        if c and c not in codes:
            codes.append(c)
    for p in extract_products(texts):
        c = p.get("code")
        if c and c not in codes:
            codes.append(c)
    if codes:
        parts.append("product_codes=" + ",".join(codes[:8]))
    # Multi-screenshot: only emit a global held_days / amount_cny when EVERY
    # screenshot carries the same value. Otherwise a per-image value (e.g. 60
    # days on image 1 only) would be wrongly applied to all products.
    for key in ("held_days", "amount_cny"):
        vals = [h.get(key) for h in parsed]
        if vals and all(v is not None for v in vals) and len(set(vals)) == 1:
            parts.append(f"{key}={vals[0]}")
    parts.append(f"attachment_count={len(texts)}")
    return "；".join(parts)


def _attachment_held_days(attachments: list[str] | None) -> dict[str, int] | None:
    """Map OCR product code -> held days from each screenshot (server-side guard).

    Returns ``None`` when there are no attachments; otherwise a dict (possibly
    empty). Table rendering uses this instead of a model-supplied global
    ``held_days`` so "图中持有 N 天" only appears on the product whose own
    screenshot stated it.
    """
    texts = [str(t).strip() for t in (attachments or []) if str(t or "").strip()]
    if not texts:
        return None
    from ..core.resolver import extract_products, parse_intake

    out: dict[str, int] = {}
    for t in texts:
        h = parse_intake(t)
        days = h.get("held_days")
        if days is None:
            continue
        code = h.get("code_hint") or ""
        if not code:
            found = extract_products([t])
            code = str(found[0].get("code") or "") if found else ""
        if code:
            out[str(code)] = int(days)
    return out


def compose_user_message(
    message: str,
    attachment_text: str = "",
    attachments: list[str] | None = None,
) -> str:
    """Combine typed question + OCR block(s) + parsed hints for the backend."""
    msg = (message or "").strip()
    texts = [str(t).strip() for t in (attachments or []) if str(t or "").strip()]
    if not texts and (attachment_text or "").strip():
        texts = [attachment_text.strip()]
    if not texts:
        return msg
    if len(texts) == 1:
        out = f"{msg or DEFAULT_ATTACHMENT_QUESTION}\n\n{ATTACHMENT_MARKER}\n{texts[0]}"
        hints = _ocr_hints(texts)
        if hints:
            out += f"\n[OCR 结构化字段] {hints}"
        return out
    blocks = []
    for i, t in enumerate(texts, 1):
        blocks.append(f"[图 {i}/{len(texts)}]\n{t}")
    out = f"{msg or DEFAULT_MULTI_ATTACHMENT_QUESTION}\n\n{ATTACHMENT_MARKER}（共 {len(texts)} 张）\n" + "\n\n".join(blocks)
    hints = _ocr_hints(texts)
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


_KNOWN_TOOL_NAMES = frozenset(TOOL_LABELS)
# Bare pseudo call left in the text channel, e.g.
# ``invest---screen_products(bucket="R2", limit=10)`` or ``screen_products(...)``.
_PSEUDO_CALL_RE = re.compile(
    r"^(?:[A-Za-z0-9_]+-{2,})?([a-z][a-z0-9_]*)\s*\((?:[^()]|\([^()]*\))*\)\s*[;.;]?$",
    re.S,
)


def looks_like_tool_call_only(text: str) -> bool:
    """True when the whole reply is a bare tool call instead of an answer.

    Two shapes seen with llama3.1:8b:

    * JSON written into the content channel, e.g.
      ``{"name": "get_gaps", "parameters": {}}`` (reproduced with a bare
      "重试"). Prior to v0.5.6 this only happened on short prompts.
    * Plain-text pseudo call like ``invest---screen_products(bucket="R2",
      limit=10)`` — seen when Ollama silently truncated the prompt for an
      over-long context (10 tool schemas + 3 screenshot OCRs > 4096 tokens),
      so the model lost its tool-calling template and wrote the call as prose.

    Neither is an answer: treat it as a retryable ``bad_reply`` error so it
    never reaches session history as an assistant turn.
    """
    s = str(text or "").strip()
    if s.startswith("```"):
        s = re.sub(r"^```[A-Za-z0-9_-]*\s*|\s*```$", "", s).strip()
    if not s:
        return False
    m = _PSEUDO_CALL_RE.match(s)
    if m and m.group(1) in _KNOWN_TOOL_NAMES:
        return True
    if s[0] not in "{[":
        return False
    try:
        data = json.loads(s)
    except Exception:  # noqa: BLE001
        return False
    items = data if isinstance(data, list) else [data]
    if not items:
        return False
    for item in items:
        if not isinstance(item, dict):
            return False
        if "name" not in item or not any(k in item for k in ("parameters", "arguments")):
            return False
    return True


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
        self,
        message: str,
        session_id: str,
        attachment_text: str = "",
        attachments: list[str] | None = None,
    ) -> AsyncIterator[dict[str, Any]]:
        """Yield wire events for one user turn.

        ``message`` may be empty when ``attachment_text`` / ``attachments`` (OCR
        of product screenshot(s)) is present; they are composed into one user
        message. When the backend finishes ``compare_holdings`` the engine emits
        a deterministic ``table`` event (clients render it natively) and strips
        duplicate pipe-table lines from the reply.
        """
        user_text = compose_user_message(message, attachment_text, attachments)
        if not user_text:
            raise ChatInputError("消息不能为空")
        history = self.store.history(session_id)
        held_map = _attachment_held_days(attachments)
        tool_entries: list[dict[str, Any]] = []
        tables: list[dict[str, Any]] = []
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
                            builder = TABLE_BUILDERS.get(name)
                            if ok and builder is not None and isinstance(raw.get("result"), dict):
                                tbl = builder(
                                    raw["result"],
                                    table_id=f"t{len(tables) + 1}",
                                    held_days_by_code=held_map,
                                )
                                if tbl:
                                    tables.append(tbl)
                                    yield tbl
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
        if looks_like_tool_call_only(reply):
            yield {
                "type": "error",
                "code": "bad_reply",
                "message": "模型这一轮只输出了工具调用、没有给出答案（问题太短或缺少上下文时会出现），请把问题问具体一些后重试",
            }
            return
        if tables:
            # a tool already produced a native table: drop duplicate pipe rows
            reply = strip_pipe_tables(reply, strip_rows=True)
        else:
            # no tool table: convert any pipe table in the prose into a native
            # table event instead of letting raw "| --- |" render as text
            reply, md_tables = extract_markdown_tables(reply, start_id=1)
            for md in md_tables:
                tables.append(md)
                yield md
        if tables:
            reply = trim_reply_for_table(reply)
            if not reply:
                has_compare = any(t.get("kind") == "return_compare" for t in tables)
                reply = TABLE_FALLBACK_REPLY if has_compare else ADVICE_FALLBACK_REPLY
        if not reply:
            yield {"type": "error", "code": "empty", "message": "Agent 没有返回内容，请重试"}
            return

        self.store.append_turn(session_id, user_text, reply)
        yield {
            "type": "done",
            "session_id": session_id,
            "reply": reply,
            "tools": tool_entries,
            "tables": tables,
            "meta": self.meta(),
            "usage": usage,
        }
