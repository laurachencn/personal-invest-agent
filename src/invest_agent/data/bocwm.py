"""中银理财官网公开产品货架适配器（个人产品）。

来源：中银理财门户网站「个人产品」列表
  POST https://www.bocwm.cn/webApi/cms/product/queryStaticProducts
页面为公开产品查询（无登录、无前端签名），列表固定每页 10 条，仅低频读取（个人研究用）。

字段（实测 2027-01-02：在售 productClass=[3,4] 共 2,197 条，其中 CN¥ 1,991 / 美元 152 / 其他 54）：
- 列表行只返回 productCode / productName / startsPrice / riskLevel / productDetailUrl，
  其余字段（currency、productTypeName 等）在行里为 null；
- 币种：按名称中的「美元/港币/欧元/英镑/日元/加元/澳元」关键字判断，否则 CNY；
- 产品类型（投资性质）：接口支持按 productTypeName 过滤，逐类分页取代码后回填
  （固定收益类 1,413 / 混合类 69 / 权益类 2 / 商品及金融衍生品类 0；其余 713 条接口未分类，留空不臆造）；
- 期限：列表接口不返回，从产品名称解析（「N天持有」「最短持有N天」「N个月」「日开」等），解析不出记为未知；
- 收益：列表不返回收益，不抓取详情页批采；source_url 给出详情页地址供人工核对。
"""
from __future__ import annotations

import json
import math
import re
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

import pandas as pd

from ..config import data_home

API_URL = "https://www.bocwm.cn/webApi/cms/product/queryStaticProducts"
DETAIL_BASE = "https://www.bocwm.cn/html/1"
SOURCE_NAME = "中银理财官网公开产品货架（个人产品）"
CHANNEL = "中银理财官网"
MANAGER = "中银理财"
TZ = timezone(timedelta(hours=8))
UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)

# 接口 productTypeName 过滤支持的取值（来自页面筛选项）
TYPE_CATEGORIES = ["固定收益类", "混合类", "权益类", "商品及金融衍生品类"]
# 接口 currency 过滤支持的取值（来自页面筛选项）；人民币为默认
CURRENCY_CATEGORIES = {
    "美元": "USD",
    "港币": "HKD",
    "欧元": "EUR",
    "英镑": "GBP",
    "日元": "JPY",
    "加拿大元": "CAD",
    "澳大利亚元": "AUD",
    "新加坡元": "SGD",
}
_CURRENCY_NAME_HINTS = [
    ("美元", "USD"),
    ("港币", "HKD"),
    ("欧元", "EUR"),
    ("英镑", "GBP"),
    ("日元", "JPY"),
    ("加元", "CAD"),
    ("加拿大元", "CAD"),
    ("澳元", "AUD"),
    ("澳大利亚元", "AUD"),
    ("新加坡元", "SGD"),
]

OUT_COLUMNS = [
    "channel",
    "manager",
    "product_code",
    "product_name",
    "product_type",
    "risk_level",
    "currency",
    "term_desc",
    "term_days",
    "min_amount",
    "purchase_status",
    "as_of",
    "source",
    "source_url",
]

_CN_NUM = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}


def _now() -> str:
    return datetime.now(TZ).strftime("%Y-%m-%d")


def _risk(value) -> str:
    m = re.search(r"R\s*([1-5])", str(value or "").upper())
    return f"R{m.group(1)}" if m else ""


def _num(value) -> float | None:
    try:
        if value is None or value == "":
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _cn_to_int(s: str) -> int | None:
    s = str(s or "")
    if not s:
        return None
    if s.isdigit():
        return int(s)
    if s in _CN_NUM:
        return _CN_NUM[s]
    if "十" in s:
        left, _, right = s.partition("十")
        tens = _CN_NUM.get(left, 1) if left else 1
        ones = _CN_NUM.get(right, 0) if right else 0
        return tens * 10 + ones
    return None


def currency_from_name(name: str) -> str:
    s = str(name or "")
    for kw, code in _CURRENCY_NAME_HINTS:
        if kw in s:
            return code
    return "CNY"


def parse_term_from_name(name: str) -> tuple[float | None, str]:
    """从产品名解析（期限天数, 期限描述片段）。识别不出返回 (None, "")。保守上限口径。"""
    s = str(name or "").strip()
    if not s:
        return None, ""
    m = re.search(r"(?<!\d)(\d+)\s*天", s)
    if m:
        return float(m.group(1)), m.group(0)
    m = re.search(r"([一二两三四五六七八九十]{1,3})\s*天", s)
    if m:
        v = _cn_to_int(m.group(1))
        if v:
            return float(v), m.group(0)
    m = re.search(r"(?<!\d)(\d{1,2})\s*个月", s)
    if m:
        return round(float(m.group(1)) * 30, 0), m.group(0)
    m = re.search(r"([一二两三四五六七八九十]{1,3})\s*个月", s)
    if m:
        v = _cn_to_int(m.group(1))
        if v:
            return round(v * 30.0, 0), m.group(0)
    if "半年" in s:
        return 180.0, "半年"
    m = re.search(r"([一二两三四五])\s*年", s)
    if m:
        return round(_CN_NUM.get(m.group(1), 1) * 365.0, 0), m.group(0)
    m = re.search(r"(?<![\d.])(\d{1,2})\s*年(?!\d)", s)
    if m and int(m.group(1)) <= 30:
        return round(float(m.group(1)) * 365, 0), m.group(0)
    for kw in ("日开", "日计划", "每日开放", "天天", "随时申赎"):
        if kw in s:
            return 1.0, kw
    if "双月开" in s or "两月开" in s:
        return 60.0, "双月开"
    if "半年开" in s:
        return 180.0, "半年开"
    return None, ""


def term_days_from_name(name: str) -> float | None:
    """从产品名解析期限天数（保守上限口径）。识别不出返回 None（不用名称里别的数字）。"""
    return parse_term_from_name(name)[0]


def infer_product_type(name: str) -> str:
    """只在名称显式给出类型词时归类；否则留空（不臆造）。"""
    s = str(name or "")
    if "混合" in s:
        return "混合类"
    if "权益" in s:
        return "权益类"
    if "固收" in s or "纯债" in s or "债券" in s:
        return "固定收益类"
    if "货币" in s:
        return "现金管理类"
    return ""


def _request(body: dict, *, timeout: int = 30) -> dict:
    req = urllib.request.Request(
        API_URL,
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "User-Agent": UA,
            "Referer": "https://www.bocwm.cn/html/1//151/183/index.html",
            "Accept": "application/json, text/plain, */*",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="ignore"))
    return (data or {}).get("data") or {}


def _base_body(page_no: int = 1) -> dict:
    return {
        "style": "",
        "timeLimit": "",
        "riskLevel": "",
        "currency": "",
        "productTypeName": "",
        "productClass": [3, 4],  # 在售产品（募集期/开放期）
        "investorRange": "个人",
        "productKeyword": "",
        "pageNo": int(page_no),
    }


def _query_page(page_no: int, *, timeout: int = 30, **filters) -> dict:
    body = _base_body(page_no)
    body.update({k: v for k, v in filters.items() if v not in (None, "")})
    return _request(body, timeout=timeout)


def parse_rows(rows: list[dict], *, as_of: str | None = None) -> pd.DataFrame:
    as_of = as_of or _now()
    records = []
    for r in rows or []:
        code = str(r.get("productCode") or "").strip()
        name = str(r.get("productName") or "").strip()
        if not code or not name:
            continue
        td, tdesc = parse_term_from_name(name)
        detail = str(r.get("productDetailUrl") or "").strip()
        url = (DETAIL_BASE + detail) if detail.startswith("/") else (detail or API_URL)
        records.append(
            {
                "channel": CHANNEL,
                "manager": MANAGER,
                "product_code": code,
                "product_name": name,
                "product_type": infer_product_type(name),
                "risk_level": _risk(r.get("riskLevel")),
                "currency": currency_from_name(name),
                "term_desc": tdesc,
                "term_days": td,
                "min_amount": _num(r.get("startsPrice")),
                "purchase_status": "在售",
                "as_of": as_of,
                "source": SOURCE_NAME,
                "source_url": url,
            }
        )
    df = pd.DataFrame(records, columns=OUT_COLUMNS)
    if not df.empty:
        df = df.drop_duplicates(subset=["product_code"]).reset_index(drop=True)
    return df


def _codes_where(filters: dict, *, timeout: int = 30, sleep_s: float = 0.12, max_pages: int | None = None) -> set[str]:
    """按接口过滤条件分页取全部 productCode（每页固定 10 条）。"""
    first = _query_page(1, timeout=timeout, **filters)
    total = int(first.get("total") or 0)
    codes = {str(r.get("productCode") or "").strip() for r in (first.get("rows") or [])}
    pages = math.ceil(total / 10) if total else 1
    if max_pages:
        pages = min(pages, max_pages)
    for pno in range(2, pages + 1):
        time.sleep(sleep_s)
        try:
            d = _query_page(pno, timeout=timeout, **filters)
        except Exception:  # noqa: BLE001
            break
        rows = d.get("rows") or []
        if not rows:
            break
        codes.update(str(r.get("productCode") or "").strip() for r in rows)
    codes.discard("")
    return codes


def _apply_category_pass(
    df: pd.DataFrame,
    filters: dict,
    col: str,
    value: str,
    *,
    timeout: int,
    sleep_s: float,
    max_pages: int | None,
) -> int:
    codes = _codes_where(filters, timeout=timeout, sleep_s=sleep_s, max_pages=max_pages)
    if not codes:
        return 0
    mask = df["product_code"].isin(codes)
    df.loc[mask, col] = value
    return int(mask.sum())


def fetch_bocwm_shelf(
    data_dir: str | Path | None = None,
    *,
    max_pages: int | None = None,
    sleep_s: float = 0.12,
    timeout: int = 30,
    classify: bool = True,
    progress: Callable[[str], None] | None = None,
) -> tuple[pd.DataFrame, dict]:
    home = data_home(data_dir)
    home.mkdir(parents=True, exist_ok=True)
    first = _query_page(1, timeout=timeout)
    total = int(first.get("total") or 0)
    rows = list(first.get("rows") or [])
    pages = math.ceil(total / 10) if total else 1
    if max_pages:
        pages = min(pages, max_pages)
    for pno in range(2, pages + 1):
        if progress and pno % 20 == 0:
            progress(f"中银理财货架 第 {pno}/{pages} 页（已取 {len(rows)}/{total}）")
        time.sleep(sleep_s)
        try:
            d = _query_page(pno, timeout=timeout)
        except Exception as exc:  # noqa: BLE001
            if progress:
                progress(f"中银理财货架 第 {pno} 页失败：{exc}，停止翻页")
            break
        got = list(d.get("rows") or [])
        if not got:
            break
        rows.extend(got)
    df = parse_rows(rows)
    if df.empty:
        raise RuntimeError("中银理财个人产品货架解析为空，接口结构可能已变化")

    type_hits = 0
    currency_hits = 0
    if classify and max_pages is None:
        # 1) 产品类型（接口 productTypeName 过滤；未分类的保持空）
        for cat in TYPE_CATEGORIES:
            if progress:
                progress(f"中银理财 分类回填：{cat}")
            type_hits += _apply_category_pass(
                df, {"productTypeName": cat}, "product_type", cat, timeout=timeout, sleep_s=sleep_s, max_pages=None
            )
        # 2) 币种（接口 currency 过滤；人民币为默认，按名称关键字已预判）
        for label, code in CURRENCY_CATEGORIES.items():
            currency_hits += _apply_category_pass(
                df, {"currency": label}, "currency", code, timeout=timeout, sleep_s=sleep_s, max_pages=None
            )

    out_csv = home / "wealth_bocwm.csv"
    df.to_csv(out_csv, index=False, encoding="utf-8-sig")
    meta = {
        "source": SOURCE_NAME,
        "source_url": API_URL,
        "fetched_at": datetime.now(TZ).isoformat(timespec="seconds"),
        "as_of": str(df["as_of"].iloc[0]),
        "rows": int(len(df)),
        "remote_total": total,
        "pages": pages,
        "by_risk": df["risk_level"].value_counts().to_dict(),
        "by_currency": df["currency"].value_counts().to_dict(),
        "by_type": df["product_type"].replace({"": "未分类"}).value_counts().to_dict(),
        "with_term": int(df["term_days"].notna().sum()),
        "with_type": int((df["product_type"].astype(str) != "").sum()),
        "with_non_cny": int((df["currency"] != "CNY").sum()),
        "note": "列表接口仅返回代码/名称/风险/起购/详情链接；类型与币种由接口过滤分页回填，期限由名称解析，未返回收益，不抓取详情页批采",
    }
    (home / "wealth_bocwm_meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    if progress:
        progress(
            f"中银理财货架 {len(df)} 条（接口 total={total}）| 分布 {meta['by_risk']} | "
            f"期限可解析 {meta['with_term']} | 类型 {meta['with_type']} | 非人民币 {meta['with_non_cny']}"
        )
    return df, meta


def load_bocwm_shelf(path: str | Path) -> pd.DataFrame:
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"中银理财货架文件不存在: {p}")
    df = pd.read_csv(p, dtype={"product_code": str}, encoding="utf-8-sig")
    df["risk_level"] = df["risk_level"].fillna("").astype(str).str.upper()
    return df
