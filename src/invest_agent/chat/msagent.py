"""ms-agent backend: drives a local ``LLMAgent`` (agent.yaml + MCP tools) in-process.

Each chat turn gets a fresh ``LLMAgent`` (single-turn semantics), while short
multi-turn history is supplied by the engine as plain user/assistant messages.
Tools are the same local MCP tools used by `invest-agent ask` and `agent.yaml`.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
from contextlib import suppress
from pathlib import Path
from typing import Any, AsyncIterator

from ..config import data_home, load_yaml, repo_root
from .engine import TOOL_LABELS, friendly_tool_name

log = logging.getLogger(__name__)

try:  # pragma: no cover - ms-agent is a hard dependency of the project
    from ms_agent.ui.events import RecordingSink  # noqa: F401  (documented event contract)
except Exception:  # noqa: BLE001
    RecordingSink = None  # type: ignore[assignment]


class _QueueSink:
    """ms-agent event sink -> asyncio.Queue of normalized chat-backend events."""

    def __init__(self, queue: "asyncio.Queue[Any]"):
        self.queue = queue

    def emit(self, event: Any) -> None:
        et = getattr(event, "type", None)
        try:
            if et == "tool_call_started":
                name = friendly_tool_name(getattr(event, "name", ""))
                self.queue.put_nowait(
                    {
                        "type": "tool",
                        "phase": "start",
                        "name": name,
                        "label": TOOL_LABELS.get(name, name),
                        "arguments": _parse_arguments(getattr(event, "arguments", "")),
                    }
                )
            elif et == "tool_call_completed":
                name = friendly_tool_name(getattr(event, "name", ""))
                raw_result = getattr(event, "result", "")
                payload: dict[str, Any] = {
                    "type": "tool",
                    "phase": "done",
                    "name": name,
                    "label": TOOL_LABELS.get(name, name),
                    # ms-agent also marks argument-validation failures / exceptions
                    # via event.error with a plain-text result, so honour both.
                    "ok": not getattr(event, "error", None) and _tool_result_ok(raw_result),
                }
                if payload["ok"] and name in RESULT_FORWARD_TOOLS:
                    parsed = _tool_result_dict(raw_result)
                    if parsed is not None:
                        payload["result"] = parsed
                self.queue.put_nowait(payload)
            elif et == "content_delta":
                text = getattr(event, "text", "") or ""
                if text:
                    self.queue.put_nowait({"type": "delta", "text": text})
            elif et == "turn_completed":
                # one TurnCompleted per LLM step; the engine sums them into the
                # turn's `usage` block (0 when the provider reports no usage)
                usage = getattr(event, "usage", None)
                if usage is not None:
                    self.queue.put_nowait(
                        {
                            "type": "usage",
                            "prompt_tokens": int(getattr(usage, "prompt_tokens", 0) or 0),
                            "completion_tokens": int(getattr(usage, "completion_tokens", 0) or 0),
                        }
                    )
        except Exception:  # noqa: BLE001 - a bad event must never crash the agent task
            log.exception("failed to forward ms-agent event %r", et)


def _parse_arguments(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        data = raw
    else:
        try:
            data = json.loads(raw)
        except Exception:  # noqa: BLE001
            return {"_raw": str(raw)[:120]} if raw else {}
    if not isinstance(data, dict):
        return {"_raw": str(data)[:120]}
    out: dict[str, Any] = {}
    for k, v in list(data.items())[:8]:
        s = str(v)
        out[str(k)] = s if len(s) <= 80 else s[:77] + "..."
    return out


def _tool_result_ok(result: Any) -> bool:
    if isinstance(result, str) and result.lstrip().startswith("execute tool call error"):
        return False
    try:
        data = json.loads(result) if isinstance(result, str) else result
    except Exception:  # noqa: BLE001
        return True
    return not (isinstance(data, dict) and "error" in data)


# Tool results the engine turns into structured wire events (tables/lists).
# Kept small: only whitelisted tools have their full JSON forwarded.
RESULT_FORWARD_TOOLS = {"compare_holdings", "advise_holding", "get_holding_advice"}
MAX_FORWARD_RESULT_CHARS = 80_000


def _tool_result_dict(result: Any) -> dict[str, Any] | None:
    if isinstance(result, dict):
        return result
    if not isinstance(result, str) or len(result) > MAX_FORWARD_RESULT_CHARS:
        return None
    try:
        data = json.loads(result)
    except Exception:  # noqa: BLE001
        return None
    return data if isinstance(data, dict) else None


def _friendly_error(exc: BaseException) -> str:
    s = f"{type(exc).__name__}: {exc}"
    low = s.lower()
    if "11434" in s or "connection" in low or "connect" in low or "ollama" in low or "api connection" in low:
        return "本地模型（Ollama）不可达：请确认已运行 `ollama serve` 且已下载模型（agent.yaml 中的 llm.model）"
    if "mcp" in low:
        return "本地数据工具（MCP）启动失败：请确认已执行 `uv pip install -e .` 且 local/snapshot.json 存在"
    return s[:260]


class MsAgentBackend:
    """Runs agent.yaml through ms-agent's LLMAgent and normalizes its events."""

    name = "ms-agent"

    def __init__(
        self,
        config_path: str | os.PathLike | None = None,
        *,
        model: str | None = None,
        working_dir: str | os.PathLike | None = None,
        data_dir: str | os.PathLike | None = None,
    ):
        self.config_path = Path(config_path or (repo_root() / "agent.yaml"))
        self.working_dir = Path(working_dir or repo_root())
        self.data_dir = Path(data_dir).expanduser().resolve() if data_dir else data_home()
        self.model = model
        try:
            cfg = load_yaml(self.config_path)
            self.configured_model = str((cfg.get("llm") or {}).get("model") or "")
        except Exception:  # noqa: BLE001
            self.configured_model = ""

    def describe(self) -> dict[str, Any]:
        return {
            "backend": self.name,
            "model": self.model or self.configured_model,
            "config": str(self.config_path),
            "data_home": str(self.data_dir),
            "tools": "mcp:invest (local snapshot)",
        }

    def _build_config(self) -> Any:
        from omegaconf import OmegaConf

        overrides: dict[str, Any] = {
            # our engine owns conversation history; do not persist agent session logs
            "session_log": {"enabled": False},
            "compaction": {"enabled": False},
        }
        if self.model:
            overrides["llm"] = {"model": self.model}
        # ms-agent gives MCP child processes a curated env, and its env mapping
        # rejects OmegaConf DictConfig values; pass the data home via argv instead
        # so tools read the same snapshot.json as this server.
        overrides["tools"] = {
            "invest": {"args": ["-m", "invest_agent.mcp_server", "--data-dir", str(self.data_dir)]}
        }
        return OmegaConf.create(overrides)

    async def stream(
        self, history: list[dict[str, str]], message: str
    ) -> AsyncIterator[dict[str, Any]]:
        os.environ.setdefault("OPENAI_API_KEY", "ollama")
        # ms-agent's logger re-reads LOG_LEVEL on every call; hide INFO tool payloads
        # unless the caller explicitly asks for chat debug logs.
        if not os.environ.get("INVEST_CHAT_DEBUG"):
            os.environ["LOG_LEVEL"] = "WARNING"
        logging.getLogger("ms_agent").setLevel(logging.WARNING)

        from ms_agent.agent.loader import AgentLoader
        from ms_agent.llm.utils import Message

        queue: asyncio.Queue[Any] = asyncio.Queue()
        sink = _QueueSink(queue)
        try:
            agent = AgentLoader.build(
                config_dir_or_id=str(self.config_path),
                config=self._build_config(),
                event_sink=sink,
            )
        except Exception as e:  # noqa: BLE001
            yield {"type": "error", "message": _friendly_error(e)}
            return

        msgs = [Message(role="system", content="")]
        for h in history:
            role = h.get("role")
            content = h.get("content")
            if role in ("user", "assistant") and isinstance(content, str) and content:
                msgs.append(Message(role=role, content=content))
        msgs.append(Message(role="user", content=message))

        async def runner() -> None:
            try:
                gen = await agent.run(msgs, stream=True)
                async for _chunk in gen:
                    pass
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001
                log.warning("ms-agent turn failed: %s", e)
                await queue.put({"type": "error", "message": _friendly_error(e)})
            finally:
                await queue.put(None)

        task = asyncio.create_task(runner(), name="invest-chat-turn")
        try:
            while True:
                ev = await queue.get()
                if ev is None:
                    break
                yield ev
        finally:
            if not task.done():
                task.cancel()
                with suppress(asyncio.CancelledError, Exception):
                    await task
