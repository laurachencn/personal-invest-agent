from __future__ import annotations

from pathlib import Path

import pandas as pd

WEALTH_REQUIRED = [
    "channel",
    "issuer",
    "product_name",
    "product_code",
    "risk_level",
    "product_type",
    "benchmark",
    "ret_1m",
    "ret_3m",
    "ret_6m",
    "ret_12m",
    "as_of",
    "source",
]
WEALTH_OPTIONAL = ["term", "source_url", "note", "min_amount"]
WEALTH_NUMERIC = ["ret_1m", "ret_3m", "ret_6m", "ret_12m", "min_amount"]
WEALTH_RISK_LEVELS = {"R1", "R2", "R3", "R4", "R5"}


def load_wealth(path: str | Path) -> pd.DataFrame:
    """Load user-provided bank wealth product CSV (R2/R3 etc.).

    Bank wealth data has no open API; this file is copied/exported by the user
    from bank apps or public disclosure pages. Missing returns stay NaN.
    """
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"Wealth CSV not found: {p}")
    df = pd.read_csv(p, dtype={"product_code": str, "channel": str, "risk_level": str}, encoding="utf-8-sig")
    missing = [c for c in WEALTH_REQUIRED if c not in df.columns]
    if missing:
        raise ValueError(f"Wealth CSV missing required columns: {missing}")
    for c in WEALTH_OPTIONAL:
        if c not in df.columns:
            df[c] = ""
    df["risk_level"] = df["risk_level"].astype(str).str.strip().str.upper()
    bad = df[~df["risk_level"].isin(WEALTH_RISK_LEVELS)]
    if len(bad):
        raise ValueError(
            "risk_level must be R1..R5; bad rows: "
            + ", ".join(str(i + 2) for i in bad.index[:10])
        )
    for c in WEALTH_NUMERIC:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    for c in ["channel", "issuer", "product_name", "product_code", "product_type", "benchmark", "as_of", "source"]:
        df[c] = df[c].fillna("").astype(str).str.strip()
    df["data_source"] = "用户导入 CSV（银行理财）"
    return df
