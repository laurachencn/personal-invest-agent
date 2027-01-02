from __future__ import annotations

import pandas as pd

from .. import DISCLAIMER, WINDOWS, normalize_code


def _clean(x):
    if x is None:
        return None
    try:
        if pd.isna(x):
            return None
    except (TypeError, ValueError):
        pass
    if isinstance(x, float):
        return round(x, 6)
    return x


def screen_candidates(
    funds: pd.DataFrame | None,
    wealth: pd.DataFrame | None,
    screening: dict | None = None,
) -> dict:
    """Rule-based screening. Output is a candidate list, NOT investment advice."""
    s = screening or {}
    buckets = [str(b).upper() for b in s.get("buckets", ["R2", "R3"])]
    per_bucket = int(s.get("per_bucket", 4))
    rank_by = str(s.get("rank_by", "ret_12m"))
    require_all = bool(s.get("require_all_returns", True))
    exclude_tokens = [str(t) for t in s.get("exclude_purchase_status", ["暂停申购", "封闭"])]
    include_funds = bool(s.get("include_funds", True))
    include_wealth = bool(s.get("include_wealth", True))

    rows_by_bucket: dict[str, list[dict]] = {b: [] for b in buckets}

    if include_funds and funds is not None and len(funds):
        f = funds.copy()
        f["code"] = f["code"].map(normalize_code)
        for b in buckets:
            sub = f[f["risk_bucket"].astype(str).str.upper() == b]
            for _, row in sub.iterrows():
                status = str(row.get("purchase_status", "") or "")
                if any(tok in status for tok in exclude_tokens):
                    continue
                if require_all and any(pd.isna(row[w]) for w in WINDOWS):
                    continue
                if pd.isna(row.get(rank_by)):
                    continue
                rows_by_bucket[b].append(
                    {
                        "kind": "公募基金",
                        "product_code": row["code"],
                        "product_name": row["name"],
                        "product_type": row.get("fund_type", ""),
                        "category": row.get("category", ""),
                        "risk_bucket": b,
                        "risk_note": "参考档位（按品类映射，非渠道官方评级）",
                        "where": "支付宝 / 银行代销（请在平台搜索代码确认）",
                        "purchase_status": status,
                        "daily_limit": _clean(row.get("daily_limit")),
                        "ret_1m": _clean(row.get("ret_1m")),
                        "ret_3m": _clean(row.get("ret_3m")),
                        "ret_6m": _clean(row.get("ret_6m")),
                        "ret_12m": _clean(row.get("ret_12m")),
                        "as_of": str(row.get("nav_date", "") or ""),
                        "source": str(row.get("source", "AkShare / 东方财富公开排行")),
                    }
                )

    if include_wealth and wealth is not None and len(wealth):
        w = wealth.copy()
        for b in buckets:
            sub = w[w["risk_level"].astype(str).str.upper() == b]
            for _, row in sub.iterrows():
                status = str(row.get("purchase_status", "以平台为准") or "以平台为准")
                if any(tok in status for tok in exclude_tokens):
                    continue
                if require_all and any(pd.isna(row[x]) for x in WINDOWS):
                    continue
                if pd.isna(row.get(rank_by)):
                    continue
                rows_by_bucket[b].append(
                    {
                        "kind": "银行理财",
                        "product_code": str(row["product_code"]),
                        "product_name": str(row["product_name"]),
                        "product_type": str(row.get("product_type", "")),
                        "category": str(row.get("product_type", "")),
                        "risk_bucket": b,
                        "risk_note": "银行理财披露 R 级（以购买平台为准）",
                        "where": str(row.get("channel", "")),
                        "purchase_status": status,
                        "daily_limit": _clean(row.get("min_amount")),
                        "benchmark": str(row.get("benchmark", "")),
                        "ret_1m": _clean(row.get("ret_1m")),
                        "ret_3m": _clean(row.get("ret_3m")),
                        "ret_6m": _clean(row.get("ret_6m")),
                        "ret_12m": _clean(row.get("ret_12m")),
                        "as_of": str(row.get("as_of", "") or ""),
                        "source": str(row.get("source", "用户导入 CSV（银行理财）")),
                    }
                )

    out = {}
    for b in buckets:
        items = rows_by_bucket[b]
        items.sort(
            key=lambda r: (
                r.get(rank_by) if isinstance(r.get(rank_by), (int, float)) else float("-inf"),
                r.get("ret_6m") if isinstance(r.get("ret_6m"), (int, float)) else float("-inf"),
            ),
            reverse=True,
        )
        out[b] = {
            "risk_bucket": b,
            "eligible_count": len(items),
            "rank_by": rank_by,
            "items": items[:per_bucket],
        }

    return {
        "rules": {
            "buckets": buckets,
            "per_bucket": per_bucket,
            "rank_by": rank_by,
            "require_all_returns": require_all,
            "exclude_purchase_status": exclude_tokens,
        },
        "by_bucket": out,
        "disclaimer": DISCLAIMER,
        "note": "候选仅按规则（档位/品类/阶段收益/申购状态）排序筛选，未考虑你的风险承受能力、税务与个人情况，不构成投资建议。",
    }
