from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest

from invest_agent.data.shelf_match import base_name, match_xingyin_row, norm_name, share_class


def _xy(rows):
    cols = ["channel", "issuer", "product_name", "short_name", "product_code", "risk_level", "currency",
            "product_type", "term", "term_days", "open_form", "benchmark", "ret_1m", "ret_3m", "ret_6m",
            "ret_12m", "purchase_status", "as_of", "source", "source_url"]
    return pd.DataFrame(rows, columns=cols)


def _spdb(rows):
    cols = ["channel", "manager", "product_code", "product_name", "product_type", "risk_level", "currency",
            "term_desc", "term_days", "rate_value", "rate_basis", "min_amount", "purchase_status", "as_of",
            "source", "source_url"]
    return pd.DataFrame(rows, columns=cols)


def _xy_row(code, name, short, r1, r3, r6, r12, status="开放申购", term_days=7.0, term="3个月内"):
    return {
        "channel": "兴银理财", "issuer": "兴银理财有限责任公司", "product_name": name, "short_name": short,
        "product_code": code, "risk_level": "R2", "currency": "CNY", "product_type": "固定收益类",
        "term": term, "term_days": term_days, "open_form": "开放式", "benchmark": "2.0%",
        "ret_1m": r1, "ret_3m": r3, "ret_6m": r6, "ret_12m": r12, "purchase_status": status,
        "as_of": "2027-01-02", "source": "兴银理财官网公开数据", "source_url": "",
    }


def _spdb_row(code, name, manager="兴银理财", rate_value=0.97, rate_basis="近三月年化"):
    return {
        "channel": "浦发银行代销", "manager": manager, "product_code": code, "product_name": name,
        "product_type": "以产品说明书为准", "risk_level": "R2", "currency": "CNY", "term_desc": "1个月以下",
        "term_days": 30.0, "rate_value": rate_value, "rate_basis": rate_basis, "min_amount": 1.0,
        "purchase_status": "停售", "as_of": "2027-01-02", "source": "浦发银行官网公开理财货架（含代销）",
        "source_url": "https://per.spdb.com.cn/bank_financing/financial_product/",
    }


@pytest.fixture()
def compare_env(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    rows = [
        _xy_row("9K41074G", "兴银理财稳添利周盈74号(7天最短持有期)日开固收类理财产品", "稳添利周盈74号G", 0.11, 0.24, 0.64, 1.35),
        _xy_row("9K41082A", "兴银理财稳添利周盈82号(7天最短持有期)日开固收类理财产品", "稳添利周盈82号A", 0.13, 0.75, 1.25, 2.70),
        _xy_row("9K41082B", "兴银理财稳添利周盈82号(7天最短持有期)日开固收类理财产品", "稳添利周盈82号B", 0.13, 0.74, 1.24, 2.68),
        _xy_row("9K41082C", "兴银理财稳添利周盈82号(7天最短持有期)日开固收类理财产品", "稳添利周盈82号C", 0.13, 0.74, 1.24, 2.67),
        _xy_row("9K41090A", "兴银理财稳添利周盈90号日开固收类理财产品", "稳添利周盈90号A", 0.10, 0.20, 0.50, 1.20),
        _xy_row("9K41091A", "兴银理财稳添利周盈91号日开固收类理财产品", "稳添利周盈91号A", 0.10, 0.18, 0.45, 1.10),
        _xy_row("9K41092A", "兴银理财稳添利周盈92号日开固收类理财产品", "稳添利周盈92号A", 0.10, 0.16, 0.40, 1.05),
    ]
    pd.DataFrame(rows).to_csv(home / "wealth_xingyin.csv", index=False, encoding="utf-8-sig")
    sp = [
        _spdb_row("2301252832", "稳添利周盈74号G"),
        _spdb_row("2301222149", "稳利恒盈6号X款 9个月A"),
        _spdb_row("2399999999", "某不存在同款产品X"),
    ]
    pd.DataFrame(sp).to_csv(home / "wealth_spdb.csv", index=False, encoding="utf-8-sig")
    monkeypatch.setenv("INVEST_AGENT_HOME", str(home))
    from invest_agent import mcp_server

    return mcp_server, home


def _load(s):
    return json.loads(s)


def test_norm_share_base_helpers():
    assert norm_name("稳添利周盈74号 G") == "稳添利周盈74号g"
    assert share_class("稳利恒盈6号X款 9个月A") == "A"
    assert share_class("9K41074G") == "G"
    assert share_class("2301252832") == ""
    assert base_name("兴银理财稳添利周盈74号(7天最短持有期)日开固收类理财产品") == "稳添利周盈74号"
    assert base_name("稳添利周盈74号G") == "稳添利周盈74号"


def test_match_xingyin_exact_short_name_and_share():
    df = _xy([
        {"product_code": "9K20928A", "product_name": "兴业银行天天万利宝稳利6号X款净值型理财产品", "short_name": "稳利恒盈6号X款 9个月A"},
        {"product_code": "9K20928B", "product_name": "兴业银行天天万利宝稳利6号X款净值型理财产品", "short_name": "稳利恒盈6号X款 9个月B"},
        {"product_code": "9K41074G", "product_name": "兴银理财稳添利周盈74号(7天最短持有期)日开固收类理财产品", "short_name": "稳添利周盈74号G"},
    ])
    m = match_xingyin_row({"product_name": "稳利恒盈6号X款 9个月A"}, df)
    assert m["xingyin_code"] == "9K20928A" and m["score"] == 1.0 and "short_name" in m["match"]
    m = match_xingyin_row({"product_name": "稳利恒盈6号X款 9个月B"}, df)
    assert m["xingyin_code"] == "9K20928B"
    # share letter must agree: no silent A/B fallback
    assert match_xingyin_row({"product_name": "稳利恒盈6号X款 9个月C"}, df) is None
    assert match_xingyin_row({"product_name": "完全不存在的产品"}, df) is None
    # base-name + share fallback
    m = match_xingyin_row({"product_name": "稳添利周盈74号G"}, df)
    assert m and m["xingyin_code"] == "9K41074G"


def test_compare_holdings_maps_spdb_short_name_and_missing(compare_env):
    mcp_server, _ = compare_env
    out = _load(mcp_server.compare_holdings(["2301252832", "2399999999", "未知产品ABC"], held_days=None))
    assert "error" not in out
    assert out["held_days_known"] is False
    assert "不读取" in out["scope_note"]
    assert len(out["groups"]) == 3

    g = out["groups"][0]
    assert g["matched"] is True
    p = g["product"]
    assert p["product_code"] == "2301252832" and p["product_name"] == "稳添利周盈74号G"
    assert p["matched_xingyin_code"] == "9K41074G"
    assert p["ret_3m"] == pytest.approx(0.24)
    assert p["ret_12m"] == pytest.approx(1.35)
    assert p["rate_value"] == 0.97 and p["rate_basis"] == "近三月年化"
    alt_codes = {a["product_code"] for a in g["alternatives"]}
    assert {"9K41082A", "9K41082B", "9K41082C"} <= alt_codes
    assert all("detail" not in a and "ret_3m" in a for a in g["alternatives"])

    # spdb product with no exact 兴银 share: no invented returns
    g2 = out["groups"][1]
    assert g2["matched"] is True
    assert g2["product"]["matched_xingyin_code"] in ("", None)
    assert g2["product"]["ret_1m"] is None and g2["product"]["ret_12m"] is None
    assert g2["alternatives"] == []
    assert "未匹配" in g2["missing"]

    g3 = out["groups"][2]
    assert g3["matched"] is False and "未收录" in g3["missing"]


def test_compare_holdings_accepts_comma_string_and_dedups(compare_env):
    mcp_server, _ = compare_env
    out = _load(mcp_server.compare_holdings("2301252832, 9K41074G\n2301252832", held_days=60))
    assert out["held_days_known"] is True
    # 2301252832 maps onto 9K41074G, so the second mention is the same product -> one group
    assert len(out["groups"]) == 1
    g = out["groups"][0]
    assert g["product"]["product_code"] == "2301252832"
    assert g["held_days_known"] is True and g["held_days"] == 60
    bad = _load(mcp_server.compare_holdings([], held_days=1))
    assert "error" in bad


def test_compare_holdings_tolerates_model_style_product_args(compare_env):
    mcp_server, _ = compare_env
    # 7B sometimes wraps the list in brackets/quotes, uses 、 or sends dicts
    for arg in (
        "[2301252832, 2301252832]",
        '["2301252832"]',
        " 2301252832 、 2301252832 ",
        [{"product_code": "2301252832"}],
        [{"code": "2301252832"}],
        [2301252832, 2301252832],  # 7B sends bare JSON numbers
        (2301252832,),
    ):
        out = _load(mcp_server.compare_holdings(arg))
        assert "error" not in out, arg
        assert len(out["groups"]) == 1 and out["groups"][0]["matched"] is True, arg
    out = _load(mcp_server.compare_holdings('["2301252832", "9K41082A"]', held_days="60", limit="1"))
    assert len(out["groups"]) == 2 and out["held_days_known"] is True
    assert all(len(g["alternatives"]) <= 1 for g in out["groups"])


def test_advise_holding_falls_back_to_spdb_and_maps_share(compare_env):
    mcp_server, _ = compare_env
    out = _load(mcp_server.advise_holding("2301252832", 60))
    assert "error" not in out
    assert out["product"]["product_code"] == "2301252832"
    assert out["product"]["product_name"] == "稳添利周盈74号G"
    assert out["product"]["matched_xingyin_code"] == "9K41074G"
    assert out["product"]["ret_3m"] == pytest.approx(0.24)
    assert any("浦发银行代销货架" in n for n in out["notes"])

    # spdb row without matching 兴银 share -> explicit error, no made-up numbers
    miss = _load(mcp_server.advise_holding("2301222149", 30))
    assert "error" in miss and "未匹配到兴银理财官网同款" in miss["error"]
