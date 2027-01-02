"""浦发银行官网公开理财货架适配器（含浦银理财自营与代销）。

来源：浦发银行个人网银产品列表页 https://per.spdb.com.cn/bank_financing/financial_product/
该页面由前端调用公开 JSON 接口 POST /api/search 渲染（无需登录、无签名）；
仅做个人研究用途的低频读取（默认 0.15s 间隔、本地缓存、不转售）。

字段说明（实测 2027-01-02，全量 5,876 条）：
- ProductCode / ProductName / TAName（发行机构）/ RiskLevel（含文字如「R2较低风险」）
- IncomeDates（期限描述）/ ChannelDisIncomeRate（收益率数值，%）/ IncomeRateDes（收益口径：
  成立以来年化、近一月年化、近三月年化、近半年年化、近一年年化、近七日年化、年化业绩比较基准）
- ProductStatus（在售/停售）/ CurrencyType（人民币/美元）/ DeadlineBrandiD（系列名）

注意：收益口径不一致，不能跨口径直接比较；本适配器保留原始口径，不做换算。
"""
from __future__ import annotations

import json
import re
import ssl
import time
import urllib.request
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Callable

import pandas as pd

from ..config import data_home

BASE = "https://per.spdb.com.cn"
SEARCH_URL = BASE + "/api/search"
PAGE_URL = BASE + "/bank_financing/financial_product/"
SOURCE_NAME = "浦发银行官网公开理财货架（含代销）"
CHANNEL = "浦发银行代销"
TZ = timezone(timedelta(hours=8))
UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)

METADATA = (
    "ProductCode|ProductName|DeadlineBrandiD|IncomeDates|RiskLevel|CurrencyType|"
    "IndiIPOMinAmnt|TACode|TAName|ChannelDisIncomeRate|IncomeRateDes|ProductStatus"
)
# 沿用页面自身发出的过滤串：在售/停售、排除非理财产品
SEARCHWORD = (
    "(DeadlineBrandiD=%)*(IncomeDates=%)*(RiskLevel=%)*(CurrencyType=%)*"
    "(IndiIPOMinStauts=%)*(TACode=%)*(ProductStatus='在售' or ProductStatus='停售')*"
    "(ProductName!=公司%)*(ProductName!=同业%)*(ProductName!=利多多%)*"
    "(ProductName!=财富班车%)*(ProductName!=天添利%)*(ProductName!=启铭%)*"
    "(ProductName!=天通利%)*(ProductName!=信托%)*(ProductName!=上信%)*"
    "(ProductCode!=2301137335)*(ProductCode!=2301212262)*(ProductCode!=2301228801)*"
    "(ProductCode!=2301228803)*(ProductCode!=2301174902)*(ProductCode!=2301174903)*"
    "(ProductCode!=2301157376)*(ProductCode!=2301157377)*(ProductCode!=2301229055)"
)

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
    "rate_value",
    "rate_basis",
    "min_amount",
    "purchase_status",
    "series",
    "as_of",
    "source",
    "source_url",
]

# 浦发官网 TLS 仍依赖 legacy renegotiation，Python 默认会拒绝；仅个人低频读取用
_SSL = ssl.create_default_context()
_SSL.options |= ssl.OP_LEGACY_SERVER_CONNECT
_RISK_RE = re.compile(r"R(\d)")
_NUM_RE = re.compile(r"-?\d+(?:\.\d+)?")


def _now() -> str:
    return datetime.now(TZ).strftime("%Y-%m-%d")


def _risk(value) -> str:
    m = _RISK_RE.search(str(value or ""))
    return f"R{m.group(1)}" if m else ""


def _num(value) -> float | None:
    m = _NUM_RE.search(str(value or "").replace(",", ""))
    return float(m.group(0)) if m else None


def _currency(value) -> str:
    s = str(value or "")
    if "美元" in s or "USD" in s.upper():
        return "USD"
    if "港币" in s or "HKD" in s.upper():
        return "HKD"
    if "欧元" in s or "EUR" in s.upper():
        return "EUR"
    return "CNY"


def _normalize_manager(name: str) -> str:
    s = str(name or "").strip()
    s = re.sub(r"(有限责任公司|股份有限公司|有限公司)$", "", s)
    return s or "未知"


def _term_days(desc: str) -> float | None:
    """把「随时申赎 / 最短30天 / 3-6个月 / 1-3个月 / 6-12个月 / 12个月以上」粗化为天数（区间取上限/下限见下）。"""
    s = str(desc or "").strip()
    if not s:
        return None
    if "随时" in s or "日开" in s:
        return 1.0
    m = re.search(r"(\d+(?:\.\d+)?)\s*[-~至]\s*(\d+(?:\.\d+)?)\s*个月", s)
    if m:
        return round(float(m.group(2)) * 30, 0)
    m = re.search(r"(\d+(?:\.\d+)?)\s*个月以下", s)
    if m:
        return round(float(m.group(1)) * 30, 0)
    m = re.search(r"(\d+(?:\.\d+)?)\s*个月以上", s)
    if m:
        # “N 个月以上”下限之外的开放形态，按保守上限记（如 12 个月以上 -> 390 天）
        return round(float(m.group(1)) * 30 + 30, 0)
    m = re.search(r"(\d+(?:\.\d+)?)\s*个月", s)
    if m:
        return round(float(m.group(1)) * 30, 0)
    m = re.search(r"(\d+)\s*天", s)
    if m:
        return float(m.group(1))
    if "12个月" in s:
        return 365.0
    return None


def fetch_spdb_shelf(
    data_dir: str | Path | None = None,
    *,
    page_size: int = 200,
    max_pages: int | None = None,
    sleep_s: float = 0.15,
    timeout: int = 30,
    progress: Callable[[str], None] | None = None,
) -> tuple[pd.DataFrame, dict]:
    """拉取浦发银行公开理财货架全量（分页），写入 local/wealth_spdb.csv + meta。"""
    home = data_home(data_dir)
    home.mkdir(parents=True, exist_ok=True)
    rows: list[dict] = []
    page = 1
    total = None
    total_pages = None
    while True:
        payload = {
            "metadata": METADATA,
            "chlid": 1075,
            "page": page,
            "size": page_size,
            "searchword": SEARCHWORD,
        }
        body = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            SEARCH_URL,
            data=body,
            headers={
                "User-Agent": UA,
                "Content-Type": "application/json",
                "Referer": PAGE_URL,
                "Accept": "application/json, text/plain, */*",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout, context=_SSL) as resp:
            out = json.loads(resp.read().decode("utf-8"))
        if out.get("code") != 20000:
            raise RuntimeError(f"spdb api error: {out.get('code')} {out.get('message')}")
        data = out.get("data") or {}
        content = data.get("content") or []
        total = data.get("totalElements", total)
        total_pages = data.get("totalPages", total_pages)
        rows.extend(content)
        if progress:
            progress(f"浦发货架 第 {page}/{total_pages} 页，累计 {len(rows)}/{total}")
        if not content or (total_pages is not None and page >= total_pages):
            break
        if max_pages is not None and page >= max_pages:
            break
        page += 1
        time.sleep(sleep_s)

    as_of = _now()
    records = []
    for it in rows:
        records.append(
            {
                "channel": CHANNEL,
                "manager": _normalize_manager(it.get("TAName")),
                "product_code": str(it.get("ProductCode") or "").strip(),
                "product_name": str(it.get("ProductName") or "").strip(),
                "product_type": "以产品说明书为准",
                "risk_level": _risk(it.get("RiskLevel")),
                "currency": _currency(it.get("CurrencyType")),
                "term_desc": str(it.get("IncomeDates") or "").strip(),
                "term_days": _term_days(it.get("IncomeDates")),
                "rate_value": _num(it.get("ChannelDisIncomeRate")),
                "rate_basis": str(it.get("IncomeRateDes") or "").strip(),
                "min_amount": _num(it.get("IndiIPOMinAmnt")),
                "purchase_status": str(it.get("ProductStatus") or "").strip(),
                "series": str(it.get("DeadlineBrandiD") or "").strip(),
                "as_of": as_of,
                "source": SOURCE_NAME,
                "source_url": PAGE_URL,
            }
        )
    df = pd.DataFrame(records, columns=OUT_COLUMNS)
    df = df[df["product_code"] != ""].drop_duplicates(subset=["product_code"]).reset_index(drop=True)
    out_csv = home / "wealth_spdb.csv"
    df.to_csv(out_csv, index=False, encoding="utf-8-sig")
    meta = {
        "source": SOURCE_NAME,
        "source_url": PAGE_URL,
        "fetched_at": datetime.now(TZ).isoformat(timespec="seconds"),
        "as_of": as_of,
        "rows": int(len(df)),
        "remote_total": int(total or 0),
        "by_risk": df["risk_level"].value_counts().to_dict(),
        "by_manager": df["manager"].value_counts().head(20).to_dict(),
        "by_status": df["purchase_status"].value_counts().to_dict(),
        "note": "收益口径因产品而异（成立以来年化/近1月/3月/6月/1年等），不可跨口径直接比较",
    }
    (home / "wealth_spdb_meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return df, meta


def load_spdb_shelf(path: str | Path) -> pd.DataFrame:
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"浦发货架文件不存在: {p}")
    df = pd.read_csv(p, dtype={"product_code": str, "source_url": str}, encoding="utf-8-sig")
    df["risk_level"] = df["risk_level"].fillna("").astype(str).str.upper()
    return df
