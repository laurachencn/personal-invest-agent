from __future__ import annotations

from invest_agent.core.screener import screen_candidates
from invest_agent.data.funds import load_funds
from invest_agent.data.wealth import load_wealth


def _rules(**over):
    r = {
        "buckets": ["R2", "R3"],
        "per_bucket": 4,
        "rank_by": "ret_12m",
        "require_all_returns": True,
        "exclude_purchase_status": ["暂停申购", "封闭", "限大额"],
        "include_funds": True,
        "include_wealth": True,
    }
    r.update(over)
    return r


def test_screen_defaults(fixtures_dir):
    funds = load_funds(fixtures_dir / "funds.sample.csv")
    wealth = load_wealth(fixtures_dir / "wealth_products.sample.csv")
    out = screen_candidates(funds, wealth, _rules())
    assert set(out["by_bucket"]) == {"R2", "R3"}
    for b in ("R2", "R3"):
        items = out["by_bucket"][b]["items"]
        assert len(items) <= 4
        # 按 12 月收益降序
        rets = [i["ret_12m"] for i in items]
        assert rets == sorted(rets, reverse=True)
        # 排除暂停/封闭/限大额
        for i in items:
            assert not any(tok in i["purchase_status"] for tok in ["暂停申购", "封闭", "限大额"])


def test_screen_only_r2_r3_and_disclaimer(fixtures_dir):
    funds = load_funds(fixtures_dir / "funds.sample.csv")
    wealth = load_wealth(fixtures_dir / "wealth_products.sample.csv")
    out = screen_candidates(funds, wealth, _rules(per_bucket=50))
    assert len(out["by_bucket"]["R2"]["items"]) > 0
    assert len(out["by_bucket"]["R3"]["items"]) > 0
    assert out["disclaimer"] and "不构成投资建议" in out["disclaimer"]
    assert "不构成投资建议" in out["note"]
    for b in out["by_bucket"].values():
        for i in b["items"]:
            assert i["risk_bucket"] in ("R2", "R3")
            for k in ("kind", "product_code", "product_name", "category", "ret_1m", "ret_3m", "ret_6m", "ret_12m", "where", "source"):
                assert k in i and i[k] is not None


def test_screen_keeps_funds_and_wealth(fixtures_dir):
    funds = load_funds(fixtures_dir / "funds.sample.csv")
    wealth = load_wealth(fixtures_dir / "wealth_products.sample.csv")
    out = screen_candidates(funds, wealth, _rules(per_bucket=50))
    kinds = {i["kind"] for b in out["by_bucket"].values() for i in b["items"]}
    assert kinds == {"公募基金", "银行理财"}


def test_screen_include_flags(fixtures_dir):
    funds = load_funds(fixtures_dir / "funds.sample.csv")
    wealth = load_wealth(fixtures_dir / "wealth_products.sample.csv")
    only_funds = screen_candidates(funds, wealth, _rules(include_wealth=False))
    assert all(i["kind"] == "公募基金" for b in only_funds["by_bucket"].values() for i in b["items"])
    only_wealth = screen_candidates(funds, wealth, _rules(include_funds=False))
    assert all(i["kind"] == "银行理财" for b in only_wealth["by_bucket"].values() for i in b["items"])


def test_screen_require_all_returns(fixtures_dir):
    import pandas as pd

    funds = load_funds(fixtures_dir / "funds.sample.csv").copy()
    idx = funds.index[funds["risk_bucket"] == "R2"][0]
    funds.loc[idx, "ret_3m"] = float("nan")
    code = funds.loc[idx, "code"]
    out = screen_candidates(funds, None, _rules(per_bucket=50, include_wealth=False))
    codes = [i["product_code"] for i in out["by_bucket"]["R2"]["items"]]
    assert code not in codes
    out2 = screen_candidates(funds, None, _rules(per_bucket=50, include_wealth=False, require_all_returns=False))
    codes2 = [i["product_code"] for i in out2["by_bucket"]["R2"]["items"]]
    assert code in codes2


def test_screen_rank_by_changes_order(fixtures_dir):
    funds = load_funds(fixtures_dir / "funds.sample.csv")
    wealth = load_wealth(fixtures_dir / "wealth_products.sample.csv")
    a = screen_candidates(funds, wealth, _rules(per_bucket=50, rank_by="ret_12m"))
    b = screen_candidates(funds, wealth, _rules(per_bucket=50, rank_by="ret_1m"))
    assert a["by_bucket"]["R2"]["rank_by"] == "ret_12m"
    assert b["by_bucket"]["R2"]["rank_by"] == "ret_1m"
    for out, key in ((a, "ret_12m"), (b, "ret_1m")):
        vals = [i[key] for i in out["by_bucket"]["R2"]["items"]]
        assert vals == sorted(vals, reverse=True)
    ra = [i["product_code"] for i in a["by_bucket"]["R2"]["items"]]
    rb = [i["product_code"] for i in b["by_bucket"]["R2"]["items"]]
    assert set(ra) == set(rb)


def test_screen_no_data(fixtures_dir):
    out = screen_candidates(None, None, _rules())
    for b in out["by_bucket"].values():
        assert b["eligible_count"] == 0
        assert b["items"] == []
