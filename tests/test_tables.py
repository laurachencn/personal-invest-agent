from __future__ import annotations

from invest_agent.chat.tables import (
    build_compare_table,
    extract_markdown_tables,
    fmt_pct,
    strip_pipe_tables,
    trim_reply_for_table,
)


def _payload():
    return {
        "as_of": "2027-01-02",
        "held_days_known": True,
        "groups": [
            {
                "query": "2301222149",
                "matched": True,
                "held_days_known": True,
                "held_days": 60,
                "product": {
                    "product_code": "2301222149",
                    "product_name": "稳利恒盈6号X款 9个月A",
                    "risk_level": "R2",
                    "term": "6-12个月",
                    "channel": "浦发银行代销",
                    "purchase_status": "停售",
                    "ret_1m": 0.128115,
                    "ret_3m": -0.031365,
                    "ret_6m": 0.407686,
                    "ret_12m": 1.344508,
                    "match_note": "对应兴银理财官网 9K20928A（稳利恒盈6号X款 9个月A，short_name 精确匹配）",
                    "rate_value": 0.87,
                    "rate_basis": "近半年年化",
                },
                "alternatives": [
                    {
                        "short_name": "稳添利周盈82号A",
                        "product_code": "9K41082A",
                        "ret_1m": 0.136677,
                        "ret_3m": 0.753918,
                        "ret_6m": 1.254607,
                        "ret_12m": 2.714419,
                        "purchase_status": "开放申购",
                    }
                ],
                "missing": "",
            },
            {
                "query": "不存在X",
                "matched": False,
                "product": None,
                "alternatives": [],
                "missing": "未收录：本地银行理财货架没有找到「不存在X」",
            },
        ],
        "disclaimer": "以上为按个人规则自动筛选的研究记录，不构成投资建议或买卖指令。",
    }


def test_fmt_pct():
    assert fmt_pct(0.128115) == "+0.13%"
    assert fmt_pct(-0.031365) == "-0.03%"
    assert fmt_pct(0) == "+0.00%"
    for missing in (None, "", "abc", float("nan"), True):
        assert fmt_pct(missing) == "—"


def test_build_compare_table_shapes_rows():
    tbl = build_compare_table(_payload(), table_id="t3")
    assert tbl["type"] == "table" and tbl["kind"] == "return_compare" and tbl["id"] == "t3"
    assert [c["label"] for c in tbl["columns"]] == ["产品", "1个月", "3个月", "6个月", "12个月"]
    g0 = tbl["groups"][0]
    assert g0["title"] == "稳利恒盈6号X款 9个月A（2301222149）"
    assert "图中持有 60 天" in g0["subtitle"] and "对应兴银理财官网 9K20928A" in g0["subtitle"]
    assert g0["rows"][0]["role"] == "图中产品" and g0["rows"][0]["highlight"] is True
    assert g0["rows"][0]["m1"] == "+0.13%" and g0["rows"][0]["m3"] == "-0.03%"
    assert g0["rows"][1]["role"] == "推荐候选" and g0["rows"][1]["name"] == "稳添利周盈82号A"
    assert g0["rows"][1]["m12"] == "+2.71%"
    assert "近半年年化 0.87%" in g0["footnote"]
    g1 = tbl["groups"][1]
    assert g1["rows"] == [] and "未收录" in g1["note"]
    assert "不构成投资建议" in tbl["footnote"]
    assert "不代表你的实际持仓" in tbl["footnote"]


def test_build_compare_table_missing_values_and_need_confirm():
    p = _payload()
    p["groups"][0]["product"]["ret_6m"] = None
    p["groups"][0]["product"]["ret_12m"] = None
    del p["groups"][1]
    p["groups"].append({"query": "模糊名", "matched": False, "product": None, "need_confirm": [{"product_code": "9K1", "product_name": "A"}], "missing": "匹配到多个相近产品"})
    tbl = build_compare_table(p)
    row0 = tbl["groups"][0]["rows"][0]
    assert row0["m6"] == "—" and row0["m12"] == "—"
    assert "候选：9K1" in tbl["groups"][1]["note"]
    assert build_compare_table({"error": "boom"}) is None
    assert build_compare_table({"groups": []}) is None
    assert build_compare_table(None) is None


def test_build_compare_table_held_days_per_screenshot():
    p = _payload()
    # screenshot-specific facts override the model-supplied global held_days
    tbl = build_compare_table(p, held_days_by_code={"2301222149": 30})
    assert "图中持有 30 天" in tbl["groups"][0]["subtitle"]
    assert "60 天" not in tbl["groups"][0]["subtitle"]
    # product code not in the per-screenshot map -> no held-days text at all
    tbl = build_compare_table(p, held_days_by_code={})
    assert "图中持有" not in tbl["groups"][0]["subtitle"]
    tbl = build_compare_table(p, held_days_by_code={"2301252832": 60})
    assert "图中持有" not in tbl["groups"][0]["subtitle"]
    # also match via query or mapped 兴银 code
    p["groups"][0]["product"]["matched_xingyin_code"] = "9K20928A"
    tbl = build_compare_table(p, held_days_by_code={"9K20928A": 45})
    assert "图中持有 45 天" in tbl["groups"][0]["subtitle"]


def test_trim_reply_for_table_shortens_bullet_dump():
    dump = "根据数据，产品A表现较好。\n\n" + "\n".join(f"* 字段{i}：值{i}" for i in range(20)) + "\n\n" + "结论。" * 60
    out = trim_reply_for_table(dump)
    assert out.startswith("根据数据，产品A表现较好。")
    assert "*" not in out and "字段1" not in out
    assert len(out) <= 320
    assert trim_reply_for_table("图中产品收益低于候选。") == "图中产品收益低于候选。"
    numbered = "1. 第一只产品 ...\n2. 第二只产品 ...\n" + "这是一句总结。" * 25
    out2 = trim_reply_for_table(numbered)
    assert "1." not in out2 and out2.startswith("这是一句总结。") and len(out2) <= 320
    assert trim_reply_for_table("") == ""
    assert trim_reply_for_table("* a\n- b") == ""
    # no sentence end within budget -> hard cut with ellipsis
    out3 = trim_reply_for_table("啊" * 400)
    assert out3.endswith("…") and len(out3) == 320


def test_strip_pipe_tables():
    text = "结论：还行\n\n| 产品 | 1个月 | 3个月 |\n| --- | --- | --- |\n| A | +1.00% | -2.00% |\n\n建议观察。"
    out = strip_pipe_tables(text, strip_rows=True)
    assert "|" not in out
    assert out == "结论：还行\n\n建议观察。"
    prose = "替代候选：稳添利周盈82号A | 每日开放 | 1M +0.14%"
    # without strip_rows, ordinary prose with pipes is preserved
    assert strip_pipe_tables(prose) == prose
    # separator lines always dropped
    assert "---" not in strip_pipe_tables("a\n| --- | --- |\nb")


def test_extract_markdown_tables_from_get_gaps_reply():
    # shape of the real 7B reply from the 18:02 device test
    text = (
        "结论：低配 R3 档位缺口 15.24% as_of 2026-12-31。\n\n"
        "缺口：\n\n"
        "| 目标% | 当前% | 缺口pp | 状态 |\n"
        "| --- | --- | --- | --- |\n"
        "| 25.0 | 9.76 | 15.24 | 低配 |\n\n"
        "候选：\n\n"
        "| 名称(代码) | 类型 | 1M | 3M |\n"
        "| --- | --- | --- | --- |\n"
        "| 恒盈A(9K1) | 理财 | +0.30% | +1.20% |\n"
        "| 恒盈B(9K2) | 理财 | +0.10% | — |\n"
    )
    prose, tables = extract_markdown_tables(text)
    assert "|" not in prose and "---" not in prose
    assert "结论：低配 R3 档位缺口 15.24% as_of 2026-12-31。" in prose
    assert "缺口：" not in prose and "候选：" not in prose  # headings became table titles
    assert len(tables) == 2
    t1, t2 = tables
    assert t1["type"] == "table" and t1["kind"] == "markdown" and t1["id"] == "m1"
    assert t1["title"] == "缺口"
    assert [c["label"] for c in t1["columns"]] == ["目标%", "当前%", "缺口pp", "状态"]
    assert [c["key"] for c in t1["columns"]] == ["name", "c1", "c2", "c3"]
    row = t1["groups"][0]["rows"][0]
    assert row["name"] == "25.0" and row["c1"] == "9.76" and row["c2"] == "15.24" and row["c3"] == "低配"
    assert row["role"] == "" and row["highlight"] is False
    assert t2["id"] == "m2" and t2["title"] == "候选"
    assert len(t2["groups"][0]["rows"]) == 2
    assert t2["groups"][0]["rows"][1]["c3"] == "—"


def test_extract_markdown_tables_no_table_passthrough_and_edge_cases():
    plain = "结论：一切正常。\n* 无表格"
    assert extract_markdown_tables(plain) == (plain, [])
    # table without outer pipes
    text = "a | b\n--- | ---\n1 | 2"
    prose, tables = extract_markdown_tables(text)
    assert prose == "" and len(tables) == 1
    assert tables[0]["title"] == "数据表"
    assert tables[0]["groups"][0]["rows"][0]["c1"] == "2"
    # short row is padded with "—"
    text2 = "| X | Y | Z |\n| --- | --- | --- |\n| only |"
    _, tables2 = extract_markdown_tables(text2)
    row2 = tables2[0]["groups"][0]["rows"][0]
    assert row2["name"] == "only" and row2["c1"] == "—" and row2["c2"] == "—"


def _advice_payload():
    return {
        "as_of": "2026-12-31",
        "held_days": 60,
        "action": "switch_candidate",
        "action_label": "换仓候选",
        "product": {
            "product_code": "9K90055W",
            "product_name": "兴银理财稳添利双周盈5号(14天最短持有期)日开固收类理财产品",
            "risk_level": "R2",
            "tenor_group": "8-30天",
        },
        "alternatives": [
            {
                "short_name": "兴银稳添利月盈86号D",
                "product_code": "9K43086D",
                "risk_level": "R2",
                "tenor_group": "8-30天",
                "purchase_status": "开放申购",
                "ret_1m": 0.396679,
                "ret_3m": 1.156924,
                "ret_6m": 1.655838,
                "ret_12m": 3.211426,
                "management_fee": 0.05,
                "latest_nav": 1.03262,
            },
            {
                "short_name": "短期限无近1年",
                "product_code": "9K00000A",
                "tenor_group": "8-30天",
                "purchase_status": "开放申购",
                "ret_3m": 1.0,
            },
        ],
        "disclaimer": "以上为按个人规则自动筛选的研究记录，不构成投资建议或买卖指令。",
    }


def test_annualized_pct_prefers_year_then_compounds_short_windows():
    from invest_agent.chat.tables import annualized_pct

    assert annualized_pct({"ret_12m": 3.211426}) == 3.211426
    short = annualized_pct({"ret_3m": 1.0})
    assert short is not None and abs(short - ((1.01 ** 4) - 1) * 100) < 1e-6
    m1 = annualized_pct({"ret_1m": 0.1})
    assert m1 is not None and abs(m1 - ((1.001 ** 12) - 1) * 100) < 1e-6
    assert annualized_pct({}) is None
    assert annualized_pct({"latest_nav": 1.03}) is None  # NAV is never a yield
    assert annualized_pct({"ret_3m": float("nan")}) is None
    assert annualized_pct({"ret_3m": -150}) is None
    assert annualized_pct({"ret_12m": 0.0}) == 0.0


def test_build_advice_table_renders_product_rows_with_annualized_yield():
    from invest_agent.chat.tables import build_advice_table

    tbl = build_advice_table(_advice_payload(), table_id="t2")
    assert tbl["kind"] == "advice" and tbl["id"] == "t2"
    assert [c["label"] for c in tbl["columns"]] == ["产品", "年化收益率", "期限", "申购状态"]
    assert len(tbl["groups"]) == 1
    g = tbl["groups"][0]
    assert "9K90055W" in g["title"] and "换仓候选" in g["subtitle"] and "持有 60 天" in g["subtitle"]
    assert len(g["rows"]) == 2
    r0 = g["rows"][0]
    assert r0["name"] == "兴银稳添利月盈86号D" and r0["code"] == "9K43086D"
    assert r0["annual"] == "+3.21%" and r0["tenor"] == "8-30天" and r0["status"] == "开放申购"
    assert "latest_nav" not in r0 and "净值" not in str(r0)
    # alternative without ret_12m is annualized from ret_3m (1% per quarter -> ~4.06%/yr)
    assert g["rows"][1]["annual"] == "+4.06%"
    assert "年化收益率" in tbl["footnote"] and "不含净值" in tbl["footnote"]


def test_build_advice_table_accepts_holding_advice_items_and_empty_cases():
    from invest_agent.chat.tables import build_advice_table

    payload = {
        "as_of": "2026-12-31",
        "items": [
            {
                "product_code": "9S65024A",
                "product_name": "丰利逸动11个月持有期2A",
                "held_days": 45,
                "action_label": "锁定期",
                "alternatives": [
                    {"short_name": "稳利恒盈K 12个月B", "product_code": "9K218110",
                     "tenor_group": "181-365天", "purchase_status": "开放申购", "ret_12m": 5.081672}
                ],
            },
            {"product_code": "X", "product_name": "无候选", "alternatives": []},
        ],
        "disclaimer": "仅供个人研究记录，不构成投资建议。",
    }
    tbl = build_advice_table(payload)
    assert len(tbl["groups"]) == 1  # groups without alternatives are skipped
    g = tbl["groups"][0]
    assert "9S65024A" in g["title"] and "锁定期" in g["subtitle"] and "持有 45 天" in g["subtitle"]
    assert g["rows"][0]["annual"] == "+5.08%"
    assert build_advice_table({}) is None
    assert build_advice_table({"error": "x"}) is None
    assert build_advice_table({"product": {}, "alternatives": []}) is None
