from __future__ import annotations

import pandas as pd
import pytest

from invest_agent.core.portfolio import load_holdings, load_targets
from invest_agent.data.funds import load_funds
from invest_agent.data.wealth import load_wealth


def test_load_sample_holdings(fixtures_dir):
    df = load_holdings(fixtures_dir / "holdings.sample.csv")
    assert len(df) == 9
    assert {"channel", "product_code", "product_name", "product_type", "risk_bucket", "amount_cny", "market"} <= set(df.columns)
    assert df["amount_cny"].sum() == 235000


def test_holdings_missing_column(tmp_path):
    p = tmp_path / "h.csv"
    p.write_text("channel,product_code\nA,X\n", encoding="utf-8")
    with pytest.raises(ValueError, match="missing required columns"):
        load_holdings(p)


def test_holdings_bad_amount(tmp_path):
    p = tmp_path / "h.csv"
    p.write_text(
        "channel,product_code,product_name,product_type,risk_bucket,amount_cny\n"
        "支付宝,F1,测试基金,债券型,R2,abc\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="amount_cny must be numeric"):
        load_holdings(p)


def test_holdings_negative_amount(tmp_path):
    p = tmp_path / "h.csv"
    p.write_text(
        "channel,product_code,product_name,product_type,risk_bucket,amount_cny\n"
        "支付宝,F1,测试基金,债券型,R2,-1\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="non-negative"):
        load_holdings(p)


def test_holdings_normalizes_bucket_and_missing_market(tmp_path):
    p = tmp_path / "h.csv"
    p.write_text(
        "channel,product_code,product_name,product_type,risk_bucket,amount_cny\n"
        "支付宝,F1,测试基金,债券型,r2,100\n"
        "银行,F2,无档位产品,银行理财,,100\n",
        encoding="utf-8",
    )
    df = load_holdings(p)
    assert list(df["risk_bucket"]) == ["R2", "未标注"]
    assert list(df["market"]) == ["未标注", "未标注"]


def test_load_sample_wealth(fixtures_dir):
    df = load_wealth(fixtures_dir / "wealth_products.sample.csv")
    assert len(df) == 9
    assert set(df["risk_level"]) <= {"R2", "R3"}
    assert df["ret_12m"].notna().all()
    assert "purchase_status" in df.columns


def test_wealth_bad_risk_level(tmp_path):
    p = tmp_path / "w.csv"
    p.write_text(
        "channel,issuer,product_name,product_code,risk_level,product_type,benchmark,"
        "ret_1m,ret_3m,ret_6m,ret_12m,as_of,source\n"
        "招商银行,某理财,R9产品,W1,R9,固收类,2%,0.1,0.2,0.3,0.4,2026-12-31,手工\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="risk_level must be R1..R5"):
        load_wealth(p)


def test_wealth_missing_column(tmp_path):
    p = tmp_path / "w.csv"
    p.write_text("channel,issuer\nA,B\n", encoding="utf-8")
    with pytest.raises(ValueError, match="missing required columns"):
        load_wealth(p)


def test_load_funds_zfill_codes(fixtures_dir, tmp_path):
    p = tmp_path / "f.csv"
    p.write_text(
        "code,name,fund_type,category,risk_bucket,nav,nav_date,ret_1w,ret_1m,ret_3m,ret_6m,ret_12m,fee,"
        "purchase_status,daily_limit,source\n"
        "1234,测试基金,债券型-长债,债券型,R2,1.0,2026-12-31,0.1,0.2,0.3,0.4,0.5,0.1,开放申购,1000,合成\n",
        encoding="utf-8",
    )
    df = load_funds(p)
    assert df["code"].iloc[0] == "001234"


def test_load_targets(fixtures_dir):
    t = load_targets(fixtures_dir / "rules.sample.yaml")
    assert t == {"R1": 0.05, "R2": 0.65, "R3": 0.25, "R4": 0.05}
