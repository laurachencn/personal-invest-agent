from __future__ import annotations

import pandas as pd

from invest_agent.snapshot import build_advice, build_snapshot

FIX = None  # 由 fixtures_dir 注入


def _base_snapshot_kwargs(fixtures_dir):
    return dict(
        holdings_path=fixtures_dir / "holdings.sample.csv",
        wealth_path=fixtures_dir / "wealth_products.sample.csv",
        rules_path=fixtures_dir / "rules.sample.yaml",
        funds_path=fixtures_dir / "funds.sample.csv",
        mode="fixture",
    )


def test_build_snapshot_advice_from_fixture_holdings(fixtures_dir):
    snap = build_snapshot(**_base_snapshot_kwargs(fixtures_dir), advice_pool_path=fixtures_dir / "wealth_products.sample.csv")
    adv = snap["advice"]
    assert set(adv) == {"items", "skipped", "note"}
    assert adv["skipped"] == []
    by_code = {it["product"]["product_code"]: it for it in adv["items"]}
    assert set(by_code) == {"W_R2_001", "W_R3_001", "W_R2_002"}
    assert by_code["W_R2_001"]["action"] == "locked" and by_code["W_R2_001"]["held_days"] == 20
    assert by_code["W_R3_001"]["action"] == "locked" and by_code["W_R3_001"]["held_days"] == 45
    assert by_code["W_R2_002"]["action"] == "insufficient_data"
    for it in adv["items"]:
        assert set(it["holding"]) == {"channel", "risk_bucket", "amount_cny"}
        assert it["holding"]["amount_cny"] > 0
        assert it["disclaimer"]
    # fixture 没有真实货架 → ranking 为 None
    assert snap["ranking"] is None


def test_build_advice_without_held_days_column():
    holdings = pd.DataFrame(
        [{"channel": "招商银行", "product_code": "W_R2_001", "product_name": "x", "risk_bucket": "R2", "amount_cny": 1000}]
    )
    pool = pd.DataFrame(
        [
            {
                "product_code": "W_R2_001",
                "product_name": "x",
                "risk_level": "R2",
                "currency": "CNY",
                "product_type": "固收类",
                "term_days": 30,
                "purchase_status": "开放申购",
                "ret_1m": 0.1,
                "ret_3m": 0.5,
                "ret_6m": 1.0,
                "ret_12m": 2.0,
                "as_of": "2026-12-31",
            }
        ]
    )
    out = build_advice(holdings, pool)
    assert out["items"] == []
    assert "held_days" in out["note"]


def test_build_advice_skips_unmatched_code_and_empty_pool():
    holdings = pd.DataFrame(
        [
            {"channel": "招商银行", "product_code": "NOT_IN_POOL", "product_name": "未匹配产品", "risk_bucket": "R2", "amount_cny": 1000, "held_days": 30},
        ]
    )
    pool = pd.DataFrame([{"product_code": "OTHER", "product_name": "其他", "risk_level": "R2"}])
    out = build_advice(holdings, pool)
    assert out["items"] == []
    assert out["skipped"][0]["product_code"] == "NOT_IN_POOL"
    assert "未匹配" in out["skipped"][0]["reason"]
    assert "产品池" in out["note"]

    out2 = build_advice(holdings, None)
    assert "未提供产品池" in out2["note"]


def _shelf_csvs(tmp_path):
    spdb = tmp_path / "spdb.csv"
    pd.DataFrame(
        [
            {
                "channel": "浦发银行代销", "manager": "交银理财", "product_code": "S1", "product_name": "稳享28天",
                "product_type": "以产品说明书为准", "risk_level": "R3", "currency": "CNY", "term_desc": "1个月以下",
                "term_days": 30, "rate_value": -0.5, "rate_basis": "近一月年化", "min_amount": 1.0,
                "purchase_status": "在售", "series": "", "as_of": "2027-01-02", "source": "t", "source_url": "",
            },
            {
                "channel": "浦发银行代销", "manager": "招银理财", "product_code": "S2", "product_name": "招赢日日金",
                "product_type": "以产品说明书为准", "risk_level": "R2", "currency": "CNY", "term_desc": "随时申赎",
                "term_days": 1, "rate_value": 1.8, "rate_basis": "近一月年化", "min_amount": 1.0,
                "purchase_status": "在售", "series": "", "as_of": "2027-01-02", "source": "t", "source_url": "",
            },
        ]
    ).to_csv(spdb, index=False, encoding="utf-8-sig")
    cib = tmp_path / "cib.csv"
    pd.DataFrame(
        [
            {
                "channel": "兴业银行代销", "manager": "以产品说明书为准", "product_code": "C1", "short_name": "灵活成长14天持有D",
                "product_name": "灵活成长14天持有D", "product_type": "固定收益类", "risk_level": "R3", "currency": "CNY",
                "term_desc": "最短14天", "term_days": 14, "min_amount": 1.0, "raise_method": "公募",
                "as_of": "2027-01-02", "source": "t", "source_url": "",
            }
        ]
    ).to_csv(cib, index=False, encoding="utf-8-sig")
    return spdb, cib


def test_build_snapshot_ranking_from_shelves(tmp_path, fixtures_dir):
    spdb_p, cib_p = _shelf_csvs(tmp_path)
    snap = build_snapshot(
        **_base_snapshot_kwargs(fixtures_dir),
        advice_pool_path=fixtures_dir / "wealth_products.sample.csv",
        shelf_spdb_path=spdb_p,
        shelf_cib_path=cib_p,
    )
    rk = snap["ranking"]
    assert rk is not None
    assert set(rk) == {"as_of", "method", "channels", "issuers", "boards", "sections", "disclaimer"}
    assert rk["as_of"] == "2027-01-02"
    # 合成样例产品池不是兴银官网货架 → 不应多出「兴银理财官网」渠道
    assert set(rk["channels"].keys()) == {"浦发银行代销", "兴业银行代销"}
    sec = next(s for s in rk["sections"] if s["risk_level"] == "R3" and s["tenor"] == "8-30天")
    assert [it["product_code"] for it in sec["items"]] == ["S1", "C1"]
    # S1: R3(72) + 交银 S(+6) + 类型未知(0) + 30天(0) = 78
    assert sec["items"][0]["safety"] == 78.0
    # C1: R3(72) + U(+0) + 固收(+2) + 14天(0) = 74
    assert sec["items"][1]["safety"] == 74.0


def test_build_snapshot_ranking_null_without_shelves(fixtures_dir):
    snap = build_snapshot(**_base_snapshot_kwargs(fixtures_dir))
    assert snap["ranking"] is None
    assert snap["advice"]["items"] == []
    assert "未提供产品池" in snap["advice"]["note"]
