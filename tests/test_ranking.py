from __future__ import annotations

import pandas as pd

from invest_agent.core.advisor import default_rules
from invest_agent.core.ranking import (
    TENOR_ORDER,
    _sort_key,
    _term_days_from_desc,
    base_name,
    build_ranking,
    default_tiers,
    normalize_manager,
    rank_universe,
    score_structural,
    term_adj,
    tier_of,
)

TIERS = default_tiers()
RULES = default_rules()


# ---------------- 机构层级 ----------------

def test_tier_of_tiers_and_normalization():
    assert tier_of("兴银理财", TIERS)["key"] == "A"
    assert tier_of("招银理财有限责任公司", TIERS)["bonus"] == 4
    assert tier_of("交银理财", TIERS)["key"] == "S" and tier_of("交银理财", TIERS)["bonus"] == 6
    assert tier_of("上银理财", TIERS)["key"] == "B" and tier_of("上银理财", TIERS)["bonus"] == 2
    assert tier_of("汇华理财", TIERS)["key"] == "C"
    # 未归类（如兴业代销货架未披露发行机构）
    assert tier_of("以产品说明书为准", TIERS)["key"] == "U"
    assert tier_of("某未知理财", TIERS)["bonus"] == 0
    assert normalize_manager("浦银理财有限责任公司") == "浦银理财"


# ---------------- 安全系数 ----------------

def test_score_structural_r2_xingyin_fixed_short():
    row = {"risk_level": "R2", "manager": "兴银理财", "product_type": "固定收益类", "term_days": 30}
    s, d = score_structural(row, TIERS)
    assert s == 90.0  # 84 + 4 + 2 + 0
    assert d["tier_key"] == "A" and d["term_adj"] == 0.0


def test_score_structural_clamps_and_penalties():
    # R3 + S(+6) + 混合类(-6) + 期限 400 天(-4) = 72+6-6-4 = 68
    s, d = score_structural(
        {"risk_level": "R3", "manager": "农银理财", "product_type": "混合类", "term_days": 400}, TIERS
    )
    assert s == 68.0
    assert d["tier_bonus"] == 6.0 and d["type_adj"] == -6.0 and d["term_adj"] == -4.0
    # 未识别风险档位按 50 起算；不出现负数
    s2, _ = score_structural(
        {"risk_level": "R5", "manager": "太银理财", "product_type": "权益类", "term_days": 400}, TIERS
    )
    assert 0.0 <= s2 <= 100.0
    # 现金管理类 +4
    s3, _ = score_structural(
        {"risk_level": "R1", "manager": "交银理财", "product_type": "现金管理类", "term_days": 1}, TIERS
    )
    assert s3 == 100.0  # 92+6+4 capped


def test_term_adj_boundaries():
    assert term_adj(None) == 0.0
    assert term_adj(30) == 0.0
    assert term_adj(31) == -1.0
    assert term_adj(180) == -1.0
    assert term_adj(181) == -2.0
    assert term_adj(365) == -2.0
    assert term_adj(366) == -4.0


def test_term_days_from_desc_cases():
    assert _term_days_from_desc("随时申赎") == 1.0
    assert _term_days_from_desc("日开") == 1.0
    assert _term_days_from_desc("3-6个月") == 180.0
    assert _term_days_from_desc("6-12个月") == 360.0
    assert _term_days_from_desc("12个月以上") == 390.0
    assert _term_days_from_desc("1个月以下") == 30.0
    assert _term_days_from_desc("最短30天") == 30.0
    assert _term_days_from_desc("3个月") == 90.0
    assert _term_days_from_desc("未识别") is None
    assert _term_days_from_desc("") is None


def test_term_days_prefers_channel_column():
    # 渠道给出 term_days 时优先（产品名里可能带「日开」但不能覆盖持有期）
    row = {"term_days": 7, "term_desc": "3个月内"}
    s, _ = score_structural(
        {"risk_level": "R2", "manager": "兴银理财", "product_type": "固定收益类", **row}, TIERS
    )
    assert s == 90.0  # 期限 7 天 → 0 调整


# ---------------- 去重 ----------------

def test_base_name_groups_share_classes():
    assert base_name("兴银理财稳添利月盈86号（1个月最短持有期）日开固收类理财产品A") == base_name(
        "兴银理财稳添利月盈86号（1个月最短持有期）日开固收类理财产品D"
    )
    assert base_name("月月鑫最短持有期6号B份额") == base_name("月月鑫最短持有期6号A份额")
    assert base_name("鑫享 30 天") == base_name("鑫享30天")


# ---------------- 打分 / 分组 / 综合推荐 ----------------

def _xingyin():
    rows = [
        # R2 每日开放：收益分位样本（>=5）
        {"product_code": f"X{i}", "product_name": f"稳添利日开{i}号", "risk_level": "R2", "product_type": "固定收益类",
         "currency": "CNY", "term": "每日开放", "term_days": 1, "purchase_status": "开放申购", "ret_12m": 1.0 + i * 0.1, "as_of": "2027-01-02"}
        for i in range(6)
    ]
    rows += [
        {"product_code": "X_30", "product_name": "月盈86号A", "risk_level": "R2", "product_type": "固定收益类",
         "currency": "CNY", "term": "1-3个月", "term_days": 30, "purchase_status": "开放申购", "ret_12m": 2.0, "as_of": "2027-01-02"},
        {"product_code": "X_R3", "product_name": "丰利增强1号", "risk_level": "R3", "product_type": "混合类",
         "currency": "CNY", "term": "6-12个月", "term_days": 330, "purchase_status": "开放申购", "ret_12m": None, "as_of": "2027-01-02"},
        {"product_code": "X_CLOSED", "product_name": "已停售产品", "risk_level": "R2", "product_type": "固定收益类",
         "currency": "CNY", "term": "每日开放", "term_days": 1, "purchase_status": "暂停申购", "ret_12m": 9.9, "as_of": "2027-01-02"},
        {"product_code": "X_USD", "product_name": "美元理财", "risk_level": "R2", "product_type": "固定收益类",
         "currency": "USD", "term": "每日开放", "term_days": 1, "purchase_status": "开放申购", "ret_12m": 5.0, "as_of": "2027-01-02"},
        {"product_code": "X_R5", "product_name": "权益五档", "risk_level": "R5", "product_type": "权益类",
         "currency": "CNY", "term": "每日开放", "term_days": 1, "purchase_status": "开放申购", "ret_12m": None, "as_of": "2027-01-02"},
    ]
    return pd.DataFrame(rows)


def _spdb():
    return pd.DataFrame(
        [
            {"product_code": "S1", "product_name": "月盈86号D", "manager": "兴银理财", "product_type": "以产品说明书为准",
             "risk_level": "R2", "currency": "CNY", "term_desc": "1个月以下", "term_days": 30, "rate_value": 1.85,
             "rate_basis": "近三月年化", "purchase_status": "在售", "as_of": "2027-01-02", "source": "t", "source_url": ""},
            {"product_code": "S2", "product_name": "稳享28天", "manager": "交银理财", "product_type": "以产品说明书为准",
             "risk_level": "R3", "currency": "CNY", "term_desc": "1个月以下", "term_days": 30, "rate_value": -0.5,
             "rate_basis": "近一月年化", "purchase_status": "在售", "as_of": "2027-01-02", "source": "t", "source_url": ""},
            {"product_code": "S3", "product_name": "停售产品", "manager": "招银理财", "product_type": "以产品说明书为准",
             "risk_level": "R2", "currency": "CNY", "term_desc": "随时申赎", "term_days": 1, "rate_value": 2.0,
             "rate_basis": "近一月年化", "purchase_status": "停售", "as_of": "2027-01-02", "source": "t", "source_url": ""},
        ]
    )


def _cib():
    return pd.DataFrame(
        [
            {"product_code": "C1", "short_name": "稳盈30天1号", "product_name": "稳盈30天1号", "product_type": "固定收益类",
             "risk_level": "R2", "currency": "CNY", "term_desc": "最短30天", "term_days": 30, "min_amount": 1.0,
             "raise_method": "公募", "as_of": "2027-01-02", "source": "t", "source_url": ""},
            {"product_code": "C2", "short_name": "灵活成长14天D", "product_name": "灵活成长14天D", "product_type": "固定收益类",
             "risk_level": "R3", "currency": "CNY", "term_desc": "最短14天", "term_days": 14, "min_amount": 1.0,
             "raise_method": "公募", "as_of": "2027-01-02", "source": "t", "source_url": ""},
        ]
    )


def test_rank_universe_filters_and_scores():
    u = rank_universe(_spdb(), _cib(), _xingyin(), tiers=TIERS, rules=RULES)
    codes = set(u["product_code"])
    assert "X_CLOSED" not in codes and "X_USD" not in codes and "X_R5" not in codes
    assert "S3" not in codes  # 停售
    assert set(u["channel"]) == {"兴银理财官网", "浦发银行代销", "兴业银行代销"}
    # 兴银 R2 每日开放：固定收益类(84+4+2) = 90
    row = u[u["product_code"] == "X0"].iloc[0]
    assert row["safety"] == 90.0 and row["tenor"] == "每日开放"
    # 浦发 R3 交银 +30天：72+6+0+0 = 78（类型未披露按 0）
    row = u[u["product_code"] == "S2"].iloc[0]
    assert row["safety"] == 78.0 and row["tenor"] == "8-30天"
    # 兴业：发行机构未披露 → U 档 0 分；R2 固收 30 天 = 84+0+2+0 = 86
    row = u[u["product_code"] == "C1"].iloc[0]
    assert row["safety"] == 86.0 and row["tier_key"] == "U"
    # 兴业 R3 14 天固收：72+0+2+0 = 74
    assert float(u[u["product_code"] == "C2"].iloc[0]["safety"]) == 74.0


def test_perf_pct_only_for_xingyin_with_enough_samples():
    u = rank_universe(_spdb(), _cib(), _xingyin(), tiers=TIERS, rules=RULES)
    xy = u[u["product_code"].str.startswith("X") & u["ret_12m"].notna() & (u["tenor"] == "每日开放")]
    assert xy["perf_pct"].notna().all()
    assert float(xy.loc[xy["product_code"] == "X5", "perf_pct"].iloc[0]) == 100.0
    # 浦发/兴业没有近1年收益 → 不算分位
    others = u[u["channel"] != "兴银理财官网"]
    assert others["perf_pct"].isna().all()


def test_build_ranking_structure_and_cross_channel_dedup():
    rk = build_ranking(_spdb(), _cib(), _xingyin(), tiers=TIERS, rules=RULES)
    assert rk["as_of"] == "2027-01-02"
    assert rk["channels"]["兴银理财官网"]["in_sale"] == 8  # 6 日开 + X_30 + X_R3
    assert rk["channels"]["浦发银行代销"]["in_sale"] == 2
    assert rk["channels"]["兴业银行代销"]["in_sale"] == 2
    # 机构层级排序：S → A → B → C → U
    keys = [x["tier_key"] for x in rk["issuers"]]
    assert keys == sorted(keys, key=lambda k: {"S": 0, "A": 1, "B": 2, "C": 3}.get(k, 4))
    # boards 按渠道 × 档位 × 期限档；每个 board 最多 top_per_group 条
    assert all(len(b["items"]) <= 3 for b in rk["boards"])
    assert {b["tenor"] for b in rk["boards"]} <= set(TENOR_ORDER)
    # sections：R2 8-30天 有三条不同渠道
    sec = next(s for s in rk["sections"] if s["risk_level"] == "R2" and s["tenor"] == "8-30天")
    codes = [it["product_code"] for it in sec["items"]]
    assert codes == ["X_30", "C1"]  # 浦发 S1 与兴银 X_30 基础名相同 → 去重
    assert len({it["channel"] for it in sec["items"]}) == len(codes)
    # 每个 section 内渠道不重复、基础名不重复
    for s in rk["sections"]:
        chs = [it["channel"] for it in s["items"]]
        assert len(chs) == len(set(chs))
        bns = [base_name(it["product_name"]) for it in s["items"]]
        assert len(bns) == len(set(bns))
    assert "不构成投资建议" in rk["disclaimer"]


def test_build_ranking_single_channel_ok():
    rk = build_ranking(None, _cib(), None, tiers=TIERS, rules=RULES)
    assert list(rk["channels"].keys()) == ["兴业银行代销"]
    assert rk["sections"]
    assert all(it["channel"] == "兴业银行代销" for s in rk["sections"] for it in s["items"])


def test_sort_key_tie_breaks_by_perf_then_code():
    df = pd.DataFrame(
        [
            {"safety": 90.0, "perf_pct": None, "product_code": "B"},
            {"safety": 90.0, "perf_pct": 80.0, "product_code": "C"},
            {"safety": 90.0, "perf_pct": 80.0, "product_code": "A"},
            {"safety": 91.0, "perf_pct": None, "product_code": "D"},
        ]
    )
    out = _sort_key(df)["product_code"].tolist()
    assert out == ["D", "A", "C", "B"]


# ---------------- 中银理财渠道 + 兴业发行机构回填 ----------------

def _bocwm():
    return pd.DataFrame(
        [
            {"product_code": "B1", "product_name": "中银理财-（1个月）最短持有期纯债", "manager": "中银理财",
             "product_type": "固定收益类", "risk_level": "R2", "currency": "CNY", "term_desc": "1个月",
             "term_days": 30, "purchase_status": "在售", "as_of": "2027-01-02", "source": "t", "source_url": ""},
            {"product_code": "B2", "product_name": "中银理财-智富混合策略", "manager": "中银理财",
             "product_type": "混合类", "risk_level": "R2", "currency": "CNY", "term_desc": "1年",
             "term_days": 365, "purchase_status": "在售", "as_of": "2027-01-02", "source": "t", "source_url": ""},
            {"product_code": "B_USD", "product_name": "中银理财全球配置美元封闭", "manager": "中银理财",
             "product_type": "固定收益类", "risk_level": "R2", "currency": "USD", "term_desc": "1年",
             "term_days": 365, "purchase_status": "在售", "as_of": "2027-01-02", "source": "t", "source_url": ""},
        ]
    )


def test_rank_universe_includes_bocwm_and_filters_usd():
    u = rank_universe(_spdb(), _cib(), _xingyin(), _bocwm(), tiers=TIERS, rules=RULES)
    assert set(u["channel"]) == {"兴银理财官网", "浦发银行代销", "兴业银行代销", "中银理财官网"}
    assert "B_USD" not in set(u["product_code"])
    # 中银 R2 固收 S 档 + 1个月：84 + 6 + 2 + 0 = 92
    row = u[u["product_code"] == "B1"].iloc[0]
    assert row["safety"] == 92.0 and row["tier_key"] == "S" and row["tenor"] == "8-30天"
    # 中银 R2 混合 1年：84 + 6 - 6 - 2 = 82
    assert float(u[u["product_code"] == "B2"].iloc[0]["safety"]) == 82.0


def test_build_ranking_with_bocwm_channel_meta():
    rk = build_ranking(_spdb(), _cib(), _xingyin(), _bocwm(), tiers=TIERS, rules=RULES)
    assert "中银理财官网" in rk["channels"]
    assert rk["channels"]["中银理财官网"]["in_sale"] == 2  # B_USD 被过滤
    assert any(b["channel"] == "中银理财官网" for b in rk["boards"])
    sec = next(s for s in rk["sections"] if s["risk_level"] == "R2" and s["tenor"] == "8-30天")
    assert "B1" in [it["product_code"] for it in sec["items"]]


def test_rank_universe_backfills_cib_manager_from_reference():
    cib = pd.DataFrame(
        [
            {"product_code": "C_MATCH", "short_name": "稳添利月盈86号D", "product_name": "稳添利月盈86号D",
             "product_type": "固定收益类", "risk_level": "R2", "currency": "CNY", "term_desc": "1个月",
             "term_days": 30, "as_of": "2027-01-02", "source": "t", "source_url": ""},
        ]
    )
    xingyin_ref = pd.DataFrame(
        [
            {"product_code": f"X{i}", "product_name": f"稳添利月盈86号{s}", "risk_level": "R2",
             "product_type": "固定收益类", "currency": "CNY", "term": "1个月", "term_days": 30,
             "purchase_status": "开放申购", "ret_12m": 1.0, "as_of": "2027-01-02"}
            for i, s in enumerate(["A", "B", "C"])
        ]
    )
    u = rank_universe(None, cib, xingyin_ref, tiers=TIERS, rules=RULES)
    row = u[u["product_code"] == "C_MATCH"].iloc[0]
    assert row["manager"] == "兴银理财" and row["tier_key"] == "A"
    # 84 + 4 + 2 + 0 = 90（若不回填则是 U 档 86）
    assert row["safety"] == 90.0
    st = u.attrs["cib_manager_stats"]
    assert st["filled"] == 1 and st["exact"] == 1
