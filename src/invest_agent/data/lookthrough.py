from __future__ import annotations

import json
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

from .. import normalize_code

TZ = timezone(timedelta(hours=8))


def _parse_quarter(text: str):
    m = re.search(r"(\d{4})\s*年\s*(\d)\s*季度", str(text))
    if not m:
        return (0, 0)
    return (int(m.group(1)), int(m.group(2)))


def _fetch_one(code: str, cache_dir: Path) -> tuple[str, list[dict]] | None:
    cache = cache_dir / f"{code}.json"
    if cache.exists():
        try:
            data = json.loads(cache.read_text(encoding="utf-8"))
            if data.get("items"):
                return data["quarter"], data["items"]
        except Exception:
            pass
    try:
        import akshare as ak
    except Exception:
        return None

    now = datetime.now(TZ)
    for year in (now.year, now.year - 1):
        try:
            df = ak.fund_portfolio_hold_em(symbol=code, date=str(year))
        except Exception:
            continue
        if df is None or len(df) == 0 or "股票名称" not in df.columns:
            continue
        df = df.copy()
        df["_q"] = df["季度"].map(_parse_quarter) if "季度" in df.columns else (0, 0)
        best = max(df["_q"])
        df = df[df["_q"] == best].copy()
        df["占净值比例"] = pd.to_numeric(df["占净值比例"], errors="coerce")
        df = df.dropna(subset=["占净值比例"]).sort_values("占净值比例", ascending=False).head(10)
        items = [
            {
                "stock_code": str(r.get("股票代码", "")),
                "stock_name": str(r.get("股票名称", "")),
                "weight_pct": round(float(r["占净值比例"]), 3),
            }
            for _, r in df.iterrows()
        ]
        if not items:
            continue
        quarter = str(df["季度"].iloc[0]) if "季度" in df.columns else str(year)
        cache_dir.mkdir(parents=True, exist_ok=True)
        cache.write_text(
            json.dumps(
                {
                    "code": code,
                    "quarter": quarter,
                    "items": items,
                    "fetched_at": now.isoformat(timespec="seconds"),
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        time.sleep(0.3)
        return quarter, items
    return None


def fetch_lookthrough(
    holdings: pd.DataFrame,
    funds: pd.DataFrame | None,
    data_dir: str | Path,
    max_funds: int = 5,
) -> dict:
    """Look through fund top-10 disclosed holdings into underlying companies.

    contribution_pct = holding weight in portfolio (%) * stock weight in fund (%)
    Disclosed holdings lag; not real-time.
    """
    if funds is None or holdings is None or not len(holdings):
        return {"top_companies": [], "skipped": [], "note": "无基金数据，跳过穿透。"}
    fund_codes = set(funds["code"].map(normalize_code))
    h = holdings.copy()
    h["product_code"] = h["product_code"].map(normalize_code)
    rows = h[h["product_code"].isin(fund_codes)].sort_values("amount_cny", ascending=False).head(max_funds)
    total = float(holdings["amount_cny"].sum())
    if total <= 0 or not len(rows):
        return {"top_companies": [], "skipped": [], "note": "持仓中没有可穿透的公募基金。"}

    cache_dir = Path(data_dir) / "fund_holdings"
    agg: dict[tuple[str, str], dict] = {}
    skipped: list[dict] = []
    periods: set[str] = set()
    for _, r in rows.iterrows():
        code = str(r["product_code"])
        res = _fetch_one(code, cache_dir)
        if not res:
            skipped.append({"product_code": code, "product_name": str(r["product_name"]), "reason": "未取到披露持仓"})
            continue
        quarter, items = res
        periods.add(quarter)
        w = float(r["amount_cny"]) / total
        for it in items:
            key = (it["stock_code"], it["stock_name"])
            ent = agg.setdefault(
                key,
                {"stock_code": key[0], "stock_name": key[1], "contribution_pct": 0.0, "via_funds": []},
            )
            ent["contribution_pct"] += w * float(it["weight_pct"])
            if code not in ent["via_funds"]:
                ent["via_funds"].append(code)

    top = sorted(agg.values(), key=lambda x: x["contribution_pct"], reverse=True)[:12]
    for x in top:
        x["contribution_pct"] = round(x["contribution_pct"], 3)
    return {
        "top_companies": top,
        "skipped": skipped,
        "report_periods": sorted(periods),
        "note": "穿透口径：持仓权重 × 基金最近披露报告期前十大重仓股权重，为估算，披露滞后、非实时。",
    }
