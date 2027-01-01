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
