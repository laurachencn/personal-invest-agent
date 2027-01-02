from __future__ import annotations

from pathlib import Path

import pandas as pd

from .. import WINDOWS, normalize_code
from ..config import load_yaml

HOLDING_REQUIRED = ["channel", "product_code", "product_name", "product_type", "risk_bucket", "amount_cny"]
HOLDING_OPTIONAL = ["market", "note"]


def load_holdings(path: str | Path) -> pd.DataFrame:
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"Holdings CSV not found: {p}")
    df = pd.read_csv(
        p,
        dtype={"product_code": str, "channel": str, "product_name": str, "product_type": str, "risk_bucket": str},
        encoding="utf-8-sig",
    )
    missing = [c for c in HOLDING_REQUIRED if c not in df.columns]
    if missing:
        raise ValueError(f"Holdings CSV missing required columns: {missing}")
    for c in HOLDING_OPTIONAL:
        if c not in df.columns:
            df[c] = ""
    df["product_code"] = df["product_code"].fillna("").astype(str).str.strip()
    df["risk_bucket"] = df["risk_bucket"].fillna("").astype(str).str.strip()
    df.loc[df["risk_bucket"].str.upper().str.match(r"^R[1-5]$"), "risk_bucket"] = df["risk_bucket"].str.upper()
    df["risk_bucket"] = df["risk_bucket"].replace({"": "未标注"})
    df["amount_cny"] = pd.to_numeric(df["amount_cny"], errors="coerce")
    if df["amount_cny"].isna().any():
        bad = df[df["amount_cny"].isna()].index.tolist()
        raise ValueError(f"amount_cny must be numeric; bad rows (0-based): {bad[:10]}")
    if (df["amount_cny"] < 0).any():
        raise ValueError("amount_cny must be non-negative")
    for c in ["channel", "product_name", "product_type", "market", "note"]:
        df[c] = df[c].fillna("").astype(str).str.strip()
    df["market"] = df["market"].replace({"": "未标注"})
    return df.reset_index(drop=True)


def load_targets(rules_path: str | Path | None) -> dict[str, float]:
    if not rules_path:
        return {}
    cfg = load_yaml(rules_path)
    return {str(k): float(v) for k, v in (cfg.get("targets") or {}).items()}


def _r2(x) -> float | None:
    if pd.isna(x):
        return None
    return round(float(x), 2)


def _group(df: pd.DataFrame, col: str) -> list[dict]:
    total = float(df["amount_cny"].sum())
    g = df.groupby(col, as_index=False)["amount_cny"].sum().sort_values("amount_cny", ascending=False)
    out = []
    for _, row in g.iterrows():
        out.append(
            {
                "name": str(row[col]),
                "amount_cny": round(float(row["amount_cny"]), 2),
                "weight": round(float(row["amount_cny"]) / total * 100, 2) if total else 0.0,
            }
        )
    return out


def build_xray(
    holdings: pd.DataFrame,
    funds: pd.DataFrame | None,
    wealth: pd.DataFrame | None,
    targets: dict[str, float] | None = None,
) -> dict:
    """U1 step 1/2: portfolio x-ray (weights, returns, target gaps). All numbers computed here."""
    h = holdings.copy()
    total = float(h["amount_cny"].sum())
    if total <= 0:
        raise ValueError("Total portfolio amount must be > 0")
    h["weight"] = h["amount_cny"] / total * 100

    fmap: dict[str, dict] = {}
    if funds is not None and len(funds):
        for _, row in funds.drop_duplicates("code").iterrows():
            fmap[normalize_code(row["code"])] = row.to_dict()
    wmap: dict[str, dict] = {}
    if wealth is not None and len(wealth):
        for _, row in wealth.drop_duplicates("product_code").iterrows():
            wmap[str(row["product_code"])] = row.to_dict()

    for w in WINDOWS:
        h[w] = float("nan")
    h["purchase_status"] = ""
    h["data_status"] = "缺数据"
    h["matched_name"] = ""
    h["data_source"] = ""
    matched_fund_type = []

    for i, row in h.iterrows():
        code = str(row["product_code"]).strip()
        fkey = normalize_code(code)
        if code in wmap:
            w = wmap[code]
            for win in WINDOWS:
                h.at[i, win] = w.get(win)
            h.at[i, "purchase_status"] = "以平台为准"
            h.at[i, "data_status"] = "已匹配银行理财"
            h.at[i, "matched_name"] = str(w.get("product_name", ""))
            h.at[i, "data_source"] = str(w.get("source", ""))
            matched_fund_type.append(str(w.get("product_type", "")))
        elif fkey in fmap:
            f = fmap[fkey]
            for win in WINDOWS:
                h.at[i, win] = f.get(win)
            h.at[i, "purchase_status"] = str(f.get("purchase_status", ""))
            h.at[i, "data_status"] = "已匹配公募基金"
            h.at[i, "matched_name"] = str(f.get("name", ""))
            h.at[i, "data_source"] = str(f.get("source", ""))
            matched_fund_type.append(str(f.get("fund_type", "")))
        else:
            matched_fund_type.append("")
    h["matched_fund_type"] = matched_fund_type

    weighted_returns = {}
    for win in WINDOWS:
        known = h[h[win].notna()]
        cov = float(known["weight"].sum())
        if cov > 0:
            value = float((known["weight"] * known[win]).sum() / cov)
        else:
            value = None
        weighted_returns[win] = {"value": _r2(value), "coverage_pct": round(cov, 2)}

    target_rows = []
    by_bucket = {x["name"]: x["weight"] for x in _group(h, "risk_bucket")}
    if targets:
        for bucket, frac in targets.items():
            current = float(by_bucket.get(bucket, 0.0))
            target_pct = round(float(frac) * 100, 2)
            gap = round(target_pct - current, 2)
            if gap > 2:
                status = "低配"
            elif gap < -2:
                status = "超配"
            else:
                status = "达标"
            target_rows.append(
                {
                    "risk_bucket": bucket,
                    "target": target_pct,
                    "current": round(current, 2),
                    "gap": gap,
                    "status": status,
                }
            )

    holding_rows = []
    for _, row in h.sort_values("amount_cny", ascending=False).iterrows():
        holding_rows.append(
            {
                "channel": row["channel"],
                "product_code": row["product_code"],
                "product_name": row["product_name"],
                "matched_name": row["matched_name"],
                "product_type": row["product_type"],
                "risk_bucket": row["risk_bucket"],
                "amount_cny": round(float(row["amount_cny"]), 2),
                "weight": round(float(row["weight"]), 2),
                "market": row["market"],
                "ret_1m": _r2(row["ret_1m"]),
                "ret_3m": _r2(row["ret_3m"]),
                "ret_6m": _r2(row["ret_6m"]),
                "ret_12m": _r2(row["ret_12m"]),
                "purchase_status": row["purchase_status"],
                "data_status": row["data_status"],
                "data_source": row["data_source"],
            }
        )

    notes = []
    missing = h[h["data_status"] == "缺数据"]
    if len(missing):
        notes.append(
            f"{len(missing)} 只持仓未匹配到公开基金或银行理财数据（收益未知，未计入加权收益）："
            + "、".join(missing["product_name"].astype(str).tolist()[:5])
        )
    top = h.sort_values("weight", ascending=False).iloc[0]
    if float(top["weight"]) >= 40:
        notes.append(f"单一持仓集中度偏高：{top['product_name']} 占 {float(top['weight']):.1f}%")
    top_channel = _group(h, "channel")[0]
    if top_channel["weight"] >= 60:
        notes.append(f"单一渠道集中度偏高：{top_channel['name']} 占 {top_channel['weight']:.1f}%")

    return {
        "total_cny": round(total, 2),
        "holding_count": int(len(h)),
        "by_channel": _group(h, "channel"),
        "by_product_type": _group(h, "product_type"),
        "by_risk_bucket": _group(h, "risk_bucket"),
        "by_market": _group(h, "market"),
        "weighted_returns": weighted_returns,
        "targets": target_rows,
        "holdings": holding_rows,
        "notes": notes,
        "notes_note": "阶段收益为公开数据的区间收益（%）；组合加权收益按当前持仓权重对已知收益加权，非实际账户收益。",
    }
