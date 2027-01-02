from __future__ import annotations

import pandas as pd
import pytest

from invest_agent.core.advisor import advise, advise_with_enrichment, default_rules, tenor_group
from invest_agent.core.resolver import is_confident, normalize_name, parse_intake, resolve_from_text, resolve_product


@pytest.fixture()
def rules():
    return default_rules()


def _product(**kw):
    base = {
        "product_code": "P_CUR",
        "product_name": "测试理财30天持有期1号",
        "short_name": "测试30天1号",
        "risk_level": "R2",
        "currency": "CNY",
        "product_type": "固定收益类",
        "term": "1-3个月",
        "term_days": 30,
        "open_form": "开放式",
        "due_date": "2099-12-31",
        "purchase_status": "开放申购",
        "ret_1m": 0.10,
        "ret_3m": 0.30,
        "ret_6m": 0.80,
        "ret_12m": 1.80,
        "as_of": "2026-12-31",
        "channel": "测试渠道",
        "issuer": "测试理财",
        "source": "测试",
        "source_url": "",
    }
    base.update(kw)
    return base


def _peers(n=10, risk="R2", term_days=30, currency="CNY", rets=None, open_status="开放申购"):
    rows = []
    for i in range(n):
        r12 = 1.90 + i * 0.10
        r3 = 0.50 + i * 0.05
        if rets:
            r3 = rets[i] if i < len(rets) else r3
        rows.append(
            {
                "product_code": f"P{i:03d}",
                "product_name": f"同类产品{i}号",
                "short_name": f"同类{i}",
                "risk_level": risk,
                "currency": currency,
                "product_type": "固定收益类",
                "term_days": term_days,
                "open_form": "开放式",
                "purchase_status": open_status,
                "ret_1m": 0.10,
                "ret_3m": r3,
                "ret_6m": 0.90,
                "ret_12m": r12,
                "management_fee": 0.2,
                "sales_fee": 0.2,
                "source": "测试",
                "source_url": "",
                "as_of": "2026-12-31",
            }
        )
    return pd.DataFrame(rows)


def test_tenor_group_boundaries(rules):
    assert tenor_group(1, rules) == "每日开放"
    assert tenor_group(7, rules) == "7天内"
    assert tenor_group(30, rules) == "8-30天"
    assert tenor_group(330, rules) == "181-365天"
    assert tenor_group(400, rules) == "1年以上"
    assert tenor_group(None, rules) == "未知"


def test_locked_when_min_hold_not_met(rules):
    res = advise(_product(term_days=90, product_name="测试90天持有"), 45, _peers(term_days=90), rules)
    assert res["action"] == "locked"
    assert "还差 45 天" in res["reasons"][0]


def test_closed_end_maturity_plan(rules):
    p = _product(open_form="封闭式", term_days=400, due_date="2027-02-15", as_of="2026-12-31")
    res = advise(p, 200, _peers(term_days=400, rets=[0.9] * 10), rules)
    assert res["action"] == "maturity_plan"
    assert "到期" in res["reasons"][0]


def test_locked_for_7_day_min_hold(rules):
    p = _product(term_days=7, ret_12m=0.2, ret_3m=0.05)
    res = advise(p, 3, _peers(n=8, term_days=7, rets=[0.5 + i * 0.05 for i in range(8)]), rules)
    assert res["action"] == "locked"
    assert "还差 4 天" in res["reasons"][0]


def test_watch_when_held_too_short(rules):
    p = _product(term_days=1, product_name="测试每日开放1号", ret_12m=0.2, ret_3m=0.05)
    res = advise(p, 3, _peers(n=8, term_days=1, rets=[0.5 + i * 0.05 for i in range(8)]), rules)
    assert res["action"] == "watch"
    assert "持有仅 3 天" in res["reasons"][0]


def test_switch_candidate_when_underperforming_and_alt_exists(rules):
    p = _product(ret_12m=0.20, ret_3m=0.10)
    res = advise(p, 60, _peers(n=10, rets=[0.50 + i * 0.05 for i in range(10)]), rules)
    assert res["action"] == "switch_candidate"
    assert res["peer_stats"]["percentile"] is not None and res["peer_stats"]["percentile"] <= 30
    assert len(res["alternatives"]) == 3
    assert res["alternatives"][0]["ret_3m"] >= 0.50
    assert res["alternatives"][0]["adv_gap_pp"] >= 0.40
    assert res["peer_stats"]["switch_peer_count"] >= 3


def test_hold_when_top_of_peer_group(rules):
    p = _product(ret_12m=5.00, ret_3m=2.00)
    res = advise(p, 60, _peers(n=10), rules)
    assert res["action"] == "hold"
    assert res["peer_stats"]["percentile"] >= 50


def test_insufficient_data_when_too_few_peers(rules):
    p = _product(ret_12m=0.2, ret_3m=0.1)
    res = advise(p, 60, _peers(n=2), rules)
    assert res["action"] == "insufficient_data"


def test_currency_mismatch_peers_excluded(rules):
    p = _product(ret_12m=0.20, ret_3m=0.10)
    usd = _peers(n=10, currency="USD", rets=[1.0 + i * 0.1 for i in range(10)])
    usd["product_name"] = "美元理财产品" + usd["product_code"]
    res = advise(p, 60, usd, rules)
    assert res["action"] == "insufficient_data"
    assert res["alternatives"] == []


def test_closed_peers_not_offered_as_alternatives(rules):
    p = _product(ret_12m=0.20, ret_3m=0.10)
    res = advise(p, 60, _peers(n=10, open_status="封闭期内不可申购"), rules)
    assert res["action"] == "watch"
    assert res["alternatives"] == []


def test_advise_with_enrichment_fetches_shortlist(rules):
    peers = _peers(n=10, rets=[None] * 10)
    peers["ret_3m"] = None
    fetched = {}

    def fake_enrich(codes):
        for c in codes:
            if c == "P_CUR":
                fetched[c] = {"ret_1m": 0.1, "ret_3m": 0.2, "ret_6m": 0.3, "ret_12m": 0.2}
            else:
                fetched[c] = {"ret_1m": 0.1, "ret_3m": 0.9, "ret_6m": 1.0, "ret_12m": 2.0}
        return fetched

    res = advise_with_enrichment(_product(ret_12m=0.2, ret_3m=None), 60, peers, rules, enrich_fn=fake_enrich, shortlist_size=5)
    assert "P_CUR" in fetched
    assert len(fetched) <= 6
    assert res["action"] == "switch_candidate"
    assert res["alternatives"]


# ---------------- resolver ----------------

def _products():
    return pd.DataFrame(
        [
            {"product_code": "9S65024A", "product_name": "兴银理财丰利逸动11个月最短持有期日开2号增强型固收类理财产品", "short_name": "丰利逸动11M持有2A", "risk_level": "R2", "register_code": "Z7002025000849"},
            {"product_code": "9K70720A", "product_name": "兴银理财丰利逸动10个月最短持有期日开2号增强型固收类理财产品", "short_name": "丰利逸动10M持有2A", "risk_level": "R2", "register_code": "Z7002025000850"},
            {"product_code": "9S25225B", "product_name": "兴银理财富利兴合民沣3号（吉年款）B", "short_name": "富利兴合民沣3号B", "risk_level": "R3", "register_code": "Z7002024000327"},
        ]
    )


def test_normalize_name():
    assert normalize_name(" 兴银理财－稳富（7天持有期）A ") == "兴银理财稳富7天持有期a"


def test_resolve_by_code_and_register_code():
    hits = resolve_product("产品代码：9s65024a", _products())
    assert hits[0]["product_code"] == "9S65024A"
    assert hits[0]["score"] == 1.0
    hits = resolve_product("Z7002024000327", _products())
    assert hits[0]["product_code"] == "9S25225B"


def test_resolve_from_multiline_ocr_text():
    text = "我的理财\nR2 中低风险\n兴银理财丰利逸动11个月最短持有期日\n开2号增强型固收类理财产品\n产品代码：9S65024A\n已持有天数\n45天"
    hits = resolve_from_text(text, _products())
    assert hits[0]["product_code"] == "9S65024A"
    assert hits[0]["score"] >= 0.9
    assert is_confident(hits)


def test_parse_intake():
    out = parse_intake("产品代码：9S65024A\n持有金额\n50,000.00元\n已持有天数\n45天")
    assert out == {"held_days": 45, "amount_cny": 50000.0, "code_hint": "9S65024A"}
    out = parse_intake("持有金额 2.5万元 已持有 30 天")
    assert out["amount_cny"] == 25000.0 and out["held_days"] == 30
