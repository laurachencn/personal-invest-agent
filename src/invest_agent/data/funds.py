from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

from .. import normalize_code
from ..risk import category_of, classify_fund_bucket, load_risk_rules

TZ = timezone(timedelta(hours=8))

FUND_FIELDS = [
    "code",
    "name",
    "fund_type",
    "category",
    "risk_bucket",
    "nav",
    "nav_date",
    "ret_1w",
    "ret_1m",
    "ret_3m",
    "ret_6m",
    "ret_12m",
    "fee",
    "purchase_status",
    "daily_limit",
    "source",
]


def normalize_funds(
    rank: pd.DataFrame,
    names: pd.DataFrame,
    purchase: pd.DataFrame,
    risk_path=None,
) -> pd.DataFrame:
    """Normalize raw AkShare tables into the local fund snapshot schema."""
    rules, default_bucket = load_risk_rules(risk_path)

    r = pd.DataFrame(
        {
            "code": rank["基金代码"].astype(str).str.zfill(6),
            "name": rank["基金简称"].astype(str),
            "nav": pd.to_numeric(rank["单位净值"], errors="coerce"),
            "nav_date": rank["日期"].astype(str),
            "ret_1w": pd.to_numeric(rank["近1周"], errors="coerce"),
            "ret_1m": pd.to_numeric(rank["近1月"], errors="coerce"),
            "ret_3m": pd.to_numeric(rank["近3月"], errors="coerce"),
            "ret_6m": pd.to_numeric(rank["近6月"], errors="coerce"),
            "ret_12m": pd.to_numeric(rank["近1年"], errors="coerce"),
            "fee": pd.to_numeric(rank.get("手续费"), errors="coerce")
            if "手续费" in rank.columns
            else pd.NA,
        }
    )
    r = r.drop_duplicates("code")

    n = names[["基金代码", "基金类型"]].copy()
    n["code"] = n["基金代码"].astype(str).str.zfill(6)
    n = n.rename(columns={"基金类型": "fund_type"}).drop(columns=["基金代码"]).drop_duplicates("code")
    out = r.merge(n, on="code", how="left")

    p = purchase[["基金代码", "申购状态", "日累计限定金额"]].copy()
    p["code"] = p["基金代码"].astype(str).str.zfill(6)
    p = p.rename(columns={"申购状态": "purchase_status", "日累计限定金额": "daily_limit"})
    p = p.drop(columns=["基金代码"]).drop_duplicates("code")
    p["purchase_status"] = p["purchase_status"].astype(str)
    p["daily_limit"] = pd.to_numeric(p["daily_limit"], errors="coerce")
    out = out.merge(p, on="code", how="left")

    out["fund_type"] = out["fund_type"].fillna("未分类").astype(str)
    out["category"] = out["fund_type"].map(category_of)
    out["risk_bucket"] = out["fund_type"].map(
        lambda x: classify_fund_bucket(x, rules, default_bucket)
    )
    out["purchase_status"] = out["purchase_status"].fillna("未知")
    out["source"] = "AkShare / 东方财富公开排行"
    return out[FUND_FIELDS]


def fetch_funds(data_dir: str | Path, risk_path: str | Path | None = None):
    """Fetch public fund ranking/type/purchase tables. Requires network."""
    import akshare as ak

    rank = ak.fund_open_fund_rank_em(symbol="全部")
    names = ak.fund_name_em()
    purchase = ak.fund_purchase_em()
    df = normalize_funds(rank, names, purchase, risk_path=risk_path)

    out_dir = Path(data_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    df.to_csv(out_dir / "funds.csv", index=False, encoding="utf-8-sig")
    meta = {
        "source": "AkShare / 东方财富公开排行（fund_open_fund_rank_em + fund_name_em + fund_purchase_em）",
        "fetched_at": datetime.now(TZ).isoformat(timespec="seconds"),
        "as_of": str(df["nav_date"].dropna().max()) if df["nav_date"].notna().any() else "",
        "rows": int(len(df)),
    }
    (out_dir / "funds_meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return df, meta


def load_funds(path: str | Path) -> pd.DataFrame:
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(
            f"Fund snapshot not found: {p}. Run `invest-agent refresh-funds` first, "
            "or pass --funds fixtures/funds.sample.csv."
        )
    df = pd.read_csv(p, dtype={"code": str}, encoding="utf-8-sig")
    df["code"] = df["code"].map(normalize_code)
    return df


def read_funds_meta(data_dir: str | Path) -> dict:
    p = Path(data_dir) / "funds_meta.json"
    if not p.exists():
        return {}
    return json.loads(p.read_text(encoding="utf-8"))
