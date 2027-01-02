"""Chat engine + HTTP/SSE server tests (no LLM, no network: fake backend)."""
from __future__ import annotations

import asyncio
import json

import pytest
from starlette.testclient import TestClient

from invest_agent.chat.engine import (
    MAX_ATTACHMENT_CHARS,
    MAX_ATTACHMENTS,
    MAX_TOTAL_ATTACHMENT_CHARS,
    ChatEngine,
    ChatInputError,
    SessionStore,
    compose_user_message,
    friendly_tool_name,
    sanitize_session_id,
    sse_encode,
    validate_attachment,
    validate_attachments,
    validate_message,
)
from invest_agent.chat.server import create_app


class FakeBackend:
    name = "fake"

    def __init__(self, events=None, *, delay=0.0, hang=False):
        self.events = events if events is not None else DEFAULT_EVENTS
        self.delay = delay
        self.hang = hang
        self.calls = []

    def describe(self):
        return {"backend": "fake", "model": "fake-1"}

    async def stream(self, history, message):
        self.calls.append({"history": list(history), "message": message})
        if self.hang:
            await asyncio.sleep(5)
            return
        for ev in self.events:
            if self.delay:
                await asyncio.sleep(self.delay)
            yield dict(ev)


DEFAULT_EVENTS = [
    {"type": "tool", "phase": "start", "name": "list_holdings", "label": "查持仓明细", "arguments": {}},
    {"type": "tool", "phase": "done", "name": "list_holdings", "label": "查持仓明细", "ok": True},
    {"type": "delta", "text": "你有 2 只"},
    {"type": "delta", "text": "银行理财。"},
]
SNAP = {
    "meta": {"as_of": "2026-12-31", "mode": "fixture", "disclaimer": "仅供研究，不构成投资建议。"},
    "ranking": {"sections": [], "boards": []},
    "advice": {"items": [{"held_days": 45, "product": {"product_code": "9S65024A"}}]},
}


def make_engine(backend=None, **kw):
    backend = backend or FakeBackend()
    return ChatEngine(backend, snapshot_provider=lambda: SNAP, **kw)


def parse_sse(text: str) -> list[dict]:
    out = []
    for block in text.split("\n\n"):
        for line in block.splitlines():
            if line.startswith("data: "):
                out.append(json.loads(line[6:]))
    return out


# --------------------------------------------------------------------------- unit


def test_validate_message():
    assert validate_message("  hi  ") == "hi"
    for bad in ("", "   ", None, 123, ["x"]):
        with pytest.raises(ChatInputError):
            validate_message(bad)
    with pytest.raises(ChatInputError):
        validate_message("a" * 501)
    assert len(validate_message("a" * 500)) == 500


def test_sanitize_session_id():
    assert sanitize_session_id("abc_123") == "abc_123"
    for bad in (None, "", "../etc", "a" * 65, "has space", 123):
        sid = sanitize_session_id(bad)
        assert sid and sid.startswith("s") and len(sid) <= 64


def test_friendly_tool_name():
    assert friendly_tool_name("invest---list_holdings") == "list_holdings"
    assert friendly_tool_name("get_gaps") == "get_gaps"


def test_sse_encode_is_single_data_block():
    s = sse_encode({"type": "delta", "text": "你好"})
    assert s.startswith("data: ") and s.endswith("\n\n")
    assert json.loads(s[6:].strip())["text"] == "你好"


def test_session_store_trim_and_evict():
    st = SessionStore(max_turns=2, max_sessions=2)
    st.append_turn("a", "u1", "a1")
    st.append_turn("a", "u2", "a2")
    st.append_turn("a", "u3", "a3")
    h = st.history("a")
    assert [m["content"] for m in h] == ["u2", "a2", "u3", "a3"]
    st.append_turn("b", "u", "a")
    st.append_turn("c", "u", "a")
    assert len(st) == 2
    assert st.history("a") == []  # least-recently-created sessions are evicted first
    assert len(st.history("b")) == 2 and len(st.history("c")) == 2
    # the session just written is never evicted, even with max_sessions=1
    st2 = SessionStore(max_turns=2, max_sessions=1)
    st2.append_turn("a", "u1", "a1")
    st2.append_turn("a", "u2", "a2")
    assert len(st2.history("a")) == 4


async def _collect(eng, message, sid, attachment_text="", attachments=None):
    return [e async for e in eng.turn(message, sid, attachment_text=attachment_text, attachments=attachments)]


def test_engine_turn_events_and_history():
    backend = FakeBackend()
    eng = make_engine(backend)
    evs = asyncio.run(_collect(eng, "我持仓里有哪些银行理财？", "sess1"))
    assert evs[0] == {"type": "start", "session_id": "sess1"}
    kinds = [e["type"] for e in evs]
    assert kinds == ["start", "tool", "tool", "delta", "delta", "done"]
    assert evs[1]["label"] == "查持仓明细" and evs[1]["phase"] == "start"
    assert evs[2]["ok"] is True
    done = evs[-1]
    assert done["reply"] == "你有 2 只银行理财。"
    assert done["tools"] == [{"name": "list_holdings", "label": "查持仓明细", "ok": True}]
    assert done["meta"]["as_of"] == "2026-12-31" and done["meta"]["has_ranking"] is True
    assert len(eng.store.history("sess1")) == 2

    # second turn carries the previous user+assistant pair into the backend
    evs2 = asyncio.run(_collect(eng, "再详细点", "sess1"))
    assert evs2[-1]["type"] == "done"
    second = backend.calls[1]
    assert second["message"] == "再详细点"
    assert [(m["role"], m["content"]) for m in second["history"]] == [
        ("user", "我持仓里有哪些银行理财？"),
        ("assistant", "你有 2 只银行理财。"),
    ]


def test_engine_tool_error_is_forwarded_and_marked():
    backend = FakeBackend(
        [
            {"type": "tool", "phase": "start", "name": "screen_products", "label": "筛候选产品"},
            {"type": "tool", "phase": "done", "name": "screen_products", "ok": False},
            {"type": "delta", "text": "工具报错，暂无数据。"},
        ]
    )
    eng = make_engine(backend)
    evs = asyncio.run(_collect(eng, "q", "s"))
    done = evs[-1]
    assert done["type"] == "done"
    assert done["tools"][0]["ok"] is False


def test_engine_backend_error_event_no_history():
    backend = FakeBackend([{"type": "error", "message": "Ollama 不可达"}])
    eng = make_engine(backend)
    evs = asyncio.run(_collect(eng, "q", "s"))
    assert evs[-1]["type"] == "error" and evs[-1]["code"] == "upstream"
    assert eng.store.history("s") == []


def test_engine_empty_reply_is_error():
    backend = FakeBackend([{"type": "tool", "phase": "start", "name": "get_gaps", "label": "查档位缺口"}])
    eng = make_engine(backend)
    evs = asyncio.run(_collect(eng, "q", "s"))
    assert evs[-1]["type"] == "error" and evs[-1]["code"] == "empty"
    assert eng.store.history("s") == []


def test_engine_timeout():
    eng = make_engine(FakeBackend(hang=True), timeout_s=0.05)
    evs = asyncio.run(_collect(eng, "q", "s"))
    assert evs[-1]["type"] == "error" and evs[-1]["code"] == "timeout"
    assert "超时" in evs[-1]["message"]


def test_engine_suggestions_snapshot_aware():
    eng = make_engine()
    s = eng.suggestions()
    assert 3 <= len(s) <= 5
    assert any("9S65024A" in x for x in s)
    assert any("R2" in x for x in s)
    empty = ChatEngine(FakeBackend(), snapshot_provider=lambda: {})
    assert empty.meta()["ready"] is False
    assert len(empty.suggestions()) == 2


# --------------------------------------------------------------------------- server


def make_app_for_test(engine=None):
    return create_app(engine or make_engine(), web_index=None)


def _client(engine=None, **kw):
    app = make_app_for_test(engine)
    return TestClient(app), app


def test_health_and_suggestions():
    client, _ = _client()
    h = client.get("/api/health").json()
    assert h["ok"] is True and h["service"] == "invest-agent-chat"
    assert h["backend"]["model"] == "fake-1"
    assert h["snapshot"]["as_of"] == "2026-12-31"
    assert h["limits"]["max_message_chars"] == 500
    s = client.get("/api/suggestions").json()
    assert s["snapshot"]["has_advice"] is True and s["suggestions"]


def test_root_serves_web_page(tmp_path):
    page = tmp_path / "index.html"
    page.write_text("<!doctype html><title>问一问</title>", encoding="utf-8")
    client = TestClient(create_app(make_engine(), web_index=page))
    r = client.get("/")
    assert r.status_code == 200
    assert "text/html" in r.headers["content-type"]
    assert "问一问" in r.text
    missing = TestClient(create_app(make_engine(), web_index=tmp_path / "nope.html"))
    r2 = missing.get("/")
    assert r2.status_code == 200
    assert r2.json()["service"] == "invest-agent-chat"


def test_chat_sse_stream():
    client, _ = _client()
    r = client.post("/api/chat", json={"message": "我持仓里有哪些银行理财？", "session_id": "abc", "stream": True})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/event-stream")
    evs = parse_sse(r.text)
    assert [e["type"] for e in evs] == ["start", "tool", "tool", "delta", "delta", "done"]
    assert evs[0]["session_id"] == "abc"
    assert evs[-1]["reply"] == "你有 2 只银行理财。"
    assert evs[-1]["meta"]["disclaimer"].startswith("仅供研究")


def test_chat_non_stream_and_session_reset():
    client, _ = _client()
    r = client.post("/api/chat", json={"message": "q1", "session_id": "s9", "stream": False})
    assert r.status_code == 200
    data = r.json()
    assert data["reply"] == "你有 2 只银行理财。"
    assert data["session_id"] == "s9"
    assert data["tools"][0]["name"] == "list_holdings"

    r2 = client.post("/api/chat", json={"message": "q2", "session_id": "s9", "stream": False})
    assert r2.status_code == 200
    r3 = client.delete("/api/session/s9")
    assert r3.json() == {"ok": True, "session_id": "s9"}


def test_chat_stream_false_is_default_for_json_accept():
    client, _ = _client()
    r = client.post("/api/chat", json={"message": "q"}, headers={"accept": "application/json"})
    assert r.status_code == 200 and r.json()["reply"]


@pytest.mark.parametrize(
    "body,status",
    [
        (b"not json", 400),
        (json.dumps([1, 2]).encode(), 400),
        (json.dumps({"message": "   "}).encode(), 400),
        (json.dumps({"message": 123}).encode(), 400),
        (json.dumps({"message": "x" * 501}).encode(), 400),
    ],
)
def test_chat_bad_requests(body, status):
    client, _ = _client()
    r = client.post("/api/chat", content=body, headers={"content-type": "application/json"})
    assert r.status_code == status
    assert r.json()["code"] == "bad_request"


def test_chat_stream_error_event():
    eng = make_engine(FakeBackend([{"type": "error", "message": "Ollama 不可达"}]))
    client, _ = _client(eng)
    r = client.post("/api/chat", json={"message": "q", "stream": True})
    assert r.status_code == 200
    evs = parse_sse(r.text)
    assert evs[-1]["type"] == "error" and evs[-1]["code"] == "upstream"
    assert "Ollama" in evs[-1]["message"]


def test_chat_non_stream_error_status():
    eng = make_engine(FakeBackend([{"type": "error", "message": "boom"}]))
    client, _ = _client(eng)
    r = client.post("/api/chat", json={"message": "q", "stream": False})
    assert r.status_code == 502
    assert r.json()["code"] == "upstream"


def test_chat_busy_when_lock_held():
    app = make_app_for_test()

    async def grab():
        await app.state.turn_lock.acquire()

    async def release():
        app.state.turn_lock.release()

    with TestClient(app) as client:
        app.state.lock_wait_s = 0.05
        client.portal.call(grab)
        try:
            r = client.post("/api/chat", json={"message": "q", "stream": False})
            assert r.status_code == 503
            assert r.json()["code"] == "busy"
        finally:
            client.portal.call(release)


def test_session_id_invalid_is_replaced_not_rejected():
    client, _ = _client()
    r = client.post("/api/chat", json={"message": "q", "session_id": "../../etc", "stream": False})
    assert r.status_code == 200
    assert r.json()["session_id"] != "../../etc"
    assert r.json()["session_id"].startswith("s")


# --------------------------------------------------------------------------- screenshot attachment


def test_attachment_validation_and_compose():
    assert validate_attachment(None) == ""
    assert validate_attachment("  OCR text  ") == "OCR text"
    for bad in (123, ["x"], "a" * (MAX_ATTACHMENT_CHARS + 1)):
        with pytest.raises(ChatInputError):
            validate_attachment(bad)
    assert compose_user_message("看看这个", "") == "看看这个"
    composed = compose_user_message("", "产品代码：9K90055W\n已持有天数 60 天\n持有金额 30,000.00元")
    assert "我发了一张产品截图" in composed
    assert "[用户上传了产品截图" in composed and "9K90055W" in composed
    assert "[OCR 结构化字段] product_code=9K90055W；held_days=60；amount_cny=30000.0" in composed
    plain = compose_user_message("这只怎么样", "我的理财 固定收益类")
    assert "[OCR 结构化字段]" not in plain


def test_engine_turn_with_screenshot_attachment():
    backend = FakeBackend()
    eng = make_engine(backend)
    evs = asyncio.run(
        _collect(eng, "", "s-att", attachment_text="产品代码：9K90055W\n已持有天数 60 天")
    )
    assert evs[-1]["type"] == "done"
    sent = backend.calls[0]["message"]
    assert "我发了一张产品截图" in sent and "9K90055W" in sent
    assert "已持有天数 60 天" in sent
    hist = eng.store.history("s-att")
    assert "9K90055W" in hist[0]["content"]


def test_health_reports_screenshot_feature():
    client, _ = _client()
    h = client.get("/api/health").json()
    assert h["limits"]["max_attachment_chars"] == MAX_ATTACHMENT_CHARS
    assert isinstance(h["features"]["screenshot_ocr"], bool)
    assert h["features"]["screenshot_max_bytes"] > 0


def test_chat_with_attachment_over_http():
    backend = FakeBackend()
    client, _ = _client(make_engine(backend))
    r = client.post(
        "/api/chat",
        json={"message": "", "attachment_text": "产品代码：9K90055W", "stream": False},
    )
    assert r.status_code == 200 and r.json()["reply"]
    assert "9K90055W" in backend.calls[0]["message"]
    r2 = client.post("/api/chat", json={"message": "q", "attachment_text": 123, "stream": False})
    assert r2.status_code == 400 and r2.json()["code"] == "bad_request"
    r3 = client.post(
        "/api/chat",
        json={"message": "q", "attachment_text": "x" * (MAX_ATTACHMENT_CHARS + 1), "stream": False},
    )
    assert r3.status_code == 400


def _png_b64() -> str:
    import base64

    raw = b"\x89PNG\r\n\x1a\n" + b"0" * 24
    return "data:image/png;base64," + base64.b64encode(raw).decode()


def test_screenshot_endpoint_ok(monkeypatch):
    from invest_agent.chat import intake

    monkeypatch.setattr(intake, "ocr_available", lambda: True)
    monkeypatch.setattr(
        intake,
        "ocr_image",
        lambda path: "我的理财\n产品代码：9K90055W\n持有金额 30,000.00元\n已持有天数 60 天",
    )
    client, _ = _client()
    r = client.post("/api/screenshot", json={"image_base64": _png_b64(), "filename": "shot.png"})
    assert r.status_code == 200
    d = r.json()
    assert d["ok"] is True
    assert d["code_hint"] == "9K90055W"
    assert d["held_days"] == 60 and d["amount_cny"] == 30000.0
    assert d["chars"] == len(d["text"]) and d["truncated"] is False
    assert "9K90055W" in d["text"]


def test_screenshot_truncates_long_ocr(monkeypatch):
    from invest_agent.chat import intake

    monkeypatch.setattr(intake, "ocr_available", lambda: True)
    monkeypatch.setattr(intake, "ocr_image", lambda path: "字" * (MAX_ATTACHMENT_CHARS + 50))
    client, _ = _client()
    d = client.post("/api/screenshot", json={"image_base64": _png_b64()}).json()
    assert d["truncated"] is True and d["chars"] == MAX_ATTACHMENT_CHARS + 50
    assert len(d["text"]) == MAX_ATTACHMENT_CHARS


@pytest.mark.parametrize(
    "body,status,code",
    [
        ({"image_base64": ""}, 400, "bad_request"),
        ({"image_base64": "not base64!!"}, 400, "bad_request"),
        ({"image_base64": _png_b64(), "filename": "x.gif"}, 400, "bad_request"),
        ({"image_base64": "A" * 6_000_000}, 413, "too_large"),
    ],
)
def test_screenshot_bad_requests(body, status, code):
    client, _ = _client()
    r = client.post("/api/screenshot", json=body)
    assert r.status_code == status
    assert r.json()["code"] == code


def test_screenshot_ocr_unavailable_and_no_text(monkeypatch):
    from invest_agent.chat import intake

    client, _ = _client()
    monkeypatch.setattr(intake, "ocr_available", lambda: False)
    r = client.post("/api/screenshot", json={"image_base64": _png_b64()})
    assert r.status_code == 503 and r.json()["code"] == "ocr_unavailable"

    monkeypatch.setattr(intake, "ocr_available", lambda: True)
    monkeypatch.setattr(intake, "ocr_image", lambda path: "   ")
    r2 = client.post("/api/screenshot", json={"image_base64": _png_b64()})
    assert r2.status_code == 422 and r2.json()["code"] == "no_text"


# --------------------------------------------------------------------------- heartbeat + telemetry


class SlowBackend(FakeBackend):
    """Yields one tool event, stays silent, then finishes."""

    async def stream(self, history, message):
        self.calls.append({"history": list(history), "message": message})
        yield {"type": "tool", "phase": "start", "name": "get_gaps", "label": "查档位缺口"}
        await asyncio.sleep(0.25)
        yield {"type": "tool", "phase": "done", "name": "get_gaps", "ok": True}
        yield {"type": "delta", "text": "缺口是 R3。"}


def test_sse_heartbeat_keeps_stream_alive_during_silence():
    app = create_app(make_engine(SlowBackend()), web_index=None, heartbeat_s=0.05)
    client = TestClient(app)
    r = client.post("/api/chat", json={"message": "缺口？", "session_id": "hb", "stream": True})
    assert r.status_code == 200
    assert ": ping" in r.text  # SSE comments emitted while the model was silent
    evs = parse_sse(r.text)
    assert [e["type"] for e in evs] == ["start", "tool", "tool", "delta", "done"]
    assert evs[-1]["reply"] == "缺口是 R3。"


def test_stream_with_heartbeat_unit():
    from invest_agent.chat.server import stream_with_heartbeat

    async def events():
        await asyncio.sleep(0.15)
        yield {"type": "done", "reply": "ok", "session_id": "s", "tools": [], "meta": {}}

    async def run():
        return [f async for f in stream_with_heartbeat(events(), heartbeat_s=0.03)]

    frames = asyncio.run(run())
    assert frames[0].startswith(": ping")
    assert frames[-1].startswith("data: ") and '"done"' in frames[-1]


def test_engine_sums_usage_and_done_event_carries_it():
    usage_events = [
        {"type": "usage", "prompt_tokens": 120, "completion_tokens": 8},
        {"type": "usage", "prompt_tokens": 200, "completion_tokens": 40},
        {"type": "delta", "text": "好了"},
    ]
    eng = make_engine(FakeBackend(usage_events))
    evs = asyncio.run(_collect(eng, "q", "s-usage"))
    done = evs[-1]
    assert done["type"] == "done"
    assert done["usage"] == {"prompt_tokens": 320, "completion_tokens": 48}


def test_metrics_endpoint_records_done_and_error_turns():
    ok_backend = FakeBackend(
        [
            {"type": "tool", "phase": "start", "name": "get_gaps", "label": "查档位缺口"},
            {"type": "tool", "phase": "done", "name": "get_gaps", "ok": True},
            {"type": "usage", "prompt_tokens": 100, "completion_tokens": 20},
            {"type": "delta", "text": "没有缺口。"},
        ]
    )
    client, _ = _client(make_engine(ok_backend))
    assert client.post("/api/chat", json={"message": "缺口？", "session_id": "m1"}).status_code == 200
    bad = make_engine(FakeBackend([{"type": "error", "message": "Ollama 不可达"}]))
    client2, _ = _client(bad)
    client2.post("/api/chat", json={"message": "q", "session_id": "m2"})

    # same telemetry instance via app state is per-app; query each
    _, app = client, None
    s1 = client.get("/api/metrics").json()
    assert s1["ok"] is True
    t = s1["summary"]["turns"]
    assert t == {"total": 1, "done": 1, "error": 0, "cancelled": 0, "success_rate": 1.0}
    assert s1["summary"]["tools"]["calls"] == 1 and s1["summary"]["tools"]["ok"] == 1
    assert s1["summary"]["tokens"] == {"prompt": 100, "completion": 20}
    rec = s1["records"][0]
    assert rec["status"] == "done" and rec["session_id"] == "m1"
    assert rec["tool_calls"][0]["name"] == "get_gaps" and rec["tool_calls"][0]["ok"] is True
    assert rec["first_token_ms"] is not None and rec["elapsed_ms"] >= rec["first_token_ms"]
    assert "message" not in rec and "reply" not in rec  # no content is stored

    s2 = client2.get("/api/metrics").json()
    assert s2["summary"]["turns"]["error"] == 1
    assert s2["summary"]["errors"] == {"upstream": 1}
    assert s2["records"][0]["error_code"] == "upstream"
    assert client2.get("/api/metrics?limit=1").json()["records"].__len__() == 1


def test_instrument_turn_marks_cancelled_and_tool_ok():
    from invest_agent.chat.telemetry import Telemetry, instrument_turn

    async def gen():
        yield {"type": "tool", "phase": "start", "name": "get_gaps", "label": "查档位缺口"}
        yield {"type": "delta", "text": "半句"}

    async def run(tel):
        stream = instrument_turn(gen(), telemetry=tel, session_id="c1")
        await stream.__anext__()
        await stream.__anext__()
        await stream.aclose()

    tel = Telemetry()
    asyncio.run(run(tel))
    rec = tel.recent(1)[0]
    assert rec["status"] == "cancelled"
    assert rec["tool_calls"][0]["name"] == "get_gaps"
    assert rec["first_token_ms"] is not None


def test_telemetry_jsonl_persists_and_reloads(tmp_path):
    from invest_agent.chat.telemetry import Telemetry, TurnRecord

    path = tmp_path / "logs" / "chat_turns.jsonl"
    tel = Telemetry(path)
    tel.record(TurnRecord(id="a1", ts="2027-01-02T17:00:00+08:00", session_id="s1", status="done", elapsed_ms=4200, first_token_ms=900, reply_chars=12))
    tel.record(TurnRecord(id="a2", ts="2027-01-02T17:01:00+08:00", session_id="s2", status="error", error_code="timeout", elapsed_ms=150000))
    again = Telemetry(path)
    assert [r["id"] for r in again.recent(10)] == ["a2", "a1"]
    sm = again.summary()
    assert sm["turns"]["total"] == 2 and sm["errors"] == {"timeout": 1}
    assert sm["latency_ms"]["p50"] == 4200 and sm["first_token_ms"]["p50"] == 900
    assert len(sm["timeline"]) == 30


def test_metrics_dashboard_page(tmp_path):
    client, _ = _client()
    r = client.get("/metrics")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
    assert "观测面板" in r.text and "/api/metrics" in r.text
    app = create_app(make_engine(), web_index=None, metrics_html=tmp_path / "missing.html")
    r2 = TestClient(app).get("/metrics")
    assert r2.status_code == 200 and r2.json()["ok"] is True and "hint" in r2.json()
    h = client.get("/api/health").json()
    assert h["features"]["sse_heartbeat_s"] > 0 and h["features"]["metrics_endpoint"] == "/api/metrics"


# --------------------------------------------------------------------------- multi screenshot + native table

COMPARE_RESULT = {
    "as_of": "2027-01-02",
    "groups": [
        {
            "query": "2301222149",
            "matched": True,
            "held_days_known": False,
            "held_days": 0,
            "product": {
                "product_code": "2301222149",
                "product_name": "稳利恒盈6号X款 9个月A",
                "risk_level": "R2",
                "term": "6-12个月",
                "channel": "浦发银行代销",
                "ret_1m": 0.128115,
                "ret_3m": -0.031365,
                "ret_6m": 0.407686,
                "ret_12m": 1.344508,
            },
            "alternatives": [
                {
                    "short_name": "稳添利周盈82号A",
                    "product_code": "9K41082A",
                    "ret_1m": 0.136677,
                    "ret_3m": 0.753918,
                    "ret_6m": 1.254607,
                    "ret_12m": 2.714419,
                    "purchase_status": "开放申购",
                }
            ],
            "missing": "",
        }
    ],
    "disclaimer": "以上为按个人规则自动筛选的研究记录，不构成投资建议或买卖指令。",
}


ADVICE_RESULT = {
    "as_of": "2026-12-31",
    "held_days": 60,
    "action_label": "换仓候选",
    "product": {"product_code": "9K90055W", "product_name": "稳添利双周盈5号"},
    "alternatives": [
        {
            "short_name": "兴银稳添利月盈86号D",
            "product_code": "9K43086D",
            "tenor_group": "8-30天",
            "purchase_status": "开放申购",
            "ret_1m": 0.396679,
            "ret_3m": 1.156924,
            "ret_6m": 1.655838,
            "ret_12m": 3.211426,
        }
    ],
    "disclaimer": "以上为按个人规则自动筛选的研究记录，不构成投资建议或买卖指令。",
}


def test_validate_attachments_limits():
    assert validate_attachments(None) == []
    assert validate_attachments([]) == []
    assert validate_attachments(["  a  ", {"text": "b"}, {"text": "  "}]) == ["a", "b"]
    with pytest.raises(ChatInputError):
        validate_attachments("not-a-list")
    with pytest.raises(ChatInputError):
        validate_attachments([{"no_text": 1}])
    with pytest.raises(ChatInputError):
        validate_attachments(["x"] * (MAX_ATTACHMENTS + 1))
    with pytest.raises(ChatInputError):
        validate_attachments(["x" * (MAX_ATTACHMENT_CHARS + 1)])
    with pytest.raises(ChatInputError):
        validate_attachments(["x" * MAX_ATTACHMENT_CHARS] * 7)
    assert len(validate_attachments(["x" * MAX_ATTACHMENT_CHARS] * 6)) == 6
    assert MAX_TOTAL_ATTACHMENT_CHARS == 9000


def test_compose_multi_attachment_message_and_hints():
    a = "产品名称：稳利恒盈6号X款 9个月A\n产品代码：2301222149\n持有天数 60 天"
    b = "产品名称：稳添利周盈74号G\n产品代码：2301252832"
    msg = compose_user_message("对比一下", "", [a, b])
    assert msg.startswith("对比一下")
    assert "[用户上传了产品截图" in msg and "共 2 张" in msg
    assert "[图 1/2]" in msg and "[图 2/2]" in msg
    assert "product_codes=2301222149,2301252832" in msg
    # only image 1 states held days -> never emit a global held_days for all
    assert "held_days=" not in msg and "attachment_count=2" in msg
    # all images agree -> global held_days / amount_cny are emitted
    c = "产品名称：稳添利周盈74号G\n产品代码：2301252832\n持有天数 60 天"
    same = compose_user_message("对比一下", "", [a, c])
    assert "held_days=60" in same and "attachment_count=2" in same
    one = compose_user_message("", a)
    assert "product_code=2301222149；held_days=60" in one
    assert "[图 1/1]" not in one and "attachment_count" not in one
    # attachments list wins over the legacy single field
    only = compose_user_message("q", "legacy text", [a])
    assert "legacy text" not in only and "2301222149" in only


def test_extract_products_from_multi_ocr():
    from invest_agent.core.resolver import extract_products

    a = "产品名称：稳利恒盈6号X款 9个月A\n产品代码：2301222149\n持有天数 60 天"
    b = "稳添利周盈74号G\n产品代码 2301252832\n持有金额 30,000.00元"
    ps = extract_products([a, b])
    codes = [p["code"] for p in ps]
    assert "2301222149" in codes and "2301252832" in codes
    assert any("稳利恒盈6号X款" in p["name"] for p in ps)
    assert all(p["code"] not in ("30", "30000") for p in ps)
    assert extract_products([a, a]) == extract_products([a])
    assert extract_products([]) == []
    # xingyin-style code token without label
    assert extract_products("稳添利周盈74号G 9K41074G 近1月 0.11%")[0]["code"] == "9K41074G"


def test_engine_emits_native_table_and_strips_pipe_rows():
    events = [
        {"type": "tool", "phase": "start", "name": "compare_holdings", "label": "对比阶段收益"},
        {"type": "tool", "phase": "done", "name": "compare_holdings", "ok": True, "result": COMPARE_RESULT},
        {"type": "delta", "text": "结论：图中产品落后。\n\n| 产品 | 1个月 |\n| --- | --- |\n| A | +1.00% |\n\n建议观察。"},
    ]
    backend = FakeBackend(events)
    eng = make_engine(backend)
    evs = asyncio.run(_collect(eng, "对比", "s-tbl", attachments=["产品代码：2301222149", "产品代码：2301252832"]))
    kinds = [e["type"] for e in evs]
    assert "table" in kinds and kinds.index("table") < kinds.index("delta")
    tbl = evs[kinds.index("table")]
    assert tbl["kind"] == "return_compare" and len(tbl["groups"]) == 1
    assert tbl["groups"][0]["rows"][0]["m1"] == "+0.13%"
    done = evs[-1]
    assert done["type"] == "done" and len(done["tables"]) == 1
    assert "|" not in done["reply"] and "建议观察" in done["reply"]
    sent = backend.calls[0]["message"]
    assert "[图 1/2]" in sent and "product_codes=2301222149,2301252832" in sent


def test_engine_shows_held_days_only_for_the_screenshot_that_stated_it():
    from invest_agent.chat.engine import _attachment_held_days

    atts = [
        "产品名称：稳利恒盈6号X款 9个月A\n产品代码：2301222149\n持有天数 60 天",
        "产品名称：稳添利周盈74号G\n产品代码：2301252832",
    ]
    assert _attachment_held_days(atts) == {"2301222149": 60}
    assert _attachment_held_days(None) is None and _attachment_held_days([]) is None
    result = json.loads(json.dumps(COMPARE_RESULT))
    result["held_days_known"] = True
    result["groups"][0]["held_days_known"] = True
    result["groups"][0]["held_days"] = 60
    g2 = json.loads(json.dumps(result["groups"][0]))
    g2["query"] = "2301252832"
    g2["product"]["product_code"] = "2301252832"
    g2["product"]["product_name"] = "稳添利周盈74号G"
    result["groups"].append(g2)
    events = [
        {"type": "tool", "phase": "start", "name": "compare_holdings", "label": "对比阶段收益"},
        {"type": "tool", "phase": "done", "name": "compare_holdings", "ok": True, "result": result},
        {"type": "delta", "text": "结论：见表格。"},
    ]
    evs = asyncio.run(_collect(make_engine(FakeBackend(events)), "对比", "s-hd", attachments=atts))
    tbl = next(e for e in evs if e["type"] == "table")
    assert "图中持有 60 天" in tbl["groups"][0]["subtitle"]
    assert "图中持有" not in tbl["groups"][1]["subtitle"]
    # without attachments the tool-provided held_days is still used (legacy behavior)
    evs2 = asyncio.run(_collect(make_engine(FakeBackend(events)), "对比", "s-hd2"))
    tbl2 = next(e for e in evs2 if e["type"] == "table")
    assert "图中持有 60 天" in tbl2["groups"][1]["subtitle"]


def test_msagent_tool_sink_marks_validation_errors_and_forwards_result():
    from types import SimpleNamespace

    from invest_agent.chat.msagent import _QueueSink, _tool_result_ok

    assert _tool_result_ok('{"groups": []}') is True
    assert _tool_result_ok('{"error": "x"}') is False
    assert _tool_result_ok("execute tool call error: [invest]compare_holdings, rejected") is False
    q = asyncio.Queue()
    sink = _QueueSink(q)
    # argument-validation failure: error set, non-JSON text -> ok False, no result forwarded
    sink.emit(SimpleNamespace(type="tool_call_completed", name="invest---compare_holdings", result="execute tool call error: rejected", error="execute tool call error: rejected"))
    ev = q.get_nowait()
    assert ev["name"] == "compare_holdings" and ev["ok"] is False and "result" not in ev
    # success: full JSON forwarded for the table builder
    sink.emit(SimpleNamespace(type="tool_call_completed", name="invest---compare_holdings", result=json.dumps(COMPARE_RESULT), error=None))
    ev = q.get_nowait()
    assert ev["ok"] is True and isinstance(ev.get("result"), dict) and ev["result"]["groups"]


def test_engine_table_fallback_when_reply_only_pipe_table():
    events = [
        {"type": "tool", "phase": "start", "name": "compare_holdings", "label": "对比阶段收益"},
        {"type": "tool", "phase": "done", "name": "compare_holdings", "ok": True, "result": COMPARE_RESULT},
        {"type": "delta", "text": "| 产品 | 1个月 |\n| --- | --- |\n| A | +1.00% |"},
    ]
    evs = asyncio.run(_collect(make_engine(FakeBackend(events)), "q", "s-fb"))
    done = evs[-1]
    assert done["type"] == "done"
    assert "对比结果见下方表格" in done["reply"]
    assert len(done["tables"]) == 1


def test_chat_accepts_multi_attachments_and_returns_tables():
    events = [
        {"type": "tool", "phase": "start", "name": "compare_holdings", "label": "对比阶段收益"},
        {"type": "tool", "phase": "done", "name": "compare_holdings", "ok": True, "result": COMPARE_RESULT},
        {"type": "delta", "text": "结论：见表格。"},
    ]
    backend = FakeBackend(events)
    client, _ = _client(make_engine(backend))
    r = client.post(
        "/api/chat",
        json={"message": "", "attachments": [{"text": "产品代码：2301222149"}, {"text": "产品代码：2301252832"}], "stream": False},
    )
    assert r.status_code == 200
    data = r.json()
    assert data["reply"] and len(data["tables"]) == 1
    sent = backend.calls[0]["message"]
    assert "2301222149" in sent and "2301252832" in sent
    # streaming clients also receive the table event
    rs = client.post("/api/chat", json={"message": "", "attachments": ["产品代码：2301222149"], "stream": True})
    assert rs.status_code == 200
    evs = parse_sse(rs.text)
    assert any(e.get("type") == "table" for e in evs) and evs[-1]["type"] == "done"

    r2 = client.post("/api/chat", json={"message": "q", "attachments": ["x"] * (MAX_ATTACHMENTS + 1), "stream": False})
    assert r2.status_code == 400 and r2.json()["code"] == "bad_request"
    r3 = client.post("/api/chat", json={"message": "q", "attachments": "oops", "stream": False})
    assert r3.status_code == 400

    backend2 = FakeBackend()
    client2, _ = _client(make_engine(backend2))
    r4 = client2.post(
        "/api/chat",
        json={"message": "q", "attachment_text": "code-A", "attachments": [{"text": "code-A"}, {"text": "code-B"}], "stream": False},
    )
    assert r4.status_code == 200
    sent2 = backend2.calls[0]["message"]
    assert sent2.count("[图 1/2]") == 1 and "code-A" in sent2 and "code-B" in sent2


def test_health_reports_multi_and_native_tables():
    client, _ = _client()
    h = client.get("/api/health").json()
    assert h["limits"]["max_attachments"] == MAX_ATTACHMENTS
    assert h["limits"]["max_total_attachment_chars"] == MAX_TOTAL_ATTACHMENT_CHARS
    assert h["features"]["multi_screenshot"] is True
    assert h["features"]["native_tables"] is True
    assert h["features"]["resumable_turns"] is True


# --------------------------------------------------------------------------- robustness (v0.5.4)


def test_looks_like_tool_call_only():
    from invest_agent.chat.engine import looks_like_tool_call_only

    assert looks_like_tool_call_only('{"name": "get_gaps", "parameters": {}}')
    assert looks_like_tool_call_only('```json\n{"name": "get_gaps", "arguments": {}}\n```')
    assert looks_like_tool_call_only('[{"name": "a", "parameters": {}}]')
    # v0.5.6：Ollama 截断上下文后模型把工具调用写成纯文本（现场：3 张截图 + screen_products）
    assert looks_like_tool_call_only('```\ninvest---screen_products(bucket="R2", limit=10)\n```')
    assert looks_like_tool_call_only('invest---screen_products(bucket="R2", limit=10)')
    assert looks_like_tool_call_only('compare_holdings(products=["9K90055W", "9S65024A"])')
    assert looks_like_tool_call_only('```python\nadvise_holding(product="9K90055W")\n```')
    assert not looks_like_tool_call_only('建议调用 screen_products 查一下 R2 候选')
    assert not looks_like_tool_call_only('not_a_tool(some_arg=1)')
    assert not looks_like_tool_call_only('结论：screen_products(bucket="R2")')
    assert not looks_like_tool_call_only('结论：{"name": "x", "parameters": {}}')
    assert not looks_like_tool_call_only('{"name": "x"}')
    assert not looks_like_tool_call_only('{"a": 1}')
    assert not looks_like_tool_call_only("正常回答")
    assert not looks_like_tool_call_only("")


def test_engine_bare_tool_call_json_is_retryable_error_and_not_saved():
    events = [{"type": "delta", "text": '{"name": "get_gaps", "parameters": {}}'}]
    eng = make_engine(FakeBackend(events))
    evs = asyncio.run(_collect(eng, "重试", "s-leak"))
    assert evs[-1]["type"] == "error"
    assert evs[-1]["code"] == "bad_reply"
    assert "工具调用" in evs[-1]["message"]
    assert eng.store.history("s-leak") == []


def test_engine_pseudo_text_tool_call_is_retryable_error_and_not_saved():
    events = [
        {"type": "delta", "text": "```\n"},
        {"type": "delta", "text": 'invest---screen_products(bucket="R2", limit=10)'},
        {"type": "delta", "text": "\n```"},
    ]
    eng = make_engine(FakeBackend(events))
    evs = asyncio.run(_collect(eng, "帮我看看这几个产品按年化收益排序", "s-pseudo"))
    assert evs[-1]["type"] == "error"
    assert evs[-1]["code"] == "bad_reply"
    assert eng.store.history("s-pseudo") == []


def test_engine_converts_pipe_table_to_native_table_without_tool_table():
    reply = (
        "结论：低配 R3 档位缺口 15.24%。\n\n"
        "缺口：\n\n"
        "| 目标% | 当前% | 缺口pp | 状态 |\n"
        "| --- | --- | --- | --- |\n"
        "| 25.0 | 9.76 | 15.24 | 低配 |"
    )
    eng = make_engine(FakeBackend([{"type": "delta", "text": reply}]))
    evs = asyncio.run(_collect(eng, "缺口？", "s-md"))
    kinds = [e["type"] for e in evs]
    assert "table" in kinds and kinds[-1] == "done"
    tbl = evs[kinds.index("table")]
    assert tbl["kind"] == "markdown" and tbl["title"] == "缺口"
    assert [c["label"] for c in tbl["columns"]] == ["目标%", "当前%", "缺口pp", "状态"]
    done = evs[-1]
    assert len(done["tables"]) == 1
    assert "|" not in done["reply"] and "结论" in done["reply"]
    # history stores the stripped prose, not the raw pipe table
    hist = eng.store.history("s-md")
    assert "|" not in hist[-1]["content"]


def test_stream_events_have_seq_and_resume_replays_without_rerun():
    backend = FakeBackend()
    client, _ = _client(make_engine(backend))
    body = {"message": "我持仓里有哪些银行理财？", "session_id": "s-res", "stream": True, "turn_id": "tResumeA"}
    r = client.post("/api/chat", json=body)
    assert r.status_code == 200
    evs = parse_sse(r.text)
    assert [e["seq"] for e in evs] == list(range(1, len(evs) + 1))
    assert evs[-1]["type"] == "done"
    assert len(backend.calls) == 1

    # reattach with since=2 -> only events after seq 2, model is NOT run again
    r2 = client.post("/api/chat", json={**body, "since": 2})
    assert r2.status_code == 200
    evs2 = parse_sse(r2.text)
    assert [e["seq"] for e in evs2] == list(range(3, len(evs) + 1))
    assert evs2[-1]["type"] == "done" and evs2[-1]["reply"] == "你有 2 只银行理财。"
    assert len(backend.calls) == 1

    # since=0 replays the whole cached turn again
    evs3 = parse_sse(client.post("/api/chat", json=body).text)
    assert evs3[0]["seq"] == 1 and len(evs3) == len(evs)
    assert len(backend.calls) == 1

    # a brand-new turn_id ignores a stale `since` (starts at seq 1)
    evs4 = parse_sse(client.post("/api/chat", json={**body, "turn_id": "tFreshB", "since": 5}).text)
    assert evs4[0]["seq"] == 1 and evs4[-1]["type"] == "done"
    assert len(backend.calls) == 2


def test_turn_job_resume_after_consumer_disconnect():
    from invest_agent.chat.server import TurnJob, _run_turn, job_events

    async def run():
        lock = asyncio.Lock()
        await lock.acquire()
        job = TurnJob("tDetach")

        async def events():
            yield {"type": "start", "session_id": "s"}
            await asyncio.sleep(0.05)
            yield {"type": "delta", "text": "a"}
            await asyncio.sleep(0.05)
            yield {"type": "delta", "text": "b"}
            yield {"type": "done", "reply": "ab", "session_id": "s", "tools": [], "tables": [], "meta": {}, "usage": {}}

        producer = asyncio.create_task(_run_turn(job, events(), lock))
        it = job_events(job, 0)
        first = await anext(it)
        assert first["type"] == "start" and first["seq"] == 1
        await it.aclose()  # client disconnects mid-stream
        await asyncio.wait_for(producer, timeout=2)
        assert job.done and not lock.locked()
        assert [e["type"] for e in job.events] == ["start", "delta", "delta", "done"]

        resumed = [e async for e in job_events(job, 1)]
        assert [e["seq"] for e in resumed] == [2, 3, 4]
        assert resumed[-1]["type"] == "done" and resumed[-1]["reply"] == "ab"

    asyncio.run(run())


def test_chat_stream_with_error_event_keeps_seq():
    eng = make_engine(FakeBackend([{"type": "error", "message": "Ollama 不可达"}]))
    client, app = _client(eng)
    r = client.post("/api/chat", json={"message": "q", "stream": True, "turn_id": "tErr1"})
    evs = parse_sse(r.text)
    assert evs[-1]["type"] == "error" and evs[-1]["seq"] == len(evs)
    job = app.state.turns.get("tErr1")
    assert job is not None and job.done and not app.state.turn_lock.locked()


def test_engine_renders_advice_table_and_strips_pipe_dump():
    events = [
        {"type": "tool", "phase": "start", "name": "advise_holding", "label": "单品换仓体检"},
        {"type": "tool", "phase": "done", "name": "advise_holding", "ok": True, "result": ADVICE_RESULT},
        {
            "type": "delta",
            "text": (
                "结论：换仓候选 · as_of 2026-12-31。\n\n"
                "理由：同类同期限近1年收益分位 0.0%。\n\n"
                "替代候选：兴银理财稳添利月盈86号D | R2 | 8-30天 | 0.396679 | 1.156924 | 1.655838 | 3.211426 | 开放申购 | 0.05 | 0.1 | 0.03 | 0.0\n\n"
                "声明：以上为按个人规则自动筛选的研究记录，不构成投资建议或买卖指令。"
            ),
        },
    ]
    eng = make_engine(FakeBackend(events))
    evs = asyncio.run(_collect(eng, "我持有 9K90055W 已经 60 天，要不要换？", "s-adv", attachments=["产品代码 9K90055W\n持有天数 60 天"]))
    tbls = [e for e in evs if e["type"] == "table"]
    assert len(tbls) == 1 and tbls[0]["kind"] == "advice"
    assert tbls[0]["groups"][0]["rows"][0]["annual"] == "+3.21%"
    done = evs[-1]
    assert done["type"] == "done" and len(done["tables"]) == 1
    assert "|" not in done["reply"] and "0.396679" not in done["reply"] and "净值" not in done["reply"]
    assert "结论：换仓候选" in done["reply"] and "理由：" in done["reply"]
    assert "替代候选：兴银理财稳添利月盈86号D" not in done["reply"]


def test_engine_advice_table_fallback_reply_and_get_holding_advice():
    events = [
        {"type": "tool", "phase": "start", "name": "get_holding_advice", "label": "查持仓换仓建议"},
        {
            "type": "tool",
            "phase": "done",
            "name": "get_holding_advice",
            "ok": True,
            "result": {
                "as_of": "2026-12-31",
                "items": [
                    {
                        "product_code": "9S65024A",
                        "product_name": "丰利逸动11个月持有期2A",
                        "held_days": 45,
                        "action_label": "锁定期",
                        "alternatives": [
                            {"short_name": "稳利恒盈K 12个月B", "product_code": "9K218110",
                             "purchase_status": "开放申购", "ret_12m": 5.081672}
                        ],
                    }
                ],
                "disclaimer": "仅供个人研究记录，不构成投资建议。",
            },
        },
        {"type": "delta", "text": "结论：锁定期。\n" + "替代候选：" + "A | B | C | D"},
    ]
    evs = asyncio.run(_collect(make_engine(FakeBackend(events)), "我持仓里哪些要换？", "s-ha"))
    tbl = next(e for e in evs if e["type"] == "table")
    assert tbl["kind"] == "advice" and "锁定期" in tbl["groups"][0]["subtitle"]
    done = evs[-1]
    assert "|" not in done["reply"] and "结论：锁定期" in done["reply"]
    # reply only a pipe dump -> generic advice fallback text
    events2 = [events[0], events[1], {"type": "delta", "text": "A | B | C | D"}]
    done2 = asyncio.run(_collect(make_engine(FakeBackend(events2)), "q", "s-ha2"))[-1]
    assert done2["type"] == "done" and "见下方列表" in done2["reply"]


def test_msagent_forwards_advice_tool_results():
    from types import SimpleNamespace

    from invest_agent.chat.msagent import _QueueSink

    q = asyncio.Queue()
    sink = _QueueSink(q)
    sink.emit(SimpleNamespace(type="tool_call_completed", name="invest---advise_holding",
                              result=json.dumps(ADVICE_RESULT), error=None))
    ev = q.get_nowait()
    assert ev["name"] == "advise_holding" and ev["ok"] is True
    assert isinstance(ev.get("result"), dict) and ev["result"]["alternatives"]


def test_asr_endpoint_transcribes_and_validates(monkeypatch):
    import base64

    from invest_agent.chat import server as chat_server

    calls = {}

    def fake_transcribe(data, fmt="webm", *, language="zh"):
        calls.update({"size": len(data), "fmt": fmt, "language": language})
        return "我持有 9K90055W 已经 60 天，要不要换？"

    monkeypatch.setattr(chat_server, "transcribe_audio_bytes", fake_transcribe)
    client, _ = _client()
    audio = b"ID3" + b"\x00" * 400
    b64 = base64.b64encode(audio).decode()
    r = client.post("/api/asr", json={"audio_base64": b64, "format": "mp3"})
    assert r.status_code == 200
    d = r.json()
    assert d["ok"] is True and "9K90055W" in d["text"] and d["chars"] == len(d["text"])
    assert calls == {"size": len(audio), "fmt": "mp3", "language": "zh"}
    # data-url prefix and whitespace in base64 are tolerated
    r2 = client.post("/api/asr", json={"audio_base64": "data:audio/webm;base64," + b64, "format": "webm"})
    assert r2.status_code == 200 and calls["fmt"] == "webm"
    # validation: missing / non-string / bad base64 / too short / unsupported format
    for body, code in [
        ({"audio_base64": ""}, "bad_request"),
        ({"audio_base64": 123}, "bad_request"),
        ({"audio_base64": "!!!not-base64!!!"}, "bad_request"),
        ({"audio_base64": base64.b64encode(b"abc").decode()}, "too_short"),
        ({"audio_base64": b64, "format": "exe"}, "bad_request"),
    ]:
        rr = client.post("/api/asr", json=body)
        assert rr.status_code == 400, (body, rr.text)
        assert rr.json()["code"] == code


def test_asr_endpoint_error_mapping(monkeypatch):
    import base64

    from invest_agent.chat import server as chat_server

    b64 = base64.b64encode(b"OggS" + b"\x00" * 400).decode()
    client, _ = _client()

    monkeypatch.setattr(chat_server, "transcribe_audio_bytes",
                        lambda *a, **k: (_ for _ in ()).throw(chat_server.ASRUnavailable("未安装")))
    r = client.post("/api/asr", json={"audio_base64": b64, "format": "ogg"})
    assert r.status_code == 503 and r.json()["code"] == "asr_unavailable"

    monkeypatch.setattr(chat_server, "transcribe_audio_bytes", lambda *a, **k: "")
    r = client.post("/api/asr", json={"audio_base64": b64, "format": "ogg"})
    assert r.status_code == 422 and r.json()["code"] == "no_speech"

    monkeypatch.setattr(chat_server, "transcribe_audio_bytes",
                        lambda *a, **k: (_ for _ in ()).throw(chat_server.ASRError("decode failed")))
    r = client.post("/api/asr", json={"audio_base64": b64, "format": "ogg"})
    assert r.status_code == 502 and r.json()["code"] == "asr_failed"


def test_health_reports_voice_feature(monkeypatch):
    from invest_agent.chat import server as chat_server

    monkeypatch.setattr(chat_server, "asr_available", lambda: True)
    monkeypatch.setattr(chat_server, "asr_model_name", lambda: "small")
    client, _ = _client()
    h = client.get("/api/health").json()
    assert h["features"]["voice_input"] is True
    assert h["features"]["asr_model"] == "small"
    assert h["limits"]["voice_max_bytes"] > 0


def test_asr_module_helpers(monkeypatch):
    from invest_agent.chat import asr as asr_mod

    monkeypatch.setenv("INVEST_ASR_MODEL", "base")
    assert asr_mod.asr_model_name() == "base"
    monkeypatch.delenv("INVEST_ASR_MODEL", raising=False)
    assert asr_mod.asr_model_name() == asr_mod.DEFAULT_MODEL
    assert asr_mod.transcribe_audio_bytes(b"") == ""
    assert "mp3" in asr_mod.ALLOWED_FORMATS and "webm" in asr_mod.ALLOWED_FORMATS


def test_web_template_wires_voice_input_and_advice_table():
    from invest_agent.config import repo_root

    tpl = (repo_root() / "apps" / "web" / "template.html").read_text(encoding="utf-8")
    for needle in ("chatMicBtn", "chatVoiceBar", "/api/asr", "audio_base64", "MediaRecorder", "getUserMedia", "voice_input", "renderChatTable"):
        assert needle in tpl, needle
