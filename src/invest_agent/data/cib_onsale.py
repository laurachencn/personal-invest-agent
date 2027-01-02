"""兴业银行官网公开代销在售理财货架适配器。

来源：兴业银行官网「发售产品信息 · 代理理财公司销售理财产品简介（公募）」
https://mobile.cib.com.cn/wealth/new/retail/onsale/index.html
该页面为服务端渲染的静态 HTML 表格（无需登录）；仅低频读取（个人研究用）。

字段（实测 2027-01-02，共 1,686 条，R2 925 / R3 171 / R1 586 / R4 4）：
序号、产品代码、产品简称、产品类型、产品风险等级、产品币种、首次最低购买金额、投资周期、募集方式。
页面不含发行机构与历史收益；发行机构以产品说明书为准（不臆造）。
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

PAGE_URL = "https://mobile.cib.com.cn/wealth/new/retail/onsale/index.html"
SOURCE_NAME = "兴业银行官网公开代销在售货架（公募）"
CHANNEL = "兴业银行代销"
TZ = timezone(timedelta(hours=8))
UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)

OUT_COLUMNS = [
    "channel",
    "manager",
    "product_code",
    "short_name",
    "product_name",
    "product_type",
    "risk_level",
    "currency",
    "term_desc",
    "term_days",
    "min_amount",
    "raise_method",
    "as_of",
    "source",
    "source_url",
]


_SSL = ssl.create_default_context()
_SSL.options |= ssl.OP_LEGACY_SERVER_CONNECT


def _now() -> str:
    return datetime.now(TZ).strftime("%Y-%m-%d")


def _text(cell: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", cell)).strip()


def _currency(value: str) -> str:
    s = str(value or "")
    if "美元" in s:
        return "USD"
    if "港币" in s:
        return "HKD"
    if "欧元" in s:
        return "EUR"
    return "CNY"


def _term_days(desc: str) -> float | None:
    s = str(desc or "").strip()
    if not s:
        return None
    if "随时" in s or "日开" in s:
        return 1.0
    m = re.search(r"(\d+(?:\.\d+)?)\s*个月", s)
    if m:
        return round(float(m.group(1)) * 30, 0)
    m = re.search(r"(\d+)\s*天", s)
    if m:
        return float(m.group(1))
    if re.fullmatch(r"\d+(?:\.\d+)?", s):
        return float(s)
    return None


def _num(value: str) -> float | None:
    m = re.search(r"-?\d+(?:\.\d+)?", str(value or "").replace(",", ""))
    return float(m.group(0)) if m else None


def parse_onsale_html(html: str) -> pd.DataFrame:
    rows = re.findall(r"<tr[^>]*>(.*?)</tr>", html, flags=re.S)
    records = []
    as_of = _now()
    for r in rows:
        cells = [_text(c) for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", r, flags=re.S)]
        if len(cells) < 9 or not re.match(r"^\d+$", cells[0] or ""):
            continue
        seq, code, name, ptype, risk, ccy, min_amt, term, raise_method = cells[:9]
        records.append(
            {
                "channel": CHANNEL,
                "manager": "以产品说明书为准",
                "product_code": code.strip(),
                "short_name": name.strip(),
                "product_name": name.strip(),
                "product_type": ptype.strip(),
                "risk_level": risk.strip().upper(),
                "currency": _currency(ccy),
                "term_desc": term.strip(),
                "term_days": _term_days(term),
                "min_amount": _num(min_amt),
                "raise_method": raise_method.strip(),
                "as_of": as_of,
                "source": SOURCE_NAME,
                "source_url": PAGE_URL,
            }
        )
    df = pd.DataFrame(records, columns=OUT_COLUMNS)
    df = df[df["product_code"] != ""].drop_duplicates(subset=["product_code"]).reset_index(drop=True)
    return df


def fetch_cib_onsale(
    data_dir: str | Path | None = None,
    *,
    timeout: int = 30,
    progress: Callable[[str], None] | None = None,
) -> tuple[pd.DataFrame, dict]:
    home = data_home(data_dir)
    home.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(PAGE_URL, headers={"User-Agent": UA, "Accept": "text/html"})
    with urllib.request.urlopen(req, timeout=timeout, context=_SSL) as resp:
        html = resp.read().decode("utf-8", errors="ignore")
    df = parse_onsale_html(html)
    if df.empty:
        raise RuntimeError("兴业在售货架解析为空，页面结构可能已变化")
    out_csv = home / "wealth_cib_onsale.csv"
    df.to_csv(out_csv, index=False, encoding="utf-8-sig")
    meta = {
        "source": SOURCE_NAME,
        "source_url": PAGE_URL,
        "fetched_at": datetime.now(TZ).isoformat(timespec="seconds"),
        "as_of": str(df["as_of"].iloc[0]),
        "rows": int(len(df)),
        "by_risk": df["risk_level"].value_counts().to_dict(),
        "by_type": df["product_type"].value_counts().head(8).to_dict(),
        "note": "页面不含发行机构与历史收益；R2/R3 可用于与浦发货架交叉对照",
    }
    (home / "wealth_cib_onsale_meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    if progress:
        progress(f"兴业在售货架 {len(df)} 条 | 分布 {meta['by_risk']}")
    return df, meta


def load_cib_onsale(path: str | Path) -> pd.DataFrame:
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"兴业在售货架文件不存在: {p}")
    df = pd.read_csv(p, dtype={"product_code": str}, encoding="utf-8-sig")
    df["risk_level"] = df["risk_level"].fillna("").astype(str).str.upper()
    return df


# ---------------------------------------------------------------------------
# 发行机构回填（保守启发式，不臆造）
# ---------------------------------------------------------------------------

MANAGER_UNKNOWN = "以产品说明书为准"


def _ref_pairs(df: pd.DataFrame | None) -> list[tuple[str, str]]:
    """从已披露发行机构的货架里取出 (产品名, 发行机构) 对。"""
    if df is None or not len(df) or "product_name" not in df.columns:
        return []
    mcol = "manager" if "manager" in df.columns else ("issuer" if "issuer" in df.columns else None)
    if not mcol:
        return []
    names = df["product_name"].fillna("").astype(str)
    managers = df[mcol].fillna("").astype(str).str.strip()
    pairs = []
    for n, m in zip(names, managers):
        if not n.strip() or not m or m == MANAGER_UNKNOWN:
            continue
        pairs.append((n, m))
    return pairs


def backfill_managers(
    cib: pd.DataFrame,
    *references: pd.DataFrame | None,
    min_support: int = 3,
    min_purity: float = 0.9,
) -> tuple[pd.DataFrame, dict]:
    """用已披露发行机构的货架（兴银 / 浦发 / 中银）为兴业代销产品推断发行机构。

    规则（保守）：
    1) 产品基础名（去掉括号注释 / 「份额」/ 末尾份额字母）完全一致 → 直接采用；
    2) 否则按基础名前缀 8→4 字逐级回退，要求该前缀在参考货架里至少出现 ``min_support`` 次
       且 ≥ ``min_purity`` 属于同一机构；
    3) 仍未命中 → 保留「以产品说明书为准」（安全系数按 U 档 +0 计），不猜。
    """
    from collections import Counter

    from ..core.ranking import base_name

    out = cib.copy()
    total = len(out)
    if total == 0:
        return out, {"total": 0, "exact": 0, "prefix": 0, "filled": 0, "unmatched": 0, "by_manager": {}}
    if "manager" not in out.columns:
        out["manager"] = MANAGER_UNKNOWN
    out["manager"] = (
        out["manager"].fillna(MANAGER_UNKNOWN).astype(str).str.strip().replace({"": MANAGER_UNKNOWN})
    )
    name_col = "short_name" if "short_name" in out.columns else "product_name"
    names = out[name_col].fillna(out.get("product_name", "")).fillna("").astype(str)

    refs: list[tuple[str, str]] = []
    for ref in references:
        refs.extend(_ref_pairs(ref))
    exact: dict[str, str] = {}
    prefix_counter: dict[str, Counter] = {}
    for n, m in refs:
        b = base_name(n)
        if not b:
            continue
        exact.setdefault(b, m)
        for L in (4, 5, 6, 7, 8):
            if len(b) >= L:
                prefix_counter.setdefault(b[:L], Counter())[m] += 1

    def infer(name: str) -> tuple[str | None, str | None]:
        b = base_name(name)
        if not b:
            return None, None
        if b in exact:
            return exact[b], "exact"
        for L in (8, 7, 6, 5, 4):
            if len(b) < L:
                continue
            c = prefix_counter.get(b[:L])
            if not c:
                continue
            top, cnt = c.most_common(1)[0]
            tot = sum(c.values())
            if cnt >= min_support and cnt / tot >= min_purity:
                return top, "prefix"
        return None, None

    n_exact = n_prefix = 0
    for idx in out.index:
        if out.at[idx, "manager"] != MANAGER_UNKNOWN:
            continue
        m, how = infer(names.loc[idx])
        if not m:
            continue
        out.at[idx, "manager"] = m
        if how == "exact":
            n_exact += 1
        else:
            n_prefix += 1
    filled = n_exact + n_prefix
    stats = {
        "total": int(total),
        "exact": int(n_exact),
        "prefix": int(n_prefix),
        "filled": int(filled),
        "unmatched": int(total - filled),
        "coverage": round(filled / total, 4) if total else 0.0,
        "by_manager": out["manager"].value_counts().head(12).to_dict(),
        "method": "基础名精确匹配 -> 名称前缀(8→4字, ≥3只且≥90%同机构) 推断；未命中保留以产品说明书为准",
    }
    return out, stats
