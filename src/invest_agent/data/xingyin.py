"""兴银理财官网公开数据适配器。

来源：兴银理财有限责任公司官网（https://www.cibwm.com.cn）公开产品列表页与详情页。
页面本身无需登录即可浏览；其公开 JSON 接口未要求登录态（无 cookie / 签名）。
仅做个人研究用途的低频读取，默认限速并在本地缓存；不转售、不批量分发。

实测（2027-01-01）：
- 列表接口 POST /api/public/pc/productInfo/getProdInfoByPage，R2=5191、R3=333 只；
- 详情 GET  /api/public/pc/productInfo/getProductDetailByProductId/{id}（费率、登记编码、到期日）；
- 阶段收益 POST /api/public/pc/productInfoPriceChange/productPriceChange（近1月/3月/6月/1年）。
"""
from __future__ import annotations

import json
import time
import urllib.request
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Callable, Iterable

import pandas as pd

from .. import SCHEMA_VERSION  # noqa: F401  (保持包元数据加载)
from ..config import data_home

BASE = "https://www.cibwm.com.cn"
LIST_URL = BASE + "/api/public/pc/productInfo/getProdInfoByPage"
DETAIL_URL = BASE + "/api/public/pc/productInfo/getProductDetailByProductId/{pid}"
PRICE_URL = BASE + "/api/public/pc/productInfoPriceChange/productPriceChange"
SOURCE_NAME = "兴银理财官网公开数据"
CHANNEL = "兴银理财"
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
TZ = timezone(timedelta(hours=8))

WINDOW_MAP = {"近1月": "ret_1m", "近3月": "ret_3m", "近6月": "ret_6m", "近1年": "ret_12m"}


def _now_iso() -> str:
    return datetime.now(TZ).replace(microsecond=0).isoformat()


def _request_json(url: str, payload: dict | None = None, *, timeout: int = 25) -> dict:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {
        "User-Agent": UA,
        "Accept": "application/json, text/plain, */*",
        "Referer": BASE + "/personal-products",
    }
    if data is not None:
        headers["Content-Type"] = "application/json;charset=UTF-8"
    req = urllib.request.Request(url, data=data, headers=headers, method="POST" if data is not None else "GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = resp.read().decode("utf-8")
    out = json.loads(body)
    if out.get("status") != 200:
        raise RuntimeError(f"xingyin API error: {out.get('status')} {out.get('error')}")
    return out.get("data")


def _pct(value) -> float | None:
    if value is None:
        return None
    s = str(value).strip().replace("%", "").replace(",", "")
    if s in ("", "--", "-", "null", "None", "nan"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _parse_days(value) -> float | None:
    if value is None:
        return None
    s = str(value).strip()
    if not s:
        return None
    digits = "".join(ch for ch in s if ch.isdigit() or ch == ".")
    try:
        return float(digits)
    except ValueError:
        return None


def _date_only(value) -> str:
    if not value:
        return ""
    return str(value)[:10]


def _purchase_status(open_form: str, status: str) -> str:
    if status == "募集":
        return "募集期"
    if open_form == "封闭式":
        return "封闭期内不可申购"
    if status == "存续":
        return "开放申购"
    return status or "未知"


def _benchmark(item: dict) -> str:
    lo, hi = item.get("benchmarkLowerLimit"), item.get("benchmarkUpperLimit")
    if lo is not None and hi is not None:
        try:
            return f"{float(lo):.2f}%-{float(hi):.2f}%"
        except (TypeError, ValueError):
            pass
    mid = item.get("benchmarkInterestRate")
    if mid is not None:
        try:
            return f"{float(mid):.2f}%"
        except (TypeError, ValueError):
            pass
    return "见产品说明书"


def _currency_of(name: str, short: str = "") -> str:
    s = f"{name} {short}"
    if "美元" in s or "USD" in s.upper():
        return "USD"
    if "港币" in s or "HKD" in s.upper():
        return "HKD"
    if "欧元" in s or "EUR" in s.upper():
        return "EUR"
    if "日元" in s or "JPY" in s.upper():
        return "JPY"
    return "CNY"


def _base_row(item: dict) -> dict:
    open_form = str(item.get("productOpenForm") or "").strip()
    status = str(item.get("productStatus") or "").strip()
    term_days = _parse_days(item.get("productDate"))
    indicator_name = str(item.get("indicatorName") or "")
    indicator_value = _pct(item.get("indicatorValue"))
    ret = {"ret_1m": None, "ret_3m": None, "ret_6m": None, "ret_12m": None}
    if "近一年" in indicator_name or "近1年" in indicator_name:
        ret["ret_12m"] = indicator_value
    elif "近六个月" in indicator_name or "近6月" in indicator_name:
        ret["ret_6m"] = indicator_value
    elif "近三个月" in indicator_name or "近3月" in indicator_name:
        ret["ret_3m"] = indicator_value
    benchmark = _benchmark(item)
    if indicator_name and "业绩比较基准" in indicator_name and indicator_value is not None:
        benchmark = f"{indicator_value:.2f}%"
    return {
        "channel": CHANNEL,
        "issuer": item.get("issuer") or "兴银理财有限责任公司",
        "product_name": item.get("productName") or "",
        "short_name": item.get("productNameAbbreviation") or "",
        "product_code": str(item.get("productCode") or ""),
        "risk_level": str(item.get("riskLevel") or "").upper(),
        "currency": _currency_of(str(item.get("productName") or ""), str(item.get("productNameAbbreviation") or "")),
        "product_type": item.get("investmentNature") or item.get("productType1") or "",
        "term": item.get("productPeriod") or (f"{int(term_days)}天" if term_days else ""),
        "term_days": term_days,
        "open_form": open_form,
        "register_code": "",
        "benchmark": benchmark,
        "ret_1m": ret["ret_1m"],
        "ret_3m": ret["ret_3m"],
        "ret_6m": ret["ret_6m"],
        "ret_12m": ret["ret_12m"],
        "min_amount": item.get("saleStartPoint"),
        "purchase_status": _purchase_status(open_form, status),
        "status": status,
        "inv_start": item.get("invStart") or "",
        "latest_nav": item.get("latestNavPerUnit"),
        "nav_date": _date_only(item.get("latestDisclosureDate")),
        "as_of": _date_only(item.get("dataDt")) or datetime.now(TZ).strftime("%Y-%m-%d"),
        "source": SOURCE_NAME,
        "source_url": f"{BASE}/personal-products/detail/{item.get('id', '')}",
        "source_id": item.get("id") or "",
        "distribution_channel": "",
        "due_date": "",
        "management_fee": None,
        "sales_fee": None,
        "custody_fee": None,
        "purchase_fee": None,
        "redemption_fee": None,
        "note": "",
    }


def list_products(risk_levels: Iterable[str] = ("R2", "R3"), *, page_size: int = 100,
                  max_pages: int | None = None, sleep: float = 0.12,
                  progress: Callable[[str], None] | None = None) -> pd.DataFrame:
    rows: list[dict] = []
    for rl in risk_levels:
        page = 1
        total = None
        fetched = 0
        while True:
            payload = {
                "page": {
                    "pageNumber": page,
                    "pageSize": page_size,
                    "orders": [{"field": "default", "direction": "DESC"}],
                },
                "pageFilterCriteria": {
                    "preferredTypeKey": ["all"],
                    "riskLevel": [rl],
                    "productPeriod": [],
                    "productType1": [],
                    "productStatus": [],
                    "productForm": [],
                    "orgType": [],
                    "saleCurrency": [],
                    "distributionChannel": [],
                    "selectionLabel": [],
                    "fuzzyStr": "",
                },
            }
            data = _request_json(LIST_URL, payload)
            items = data.get("list") or []
            total = data.get("total", total)
            for it in items:
                row = _base_row(it)
                row["risk_level"] = row["risk_level"] or rl
                rows.append(row)
            fetched += len(items)
            if progress:
                progress(f"兴银理财 {rl} 第 {page} 页：累计 {fetched}/{total}")
            if not items or fetched >= (total or 0):
                break
            if max_pages is not None and page >= max_pages:
                break
            if page >= 200:
                break
            page += 1
            time.sleep(sleep)
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    df = df.drop_duplicates(subset=["product_code", "risk_level"]).reset_index(drop=True)
    return df


def fetch_detail(source_id: str, *, timeout: int = 25) -> dict:
    return _request_json(DETAIL_URL.format(pid=source_id)) or {}


def fetch_price_change(product_code: str, *, timeout: int = 25) -> dict:
    data = _request_json(PRICE_URL, {"intervalType": "阶段", "productCode": product_code})
    out: dict = {}
    for item in data or []:
        key = WINDOW_MAP.get(str(item.get("timeRange") or ""))
        if key:
            out[key] = item.get("priceChange")
    return out


def enrich_row(row: dict, *, sleep: float = 0.12) -> dict:
    """Fetch detail + price change for one product; returns updated copy."""
    out = dict(row)
    sid = out.get("source_id")
    if sid and str(out.get("source_url", "")).startswith(BASE):
        d = fetch_detail(str(sid))
        out["register_code"] = d.get("registerCode") or out.get("register_code") or ""
        out["due_date"] = _date_only(d.get("dueDate"))
        out["open_form"] = d.get("productOpenForm") or out.get("open_form") or ""
        out["distribution_channel"] = d.get("distributionChannel") or ""
        out["inv_start"] = d.get("invStart") or out.get("inv_start") or ""
        out["term_days"] = _parse_days(d.get("productDate")) or out.get("term_days")
        out["management_fee"] = d.get("investmentManagementFee")
        out["sales_fee"] = d.get("salesServiceFee")
        out["custody_fee"] = d.get("custodyFee")
        out["purchase_fee"] = d.get("purchaseFee")
        out["redemption_fee"] = d.get("redemptionFee")
        out["purchase_status"] = _purchase_status(str(out["open_form"]), str(d.get("productStatus") or out.get("status") or ""))
        time.sleep(sleep)
        pc = fetch_price_change(str(out["product_code"]))
        for k, v in pc.items():
            if v is not None:
                out[k] = v
        time.sleep(sleep)
    out["enriched"] = True
    out["detail_fetched_at"] = _now_iso()
    return out


def fetch_xingyin_wealth(data_dir: str | Path | None = None, *, risk_levels: Iterable[str] = ("R2", "R3"),
                         enrich_per_bucket: int = 12, page_size: int = 100, max_pages: int | None = None,
                         sleep: float = 0.12, progress: Callable[[str], None] | None = None) -> tuple[pd.DataFrame, dict]:
    """Pull 兴银理财 R2/R3 货架，enrich 每个档位前 N 只（按近1年年化）的 1/3/6/12 月收益与费率。"""
    home = data_home(data_dir)
    home.mkdir(parents=True, exist_ok=True)
    df = list_products(risk_levels, page_size=page_size, max_pages=max_pages, sleep=sleep, progress=progress)
    if df.empty:
        raise RuntimeError("兴银理财列表为空")
    df["enriched"] = False
    df["detail_fetched_at"] = ""

    # 每个档位挑可申购（开放申购/募集期）且近1年收益最高的 N 只补全详情
    for rl in risk_levels:
        sub = df[(df["risk_level"] == rl) & (df["purchase_status"].isin(["开放申购", "募集期"]))].copy()
        sub["_sort12"] = pd.to_numeric(sub["ret_12m"], errors="coerce").fillna(-999)
        sub = sub.sort_values("_sort12", ascending=False).head(max(0, enrich_per_bucket))
        for idx, row in sub.iterrows():
            if progress:
                progress(f"补全详情 {rl} {row['product_code']}")
            enriched = enrich_row(row.to_dict(), sleep=sleep)
            for k, v in enriched.items():
                if k in df.columns:
                    df.at[idx, k] = v
            df.at[idx, "enriched"] = True
            df.at[idx, "detail_fetched_at"] = enriched.get("detail_fetched_at", "")

    df = df.drop(columns=[c for c in df.columns if c.startswith("_")], errors="ignore")
    out_csv = home / "wealth_xingyin.csv"
    df.to_csv(out_csv, index=False, encoding="utf-8-sig")
    meta = {
        "source": SOURCE_NAME,
        "source_url": BASE,
        "fetched_at": _now_iso(),
        "risk_levels": list(risk_levels),
        "rows": int(len(df)),
        "by_risk": df["risk_level"].value_counts().to_dict(),
        "enriched_rows": int(df["enriched"].sum()),
        "as_of": df["as_of"].dropna().max() if len(df) else None,
        "note": "仅公开页面/接口低频读取，个人研究用途；收益为区间涨跌幅(%)，非年化；以发行机构最新公告为准。",
        "schema_version": SCHEMA_VERSION,
        "file": str(out_csv),
    }
    (home / "wealth_xingyin_meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return df, meta


def load_price_cache(data_dir: str | Path | None = None) -> dict:
    p = data_home(data_dir) / "wealth_detail_cache.json"
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return {}
    return {}


def save_price_cache(cache: dict, data_dir: str | Path | None = None) -> Path:
    home = data_home(data_dir)
    home.mkdir(parents=True, exist_ok=True)
    p = home / "wealth_detail_cache.json"
    p.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")
    return p


def enrich_codes(codes: Iterable[str], cache: dict, *, sleep: float = 0.12) -> dict[str, dict]:
    """Enrich given 兴银 product codes (detail + price), using `cache` (mutated)."""
    out: dict[str, dict] = {}
    for code in codes:
        code = str(code)
        hit = cache.get(code)
        if hit and hit.get("ret_3m") is not None:
            out[code] = hit
            continue
        try:
            d = _request_json(PRICE_URL, {"intervalType": "阶段", "productCode": code}) or []
            pc = {}
            for item in d:
                key = WINDOW_MAP.get(str(item.get("timeRange") or ""))
                if key:
                    pc[key] = item.get("priceChange")
            cache[code] = {**pc, "fetched_at": _now_iso()}
            out[code] = cache[code]
            time.sleep(sleep)
        except Exception as exc:  # noqa: BLE001 - keep partial results
            out[code] = {"error": str(exc)}
    return out
