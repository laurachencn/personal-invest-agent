from __future__ import annotations

import json
import shutil

import pytest


@pytest.fixture()
def mcp_env(sample_snapshot, monkeypatch):
    """Point the MCP server at a temp data home containing snapshot.json."""
    home = sample_snapshot["dir"]
    monkeypatch.setenv("INVEST_AGENT_HOME", str(home))
    from invest_agent import mcp_server

    return mcp_server


def _load(s):
    return json.loads(s)


def test_get_portfolio_overview(mcp_env):
    out = _load(mcp_env.get_portfolio_overview())
    assert out["total_cny"] == 235000.0
    assert out["holding_count"] == 9
    assert out["targets"]
    assert "不构成投资建议" in out["disclaimer"]
    # 工具不泄露持仓明细（概览只给聚合）
    assert "holdings" not in out


def test_list_holdings(mcp_env):
    out = _load(mcp_env.list_holdings())
    assert len(out["holdings"]) == 9
    h = out["holdings"][0]
    for k in ("channel", "product_code", "product_name", "product_type", "risk_bucket", "amount_cny", "weight", "ret_1m", "ret_3m", "ret_6m", "ret_12m", "purchase_status", "data_status"):
        assert k in h


def test_get_gaps(mcp_env):
    out = _load(mcp_env.get_gaps())
    assert out["targets"]
    assert out["gap_candidates"]
    assert "不构成投资建议" in out["disclaimer"]


def test_screen_products(mcp_env):
    out = _load(mcp_env.screen_products("r3", limit=2))
    assert out["risk_bucket"] == "R3"
    assert len(out["items"]) == 2
    assert out["items"][0]["risk_bucket"] == "R3"
    assert "disclaimer" in out and out["disclaimer"]
    # 不存在的档位返回明确错误而不是编造
    err = _load(mcp_env.screen_products("R1"))
    assert "error" in err
    assert "available" in err


def test_screen_products_limit_bounds(mcp_env):
    assert len(_load(mcp_env.screen_products("R2", limit=0))["items"]) >= 1
    assert len(_load(mcp_env.screen_products("R2", limit=999))["items"]) <= 10


def test_lookup_product(mcp_env):
    out = _load(mcp_env.lookup_product("F_BOND_001"))
    assert out["match_count"] >= 1
    assert any(m["where"] == "holding" for m in out["matches"])
    out2 = _load(mcp_env.lookup_product("英伟达"))
    assert any(m["where"] == "look-through" for m in out2["matches"])
    empty = _load(mcp_env.lookup_product(" "))
    assert "error" in empty


def test_get_lookthrough(mcp_env):
    out = _load(mcp_env.get_lookthrough())
    assert out["top_companies"]
    assert "contribution_pct" in out["top_companies"][0]


def test_missing_snapshot_returns_error(mcp_env, tmp_path, monkeypatch):
    monkeypatch.setenv("INVEST_AGENT_HOME", str(tmp_path))
    err = _load(mcp_env.get_portfolio_overview())
    assert "error" in err and "demo" in err.get("hint", "")
    err2 = _load(mcp_env.list_holdings())
    assert "error" in err2


def test_get_gaps_main_gap(mcp_env):
    out = _load(mcp_env.get_gaps())
    assert out["main_gap"]["risk_bucket"] == "R3"
    assert out["main_gap"]["status"] == "低配"
    assert out["main_gap"]["gap"] == max(t["gap"] for t in out["targets"] if t["status"] == "低配")
    assert out["as_of"] == "2026-12-31" and out["mode"] == "fixture"


def test_advise_holding(mcp_env):
    out = _load(mcp_env.advise_holding("W_R2_001", 20))
    assert out["action"] in {"hold", "watch", "switch_candidate", "locked", "maturity_plan", "insufficient_data"}
    assert out["action_label"]
    assert out["product"]["product_code"] == "W_R2_001"
    assert "不构成投资建议" in out["disclaimer"]
    # 歧义/不存在时要求确认，不编造
    miss = _load(mcp_env.advise_holding("不存在的产品XYZ", 10))
    assert "error" in miss or miss.get("need_confirm")
    bad = _load(mcp_env.advise_holding("W_R2_001", -1))
    assert "error" in bad


# --------------------------------------------------------------------------- chat tools (ranking / holding advice)


def _rank_item(code, name, channel, safety, risk="R2", tenor="每日开放"):
    return {
        "product_code": code, "product_name": name, "manager": "测试理财", "tier_key": "A",
        "channel": channel, "risk_level": risk, "tenor": tenor, "product_type": "固定收益类",
        "safety": safety, "ret_12m": 2.7, "perf_pct": 95.0, "rate_value": None, "rate_basis": "",
        "purchase_status": "开放申购",
    }


RANKING_FIX = {
    "as_of": "2027-01-02",
    "method": {"ranking_rule": "安全系数降序；并列时近1年收益分位高者优先"},
    "channels": {"兴银理财官网": {"in_sale": 10, "R2": 8, "R3": 2}, "浦发银行代销": {"in_sale": 5, "R2": 5, "R3": 0}},
    "issuers": [{"manager": "中银理财", "tier_key": "S", "in_sale": 4}],
    "sections": [
        {"risk_level": "R2", "tenor": "每日开放", "items": [
            _rank_item("BOC001", "中银B", "中银理财官网", 92.0),
            _rank_item("BOC002", "中银C", "中银理财官网", 91.0),
            _rank_item("9K810012", "兴银A", "兴银理财官网", 90.0),
        ]},
        {"risk_level": "R2", "tenor": "8-30天", "items": [_rank_item("SPDB01", "浦发A", "浦发银行代销", 89.0, tenor="8-30天")]},
        {"risk_level": "R3", "tenor": "每日开放", "items": [_rank_item("R3A", "R3产品", "兴银理财官网", 78.0, risk="R3")]},
    ],
    "boards": [
        {"channel": "浦发银行代销", "risk_level": "R2", "tenor": "8-30天", "total": 12,
         "items": [_rank_item("SPDB01", "浦发A", "浦发银行代销", 89.0, tenor="8-30天")]},
        {"channel": "兴银理财官网", "risk_level": "R2", "tenor": "每日开放", "total": 30,
         "items": [_rank_item("9K810012", "兴银A", "兴银理财官网", 90.0)]},
    ],
    "disclaimer": "安全系数为个人规则评分，不构成投资建议。",
}

ADVICE_FIX = {
    "items": [{
        "held_days": 60, "action": "switch_candidate", "action_label": "换仓候选",
        "reasons": ["同类同期限近1年收益分位 0.0%（<= 30%）"], "notes": [],
        "product": {"product_code": "9K90055W", "product_name": "兴银产品A", "channel": "兴银理财官网"},
        "peer_stats": {"peer_count": 20, "percentile": 10.0, "peer_median": 1.2},
        "alternatives": [{
            "product_code": "9K43086D", "product_name": "替代A", "short_name": "短A", "risk_level": "R2",
            "tenor_group": "8-30天", "purchase_status": "开放申购", "ret_1m": 0.3, "ret_3m": 1.1,
            "ret_6m": 1.5, "ret_12m": 3.1, "management_fee": 0.05, "sales_fee": 0.1,
            "redemption_fee": 0.0, "custody_fee": 0.03,
        }],
        "disclaimer": "换仓候选不构成投资建议。",
    }],
    "skipped": [],
    "note": "",
}


@pytest.fixture()
def mcp_env_ranked(sample_snapshot, tmp_path, monkeypatch):
    import copy

    snap = copy.deepcopy(sample_snapshot["snap"])
    snap["ranking"] = RANKING_FIX
    snap["advice"] = ADVICE_FIX
    (tmp_path / "snapshot.json").write_text(json.dumps(snap, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setenv("INVEST_AGENT_HOME", str(tmp_path))
    from invest_agent import mcp_server

    return mcp_server


def test_get_wealth_ranking_top_and_limits(mcp_env_ranked):
    out = _load(mcp_env_ranked.get_wealth_ranking(risk_level="r2", limit=2))
    assert [i["product_code"] for i in out["top"][:2]] == ["BOC001", "BOC002"]  # safety desc, deduped
    assert all(i["risk_level"] == "R2" for i in out["top"])
    assert "sections" not in out and "boards" not in out  # compact by default
    assert out["disclaimer"] and "安全系数" in out["ranking_rule"]
    # tenor fuzzy filter ("每日" matches 每日开放) -> cross-channel sections
    out2 = _load(mcp_env_ranked.get_wealth_ranking(tenor="每日"))
    assert len(out2["sections"]) == 2 and all(s["tenor"] == "每日开放" for s in out2["sections"])
    # R3 only
    out3 = _load(mcp_env_ranked.get_wealth_ranking(risk_level="R3"))
    assert [i["product_code"] for i in out3["top"]] == ["R3A"]
    # unknown filters are ignored, not fatal (7B models sometimes guess values)
    out4 = _load(mcp_env_ranked.get_wealth_ranking(risk_level="R2", channel="R2", tenor="3年"))
    assert out4["filters"]["channel"] is None and out4["filters"]["tenor"] is None
    assert {"channel=R2", "tenor=3年"} <= set(out4.get("ignored_filters", []))
    assert out4["top"]
    # by_tenor only when no risk/tenor/channel filter
    out5 = _load(mcp_env_ranked.get_wealth_ranking())
    assert "每日开放" in out5["by_tenor"] and "8-30天" in out5["by_tenor"]
    # limit bounds (with tenor -> sections)
    assert len(_load(mcp_env_ranked.get_wealth_ranking(risk_level="R2", tenor="每日开放", limit=0))["sections"][0]["items"]) == 1
    assert len(_load(mcp_env_ranked.get_wealth_ranking(risk_level="R2", tenor="每日开放", limit=999))["sections"][0]["items"]) == 3


def test_get_wealth_ranking_channel_boards(mcp_env_ranked):
    out = _load(mcp_env_ranked.get_wealth_ranking(risk_level="R2", channel="浦发"))
    assert len(out["boards"]) == 1
    b = out["boards"][0]
    assert b["tenor"] == "8-30天" and b["total"] == 12
    assert b["items"][0]["product_code"] == "SPDB01"
    assert [i["product_code"] for i in out["top"]] == ["SPDB01"]
    # non-existent filter -> explicit note, not invented rows
    none = _load(mcp_env_ranked.get_wealth_ranking(risk_level="R4"))
    assert none["top"] == [] and "没有匹配" in none["note"]


def test_get_wealth_ranking_without_ranking(mcp_env):
    out = _load(mcp_env.get_wealth_ranking())
    assert "error" in out and "hint" in out


def test_get_holding_advice_full_and_filter(mcp_env_ranked):
    out = _load(mcp_env_ranked.get_holding_advice())
    assert out["match_count"] == 1
    it = out["items"][0]
    assert it["product_code"] == "9K90055W" and it["action_label"] == "换仓候选"
    assert it["held_days"] == 60 and it["reasons"]
    assert it["peer_stats"]["peer_count"] == 20
    assert it["alternatives"][0]["product_code"] == "9K43086D"
    assert it["disclaimer"]
    filtered = _load(mcp_env_ranked.get_holding_advice("9k9005"))
    assert filtered["match_count"] == 1
    missing = _load(mcp_env_ranked.get_holding_advice("NOT_EXIST"))
    assert missing["match_count"] == 0 and "hint" in missing


def test_get_holding_advice_without_items(mcp_env):
    out = _load(mcp_env.get_holding_advice())
    assert out["items"] == [] and "hint" in out
