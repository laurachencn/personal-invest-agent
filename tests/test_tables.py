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
