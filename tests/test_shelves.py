from __future__ import annotations

import io
import json
import urllib.request

import pandas as pd

from invest_agent.data import cib_onsale, spdb

# ---------------- spdb（浦发银行公开货架） ----------------


def test_spdb_field_normalizers():
    assert spdb._risk("R2较低风险") == "R2"
    assert spdb._risk("中风险") == ""
    assert spdb._num("1,000.50") == 1000.5
    assert spdb._num("-1.63%") == -1.63
    assert spdb._num("") is None
    assert spdb._currency("人民币") == "CNY"
    assert spdb._currency("美元") == "USD"
    assert spdb._currency("港币") == "HKD"
    assert spdb._currency("欧元") == "EUR"
    assert spdb._normalize_manager("浦银理财有限责任公司") == "浦银理财"
    assert spdb._normalize_manager("") == "未知"


def test_spdb_term_days():
    assert spdb._term_days("随时申赎") == 1.0
    assert spdb._term_days("随时可赎") == 1.0
    assert spdb._term_days("1-3个月") == 90.0
    assert spdb._term_days("3-6个月") == 180.0
    assert spdb._term_days("6-12个月") == 360.0
    assert spdb._term_days("12个月以上") == 390.0
    assert spdb._term_days("1个月以下") == 30.0
    assert spdb._term_days("90天") == 90.0
    assert spdb._term_days("") is None
    assert spdb._term_days("未识别") is None


class _FakeResp:
    def __init__(self, payload: dict):
        self._raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    def read(self):
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _spdb_item(code, name="测试理财1号", status="在售", risk="R2较低风险"):
    return {
        "ProductCode": code,
        "ProductName": name,
        "TAName": "浦银理财有限责任公司",
        "RiskLevel": risk,
        "CurrencyType": "人民币",
        "IncomeDates": "3-6个月",
        "ChannelDisIncomeRate": "1.85",
        "IncomeRateDes": "近三月年化",
        "ProductStatus": status,
        "IndiIPOMinAmnt": "1",
        "DeadlineBrandiD": "系列A",
    }


def test_fetch_spdb_shelf_paginates_and_writes_csv(tmp_path, monkeypatch):
    pages = {
        1: {"code": 20000, "data": {"totalElements": 3, "totalPages": 2, "content": [_spdb_item("A1"), _spdb_item("A2")]}},
        2: {"code": 20000, "data": {"totalElements": 3, "totalPages": 2, "content": [_spdb_item("A3", status="停售")]}},
    }
    calls = []

    def fake_urlopen(req, timeout=30, context=None):
        page = json.loads(req.data.decode("utf-8"))["page"]
        calls.append(page)
        return _FakeResp(pages[page])

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    msgs = []
    df, meta = spdb.fetch_spdb_shelf(tmp_path, page_size=2, sleep_s=0, progress=msgs.append)

    assert calls == [1, 2]
    assert len(df) == 3
    assert list(df.columns) == spdb.OUT_COLUMNS
    row = df.iloc[0]
    assert row["channel"] == spdb.CHANNEL
    assert row["manager"] == "浦银理财"
    assert row["risk_level"] == "R2"
    assert row["term_days"] == 180.0
    assert row["rate_value"] == 1.85 and row["rate_basis"] == "近三月年化"
    assert row["purchase_status"] == "在售"
    assert meta["rows"] == 3 and meta["remote_total"] == 3
    assert meta["by_status"] == {"在售": 2, "停售": 1}
    assert (tmp_path / "wealth_spdb.csv").exists()
    saved = spdb.load_spdb_shelf(tmp_path / "wealth_spdb.csv")
    assert len(saved) == 3 and saved["product_code"].astype(str).tolist() == ["A1", "A2", "A3"]
    assert msgs  # progress 回调被调用


def test_fetch_spdb_shelf_raises_on_api_error(tmp_path, monkeypatch):
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: _FakeResp({"code": 50000, "message": "boom"}))
    try:
        spdb.fetch_spdb_shelf(tmp_path, sleep_s=0)
    except RuntimeError as exc:
        assert "spdb api error" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("expected RuntimeError")


# ---------------- cib_onsale（兴业银行代销在售货架） ----------------

CIB_HTML = """
<html><body><table>
<tr><th>序号</th><th>产品代码</th><th>产品简称</th><th>产品类型</th><th>产品风险等级</th><th>产品币种</th>
<th>首次最低购买金额</th><th>投资周期</th><th>募集方式</th></tr>
<tr><td>1</td><td> ABC123 </td><td>灵活成长14天持有D</td><td>固定收益类</td><td>r3</td><td>人民币</td>
<td>1.00</td><td>最短14天</td><td>公募</td></tr>
<tr><td>2</td><td>ABC124</td><td>阳光金增利稳健天天购49号（14天最低持有）D</td><td>固定收益类</td><td>R2</td><td>人民币</td>
<td>1</td><td>随时申赎</td><td>公募</td></tr>
<tr><td>3</td><td>ABC125</td><td>美元理财1号</td><td>固定收益类</td><td>R2</td><td>美元</td>
<td>1</td><td>期限457天</td><td>公募</td></tr>
<tr><td>2</td><td>ABC124</td><td>重复行</td><td>固定收益类</td><td>R2</td><td>人民币</td>
<td>1</td><td>最短7天</td><td>公募</td></tr>
<tr><td>合计</td><td></td><td></td><td></td><td></td><td></td><td></td><td></td><td></td></tr>
</table></body></html>
"""


def test_parse_onsale_html_rows_and_dedupe():
    df = cib_onsale.parse_onsale_html(CIB_HTML)
    assert len(df) == 3  # 第 4 行重复代码去掉，第 5 行非数字序号忽略
    assert list(df.columns) == cib_onsale.OUT_COLUMNS
    first = df.iloc[0]
    assert first["product_code"] == "ABC123"
    assert first["risk_level"] == "R3"
    assert first["channel"] == "兴业银行代销"
    assert first["term_desc"] == "最短14天" and first["term_days"] == 14.0
    assert first["currency"] == "CNY" and first["min_amount"] == 1.0
    assert first["manager"] == "以产品说明书为准"
    assert df.iloc[1]["term_days"] == 1.0
    assert df.iloc[2]["currency"] == "USD" and df.iloc[2]["term_days"] == 457.0


def test_cib_term_days():
    assert cib_onsale._term_days("随时申赎") == 1.0
    assert cib_onsale._term_days("最短7天") == 7.0
    assert cib_onsale._term_days("期限457天") == 457.0
    assert cib_onsale._term_days("周期189天") == 189.0
    assert cib_onsale._term_days("901") == 901.0
    assert cib_onsale._term_days("1个月") == 30.0
    assert cib_onsale._term_days("") is None
    assert cib_onsale._num("1,000.00") == 1000.0
    assert cib_onsale._num("") is None
    assert cib_onsale._currency("港币") == "HKD"
    assert cib_onsale._currency("人民币") == "CNY"


def test_fetch_cib_onsale_writes_csv(tmp_path, monkeypatch):
    class _HtmlResp:
        def read(self):
            return CIB_HTML.encode("utf-8")

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: _HtmlResp())
    df, meta = cib_onsale.fetch_cib_onsale(tmp_path)
    assert len(df) == 3
    assert meta["rows"] == 3 and meta["by_risk"] == {"R2": 2, "R3": 1}
    saved = cib_onsale.load_cib_onsale(tmp_path / "wealth_cib_onsale.csv")
    assert set(saved["product_code"]) == {"ABC123", "ABC124", "ABC125"}
    assert (tmp_path / "wealth_cib_onsale_meta.json").exists()


def test_fetch_cib_onsale_empty_html_raises(tmp_path, monkeypatch):
    class _Empty:
        def read(self):
            return b"<html><body>no table</body></html>"

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: _Empty())
    try:
        cib_onsale.fetch_cib_onsale(tmp_path)
    except RuntimeError as exc:
        assert "解析为空" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("expected RuntimeError")


def test_load_shelf_missing_file(tmp_path):
    for fn in (spdb.load_spdb_shelf, cib_onsale.load_cib_onsale):
        try:
            fn(tmp_path / "nope.csv")
        except FileNotFoundError:
            pass
        else:  # pragma: no cover
            raise AssertionError("expected FileNotFoundError")
