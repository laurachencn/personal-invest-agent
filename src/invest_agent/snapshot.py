from __future__ import annotations

import json
import math
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

from . import DISCLAIMER, SCHEMA_VERSION
from .config import load_yaml
from .core.portfolio import build_xray, load_holdings, load_targets
from .core.screener import screen_candidates
from .data.funds import load_funds, read_funds_meta
from .data.wealth import load_wealth

TZ = timezone(timedelta(hours=8))


def to_jsonable(obj):
    if obj is None or isinstance(obj, (str, bool, int)):
        return obj
    if isinstance(obj, float):
        return None if (math.isnan(obj) or math.isinf(obj)) else obj
    if isinstance(obj, dict):
        return {str(k): to_jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [to_jsonable(v) for v in obj]
    try:
        if pd.isna(obj):
            return None
    except (TypeError, ValueError):
        pass
    return obj


def build_snapshot(
    *,
    holdings_path: str | Path,
    wealth_path: str | Path,
    rules_path: str | Path,
    funds_path: str | Path | None = None,
    lookthrough: dict | None = None,
    mode: str = "fixture",
    data_dir: str | Path | None = None,
) -> dict:
    holdings = load_holdings(holdings_path)
    wealth = load_wealth(wealth_path) if wealth_path else None
    funds = load_funds(funds_path) if funds_path else None
    rules = load_yaml(rules_path)
    targets = load_targets(rules_path)

    xray = build_xray(holdings, funds, wealth, targets)
    screening = rules.get("screening") or {}
    candidates = screen_candidates(funds, wealth, screening)

    gap_candidates = []
    for t in xray["targets"]:
        if t["status"] == "低配":
            bucket = candidates["by_bucket"].get(t["risk_bucket"])
            items = bucket["items"][:3] if bucket else []
            if items:
                gap_candidates.append(
                    {
                        "risk_bucket": t["risk_bucket"],
                        "gap": t["gap"],
                        "note": "按规则筛选的候选，仅供个人研究记录，不构成投资建议",
                        "items": items,
                    }
                )
            else:
                reason = (
                    "该档位暂无候选：未配置该档位筛选规则，或公开数据源不含对应品类（如货币基金不在开放式基金排行）。"
                    if bucket is None
                    else "该档位暂无符合规则的候选（申购状态、收益数据完整性等条件可能过严）。"
                )
                gap_candidates.append(
                    {
                        "risk_bucket": t["risk_bucket"],
                        "gap": t["gap"],
                        "note": reason,
                        "items": [],
                    }
                )

    dates: list[str] = []
    if wealth is not None and len(wealth):
        dates += wealth["as_of"].dropna().astype(str).tolist()
    if funds is not None and len(funds):
        dates += funds["nav_date"].dropna().astype(str).tolist()
    as_of = max(dates) if dates else ""

    data_sources = []
    if funds is not None:
        fm = read_funds_meta(data_dir) if data_dir else {}
        data_sources.append(
            {
                "name": "公募基金（净值/阶段收益/类型/申购状态）",
                "source": fm.get("source", "AkShare / 东方财富公开排行（或合成样例）"),
                "as_of": fm.get("as_of") or as_of,
                "note": "只读公开排行；不含用户持仓明细",
            }
        )
    if wealth is not None:
        data_sources.append(
            {
                "name": "银行理财 R2/R3 产品表",
                "source": "用户导入 CSV（支付宝/银行 App 抄录或导出）",
                "as_of": str(wealth["as_of"].max()) if len(wealth) else "",
                "note": "无公开 API；未抓取任何 App 数据",
            }
        )
    data_sources.append(
        {
            "name": "我的持仓",
            "source": "用户提供脱敏 CSV",
            "as_of": as_of,
            "note": "本地读取，不上传",
        }
    )

    look = lookthrough or {
        "top_companies": [],
        "skipped": [],
        "note": "未执行穿透：P0 合成样例用 fixtures 中的穿透样例；实时穿透用 --live-lookthrough。",
    }

    snap = {
        "schema_version": SCHEMA_VERSION,
        "meta": {
            "generated_at": datetime.now(TZ).isoformat(timespec="seconds"),
            "as_of": as_of,
            "currency": "CNY",
            "mode": mode,
            "schema_version": SCHEMA_VERSION,
            "disclaimer": DISCLAIMER,
            "data_note": "阶段收益单位为 %；组合加权收益 = 按当前持仓权重对已知区间收益加权（非实际账户收益）；R 档位以持仓/理财 CSV 标注为准，公募基金候选档位为品类映射的参考档位。",
        },
        "portfolio": xray,
        "candidates": candidates,
        "gap_candidates": gap_candidates,
        "lookthrough": look,
        "data_sources": data_sources,
    }
    return to_jsonable(snap)


def write_snapshot(snapshot: dict, out_path: str | Path) -> Path:
    p = Path(out_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    return p


def load_snapshot(path: str | Path) -> dict:
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"Snapshot not found: {p}")
    return json.loads(p.read_text(encoding="utf-8"))
