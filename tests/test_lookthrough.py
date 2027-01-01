from __future__ import annotations

import pandas as pd

from invest_agent.data import lookthrough as lt


def test_fetch_lookthrough_math(monkeypatch, tmp_path):
    holdings = pd.DataFrame(
        {
            "product_code": ["F1", "F2", "W1"],
            "product_name": ["基金一", "基金二", "银行理财"],
            "amount_cny": [60.0, 20.0, 20.0],
        }
    )
    funds = pd.DataFrame({"code": ["F1", "F2", "F3"]})

    calls = []

    def fake_fetch(code, cache_dir):
        calls.append(code)
        if code == "F1":
            return "2026年3季度", [
                {"stock_code": "NVDA", "stock_name": "英伟达", "weight_pct": 10.0},
                {"stock_code": "AAPL", "stock_name": "苹果", "weight_pct": 5.0},
            ]
        if code == "F2":
            return "2026年3季度", [
                {"stock_code": "NVDA", "stock_name": "英伟达", "weight_pct": 8.0},
            ]
        return None

    monkeypatch.setattr(lt, "_fetch_one", fake_fetch)
    out = lt.fetch_lookthrough(holdings, funds, tmp_path)

    # 仅公募基金持仓参与穿透
    assert calls == ["F1", "F2"]
    top = {c["stock_code"]: c for c in out["top_companies"]}
    # F1 占比 60% × 10% = 6%；F2 占比 20% × 8% = 1.6%；合计 7.6%
    assert top["NVDA"]["contribution_pct"] == 7.6
    assert sorted(top["NVDA"]["via_funds"]) == ["F1", "F2"]
    assert top["AAPL"]["contribution_pct"] == 3.0
    # 降序
    assert out["top_companies"][0]["stock_code"] == "NVDA"
    assert out["report_periods"] == ["2026年3季度"]
    assert out["skipped"] == []
    assert "估算" in out["note"]


def test_fetch_lookthrough_skips_unavailable(monkeypatch, tmp_path):
    holdings = pd.DataFrame(
        {"product_code": ["F1"], "product_name": ["基金一"], "amount_cny": [100.0]}
    )
    funds = pd.DataFrame({"code": ["F1"]})
    monkeypatch.setattr(lt, "_fetch_one", lambda code, cache_dir: None)
    out = lt.fetch_lookthrough(holdings, funds, tmp_path)
    assert out["top_companies"] == []
    assert out["skipped"][0]["product_code"] == "F1"
    assert out["skipped"][0]["reason"] == "未取到披露持仓"


def test_fetch_lookthrough_no_fund_holdings(tmp_path):
    holdings = pd.DataFrame(
        {"product_code": ["W1"], "product_name": ["理财"], "amount_cny": [100.0]}
    )
    funds = pd.DataFrame({"code": ["F1"]})
    out = lt.fetch_lookthrough(holdings, funds, tmp_path)
    assert out["top_companies"] == [] and "没有可穿透" in out["note"]


def test_fetch_lookthrough_max_funds(monkeypatch, tmp_path):
    holdings = pd.DataFrame(
        {
            "product_code": ["F1", "F2", "F3"],
            "product_name": ["一", "二", "三"],
            "amount_cny": [50.0, 30.0, 20.0],
        }
    )
    funds = pd.DataFrame({"code": ["F1", "F2", "F3"]})
    called = []

    def fake_fetch(code, cache_dir):
        called.append(code)
        return "2026年2季度", [{"stock_code": "X", "stock_name": "某公司", "weight_pct": 1.0}]

    monkeypatch.setattr(lt, "_fetch_one", fake_fetch)
    out = lt.fetch_lookthrough(holdings, funds, tmp_path, max_funds=2)
    # 按持仓金额取前 2 只基金
    assert called == ["F1", "F2"]
    assert out["top_companies"][0]["contribution_pct"] == 0.8


def test_parse_quarter():
    assert lt._parse_quarter("2026年3季度股票投资明细") == (2026, 3)
    assert lt._parse_quarter("2025年4季度") == (2025, 4)
    assert lt._parse_quarter("bad") == (0, 0)
