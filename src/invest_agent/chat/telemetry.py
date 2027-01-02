"""Turn-level telemetry for the local chat server (stdlib only).

Every ``/api/chat`` turn is recorded once, at the end of the turn, with its
outcome, latency, tool calls, sizes and (when the backend reports them) token
usage.  Records stay in a bounded in-memory ring and are appended to
``<data_dir>/logs/chat_turns.jsonl`` so the dashboard survives restarts.

This is deliberately a *local, single-process* observability view — no
Prometheus/OTel dependency, no message text or reply text stored.
"""
from __future__ import annotations

import json
import logging
import threading
import time
import uuid
from collections import Counter, deque
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, AsyncIterator

log = logging.getLogger(__name__)

MAX_RECORDS = 500
TIMELINE_BUCKETS = 30
JSONL_NAME = "chat_turns.jsonl"


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _percentile(values: list[float], q: float) -> int | None:
    if not values:
        return None
    ordered = sorted(values)
    idx = max(0, min(len(ordered) - 1, int(round((len(ordered) - 1) * q))))
    return int(round(ordered[idx]))


@dataclass
class TurnRecord:
    """One chat turn. Never contains the question or the answer text."""

    id: str
    ts: str
    session_id: str
    status: str = "running"  # done | error | cancelled
    error_code: str = ""
    stream: bool = True
    message_chars: int = 0
    has_attachment: bool = False
    attachment_count: int = 0
    tables: int = 0
    elapsed_ms: int = 0
    first_event_ms: int | None = None
    first_token_ms: int | None = None
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    reply_chars: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    model: str = ""

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "TurnRecord":
        known = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in data.items() if k in known})


class Telemetry:
    """Bounded in-memory history + optional append-only JSONL."""

    def __init__(
        self,
        path: str | Path | None = None,
        *,
        max_records: int = MAX_RECORDS,
        bucket_s: int = 60,
    ) -> None:
        self.path = Path(path) if path else None
        self.max_records = max_records
        self.bucket_s = max(1, int(bucket_s))
        self.started_at = _now_iso()
        self._lock = threading.Lock()
        self._records: deque[TurnRecord] = deque(maxlen=max_records)
        self._load()

    # -- persistence --------------------------------------------------------
    def _load(self) -> None:
        if not self.path or not self.path.exists():
            return
        try:
            for line in self.path.read_text(encoding="utf-8").splitlines()[-self.max_records :]:
                line = line.strip()
                if not line:
                    continue
                try:
                    self._records.append(TurnRecord.from_dict(json.loads(line)))
                except Exception:  # noqa: BLE001 - skip a corrupt line, keep going
                    continue
        except Exception:  # noqa: BLE001
            log.warning("could not read telemetry log %s", self.path)

    def record(self, rec: TurnRecord) -> None:
        with self._lock:
            self._records.append(rec)
        if self.path:
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with self.path.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(asdict(rec), ensure_ascii=False) + "\n")
            except Exception:  # noqa: BLE001 - telemetry must never break a turn
                log.warning("could not append telemetry log %s", self.path)

    # -- reads --------------------------------------------------------------
    def recent(self, limit: int = 40) -> list[dict[str, Any]]:
        limit = max(1, min(int(limit), self.max_records))
        with self._lock:
            items = list(self._records)[-limit:]
        return [asdict(r) for r in reversed(items)]  # newest first

    def summary(self) -> dict[str, Any]:
        with self._lock:
            items = list(self._records)
        done = [r for r in items if r.status == "done"]
        errors = [r for r in items if r.status == "error"]
        cancelled = [r for r in items if r.status == "cancelled"]
        finished = done + errors

        tool_total = 0
        tool_ok = 0
        tool_ms: list[float] = []
        by_tool: dict[str, dict[str, Any]] = {}
        for r in items:
            for t in r.tool_calls:
                name = str(t.get("name") or "?")
                ok = bool(t.get("ok", True))
                ms = int(t.get("ms") or 0)
                tool_total += 1
                tool_ok += 1 if ok else 0
                tool_ms.append(ms)
                agg = by_tool.setdefault(name, {"calls": 0, "ok": 0, "fail": 0, "ms": []})
                agg["calls"] += 1
                agg["ok" if ok else "fail"] += 1
                agg["ms"].append(ms)

        error_codes = Counter(r.error_code or "unknown" for r in errors)
        by_model = Counter(r.model or "(default)" for r in items)

        # recent timeline buckets (oldest -> newest) for the bar chart
        now = time.time()
        buckets: list[dict[str, Any]] = []
        for i in range(TIMELINE_BUCKETS - 1, -1, -1):
            start = now - (i + 1) * self.bucket_s
            end = start + self.bucket_s
            cnt = err = 0
            lat: list[float] = []
            for r in items:
                try:
                    ts = datetime.fromisoformat(r.ts).timestamp()
                except Exception:  # noqa: BLE001
                    continue
                if start <= ts < end:
                    cnt += 1
                    if r.status == "error":
                        err += 1
                    lat.append(r.elapsed_ms)
            buckets.append(
                {
                    "start": datetime.fromtimestamp(start).astimezone().isoformat(timespec="seconds"),
                    "count": cnt,
                    "errors": err,
                    "avg_ms": int(sum(lat) / len(lat)) if lat else None,
                }
            )

        return {
            "since": self.started_at,
            "generated_at": _now_iso(),
            "bucket_s": self.bucket_s,
            "turns": {
                "total": len(items),
                "done": len(done),
                "error": len(errors),
                "cancelled": len(cancelled),
                "success_rate": round(len(done) / len(finished), 4) if finished else None,
            },
            "latency_ms": {
                "p50": _percentile([r.elapsed_ms for r in done], 0.5),
                "p90": _percentile([r.elapsed_ms for r in done], 0.9),
                "p95": _percentile([r.elapsed_ms for r in done], 0.95),
                "max": max((r.elapsed_ms for r in items), default=None),
            },
            "first_token_ms": {
                "p50": _percentile([r.first_token_ms for r in done if r.first_token_ms is not None], 0.5),
                "p90": _percentile([r.first_token_ms for r in done if r.first_token_ms is not None], 0.9),
            },
            "tools": {
                "calls": tool_total,
                "ok": tool_ok,
                "fail": tool_total - tool_ok,
                "avg_ms": int(sum(tool_ms) / len(tool_ms)) if tool_ms else None,
                "by_name": {
                    name: {
                        "calls": agg["calls"],
                        "ok": agg["ok"],
                        "fail": agg["fail"],
                        "avg_ms": int(sum(agg["ms"]) / len(agg["ms"])) if agg["ms"] else None,
                    }
                    for name, agg in sorted(by_tool.items(), key=lambda kv: -kv[1]["calls"])
                },
            },
            "errors": dict(error_codes.most_common()),
            "tokens": {
                "prompt": sum(r.prompt_tokens for r in items),
                "completion": sum(r.completion_tokens for r in items),
            },
            "reply_chars": {
                "total": sum(r.reply_chars for r in items),
                "avg": int(sum(r.reply_chars for r in done) / len(done)) if done else None,
            },
            "models": dict(by_model.most_common()),
            "timeline": buckets,
        }


async def instrument_turn(
    events: AsyncIterator[dict[str, Any]],
    *,
    telemetry: Telemetry,
    session_id: str,
    message_chars: int = 0,
    has_attachment: bool = False,
    attachment_count: int = 0,
    stream: bool = True,
    model: str = "",
) -> AsyncIterator[dict[str, Any]]:
    """Pass wire events through unchanged, recording one :class:`TurnRecord`.

    A turn that never yields ``done``/``error`` (client disconnect, cancelled
    request) is recorded as ``cancelled`` so dropped mobile connections show
    up on the dashboard instead of silently disappearing.
    """
    t0 = time.perf_counter()
    rec = TurnRecord(
        id=uuid.uuid4().hex[:8],
        ts=_now_iso(),
        session_id=session_id,
        stream=stream,
        message_chars=message_chars,
        has_attachment=has_attachment,
        attachment_count=int(attachment_count or 0),
        model=model,
    )
    tool_started: dict[str, float] = {}
    finished = False
    try:
        async for ev in events:
            now_ms = (time.perf_counter() - t0) * 1000.0
            if rec.first_event_ms is None:
                rec.first_event_ms = int(now_ms)
            et = ev.get("type")
            if et == "tool":
                name = str(ev.get("name") or "")
                if ev.get("phase") == "start":
                    tool_started[name] = now_ms
                elif ev.get("phase") == "done":
                    st = tool_started.pop(name, None)
                    rec.tool_calls.append(
                        {
                            "name": name,
                            "ok": bool(ev.get("ok", True)),
                            "ms": int(now_ms - st) if st is not None else 0,
                        }
                    )
            elif et == "delta":
                if rec.first_token_ms is None:
                    rec.first_token_ms = int(now_ms)
            elif et == "table":
                rec.tables += 1
            elif et == "done":
                rec.status = "done"
                rec.reply_chars = len(ev.get("reply") or "")
                usage = ev.get("usage") or {}
                rec.prompt_tokens = int(usage.get("prompt_tokens") or 0)
                rec.completion_tokens = int(usage.get("completion_tokens") or 0)
                finished = True
            elif et == "error":
                rec.status = "error"
                rec.error_code = str(ev.get("code") or "upstream")
                finished = True
            yield ev
    finally:
        rec.elapsed_ms = int((time.perf_counter() - t0) * 1000.0)
        if not finished:
            rec.status = "cancelled"
            rec.tool_calls = [
                {"name": name, "ok": True, "ms": int(rec.elapsed_ms - st)}
                for name, st in tool_started.items()
            ] + rec.tool_calls
        telemetry.record(rec)
