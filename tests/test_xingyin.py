from __future__ import annotations

from invest_agent.data import xingyin


def test_base_row_mapping_and_currency():
    item = {
        "id": "abc123",
        "productCode": "9W21009B",
        "productName": "兴银理财万汇通1号I款美元净值型理财产品",
        "productNameAbbreviation": "万汇通1号I款B",
        "riskLevel": "R2",
        "issuer": "兴银理财有限责任公司",
        "investmentNature": "固定收益类",
        "productOpenForm": "开放式",
        "productStatus": "存续",
        "productPeriod": "6-12个月",
        "productDate": "330天",
        "indicatorName": "近一年年化收益率",
        "indicatorValue": "2.90%",
        "saleStartPoint": 1.0,
        "invStart": "持有330天后每日可赎",
        "dataDt": "2026-12-31T00:00:00.000+08:00",
        "latestDisclosureDate": "2026-12-30T00:00:00.000+08:00",
        "latestNavPerUnit": 1.1234,
        "benchmarkLowerLimit": 2.1,
        "benchmarkUpperLimit": 4.1,
    }
    row = xingyin._base_row(item)
    assert row["product_code"] == "9W21009B"
    assert row["risk_level"] == "R2"
    assert row["currency"] == "USD"
    assert row["term_days"] == 330.0
    assert row["ret_12m"] == 2.90
    assert row["ret_3m"] is None
    assert row["purchase_status"] == "开放申购"
    assert row["as_of"] == "2026-12-31"
    assert row["benchmark"] == "2.10%-4.10%"
    assert row["source_url"].endswith("/abc123")


def test_currency_and_open_form_helpers():
    assert xingyin._currency_of("兴银理财稳利恒盈12个月B") == "CNY"
    assert xingyin._currency_of("兴银理财汇利稳健3M港币") == "HKD"
    assert xingyin._purchase_status("封闭式", "存续") == "封闭期内不可申购"
    assert xingyin._purchase_status("开放式", "募集") == "募集期"
    assert xingyin._pct("--") is None and xingyin._pct("-0.07%") == -0.07
    assert xingyin._parse_days("330天") == 330.0
