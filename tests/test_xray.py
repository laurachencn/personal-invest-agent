from __future__ import annotations

import pandas as pd
import pytest

from invest_agent.core.portfolio import build_xray, load_holdings
from invest_agent.data.funds import load_funds
from invest_agent.data.wealth import load_wealth


@pytest.fixture(scope="module")
def data(fixtures_dir):
    return (
        load_holdings(fixtures_dir / "holdings.sample.csv"),
        load_funds(fixtures_dir / "funds.sample.csv"),
        load_wealth(fixtures_dir / "wealth_products.sample.csv"),
    )


def test_total_and_weights(data):
    h, f, w = data
    x = build_xray(h, f, w, {"R1": 0.05, "R2": 0.65, "R3": 0.25, "R4": 0.05})
    assert x["total_cny"] == 235000
    assert x["holding_count"] == 9
    assert sum(b["weight"] for b in x["by_risk_bucket"]) == pytest.approx(100, abs=0.05)
    assert x["by_channel"][0]["name"] == "支付宝"
    assert x["by_channel"][0]["weight"] == pytest.approx(46.81, abs=0.01)


def test_holdings_returns_matched_by_wealth_then_funds(data):
    h, f, w = data
    x = build_xray(h, f, w)
    by_code = {r["product_code"]: r for r in x["holdings"]}
    # 银行理财优先匹配 wealth CSV
    assert by_code["W_R2_001"]["data_status"] == "已匹配银行理财"
    assert by_code["W_R2_001"]["ret_12m"] == pytest.approx(2.35)
    # 公募基金匹配 funds CSV
    assert by_code["F_BOND_001"]["data_status"] == "已匹配公募基金"
    assert by_code["F_BOND_001"]["ret_12m"] == pytest.approx(3.62)
    assert by_code["F_BOND_001"]["data_source"] == "合成样例（非真实数据）"


def test_weighted_returns_full_coverage(data):
    h, f, w = data
    x = build_xray(h, f, w)
    wr = x["weighted_returns"]
    for k in ("ret_1m", "ret_3m", "ret_6m", "ret_12m"):
        assert wr[k]["coverage_pct"] == pytest.approx(100.0)
        assert wr[k]["value"] is not None


def test_weighted_return_math():
    h = pd.DataFrame(
        {
            "channel": ["A", "B"],
            "product_code": ["F1", "F2"],
            "product_name": ["甲", "乙"],
            "product_type": ["债券型", "债券型"],
            "risk_bucket": ["R2", "R2"],
            "amount_cny": [75.0, 25.0],
            "market": ["中国", "中国"],
        }
    )
    f = pd.DataFrame(
        {
            "code": ["F1", "F2"],
            "name": ["甲", "乙"],
            "fund_type": ["债券型-长债", "债券型-长债"],
            "ret_1m": [1.0, 3.0],
            "ret_3m": [2.0, None],
            "ret_6m": [3.0, None],
            "ret_12m": [4.0, 8.0],
            "purchase_status": ["开放申购", "开放申购"],
            "source": ["t", "t"],
        }
    )
    x = build_xray(h, f, None)
    wr = x["weighted_returns"]
    assert wr["ret_1m"]["value"] == pytest.approx(1.5)
    assert wr["ret_1m"]["coverage_pct"] == pytest.approx(100.0)
    # 仅 75% 权重有 3M 数据
    assert wr["ret_3m"]["value"] == pytest.approx(2.0)
    assert wr["ret_3m"]["coverage_pct"] == pytest.approx(75.0)
    assert wr["ret_12m"]["value"] == pytest.approx(5.0)


def test_missing_data_flagged_not_fabricated():
    h = pd.DataFrame(
        {
            "channel": ["A"],
            "product_code": ["UNKNOWN"],
            "product_name": ["无数据产品"],
            "product_type": ["银行理财"],
            "risk_bucket": ["R3"],
            "amount_cny": [100.0],
            "market": ["中国"],
        }
    )
    x = build_xray(h, None, None)
    r = x["holdings"][0]
    assert r["data_status"] == "缺数据"
    assert r["ret_1m"] is None and r["ret_12m"] is None
    assert x["weighted_returns"]["ret_12m"]["value"] is None
    assert x["weighted_returns"]["ret_12m"]["coverage_pct"] == 0.0
    assert any("未匹配" in n for n in x["notes"])


def test_targets_gap_and_status(data):
    h, f, w = data
    x = build_xray(h, f, w, {"R1": 0.05, "R2": 0.65, "R3": 0.25, "R4": 0.05})
    t = {r["risk_bucket"]: r for r in x["targets"]}
    assert t["R2"]["status"] == "低配"
    assert t["R2"]["gap"] == pytest.approx(65 - t["R2"]["current"], abs=0.01)
    assert t["R3"]["status"] == "低配"
    assert t["R4"]["status"] == "超配"
    assert t["R1"]["status"] == "达标"


def test_concentration_notes():
    h = pd.DataFrame(
        {
            "channel": ["A", "A"],
            "product_code": ["F1", "F2"],
            "product_name": ["大额", "小额"],
            "product_type": ["债券型", "债券型"],
            "risk_bucket": ["R2", "R2"],
            "amount_cny": [90.0, 10.0],
            "market": ["中国", "中国"],
        }
    )
    x = build_xray(h, None, None)
    notes = " ".join(x["notes"])
    assert "单一持仓集中度偏高" in notes
    assert "单一渠道集中度偏高" in notes


def test_zero_total_raises(data):
    h, f, w = data
    h = h.copy()
    h["amount_cny"] = 0.0
    with pytest.raises(ValueError, match="Total portfolio amount must be > 0"):
        build_xray(h, f, w)
