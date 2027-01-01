from __future__ import annotations

from invest_agent.risk import category_of, classify_fund_bucket, load_risk_rules


def test_risk_rules_load():
    rules, default = load_risk_rules()
    assert len(rules) > 0
    assert default == "未映射"


def test_classify_by_prefix():
    rules, default = load_risk_rules()
    assert classify_fund_bucket("货币型-普通货币", rules, default) == "R1"
    assert classify_fund_bucket("债券型-长债", rules, default) == "R2"
    assert classify_fund_bucket("债券型-混合二级", rules, default) == "R3"
    assert classify_fund_bucket("混合型-偏股", rules, default) == "R4"
    assert classify_fund_bucket("QDII-纯债", rules, default) == "R2"
    # 未覆盖的类型必须诚实落到默认档，不臆测
    assert classify_fund_bucket("混合型-灵活", rules, default) == "未映射"
    assert classify_fund_bucket("", rules, default) == "未映射"


def test_longest_prefix_wins():
    rules = [("债券型", "R2"), ("债券型-混合二级", "R3")]
    assert classify_fund_bucket("债券型-长债", rules) == "R2"
    assert classify_fund_bucket("债券型-混合二级", rules) == "R3"


def test_category_of():
    assert category_of("债券型-长债") == "债券型"
    assert category_of("QDII-普通股票") == "QDII"
    assert category_of("") == "未分类"
