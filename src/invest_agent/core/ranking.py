"""银行理财「安全系数」评分与综合推荐（确定性规则，个人研究口径）。

安全系数（0-100，越高越稳）由四部分组成：
  档位基础分：R1 92 / R2 84 / R3 72 / R4 58 / R5 42（未标注 50）
  发行机构层级加分（config/wealth_issuers.yaml）：国有大行 +6 / 股份行 +4 / 城商行·农商行 +2 / 合资 +0
  产品类型：现金管理类 +4 / 固定收益类 +2 / 混合类 -6 / 权益类 -10
  期限流动性：<=30 天 0 / <=180 天 -1 / <=365 天 -2 / >365 天 -4
排序规则：安全系数降序；安全系数并列时，若可算「同渠道 × 同档位 × 同期限档」开放申购样本的
近1年期收益分位（仅兴银官网有近1年口径，n>=5），按分位高者优先；其余渠道收益口径不统一，不做收益比较。

说明：以上全部为个人规则评分，不是官方风险评级，也不构成投资建议。
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

import pandas as pd

from .. import DISCLAIMER
from ..config import load_yaml, repo_root
from .advisor import default_rules, parse_term_days, tenor_group

TZ = timezone(timedelta(hours=8))

RISK_BASE = {"R1": 92.0, "R2": 84.0, "R3": 72.0, "R4": 58.0, "R5": 42.0}
TYPE_ADJ = {"现金管理类": 4.0, "固定收益类": 2.0, "混合类": -6.0, "权益类": -10.0}
TENOR_ORDER = ["每日开放", "7天内", "8-30天", "31-90天", "91-180天", "181-365天", "1年以上", "未知"]
CHANNEL_ORDER = ["兴银理财官网", "浦发银行代销", "兴业银行代销", "中银理财官网"]

RANK_DISCLAIMER = (
    "安全系数与综合推荐是基于公开货架数据与个人规则的排序结果，不是官方风险评级，"
    "不构成投资建议或买卖指令；收益口径因渠道而异，理财非存款、产品有风险。"
)


def default_tiers() -> dict:
    """返回 {manager: {key,label,bonus}} 与默认层级。"""
    cfg = load_yaml(repo_root() / "config" / "wealth_issuers.yaml")
    mapping: dict[str, dict] = {}
    for t in cfg.get("tiers") or []:
        info = {"key": t["key"], "label": t["label"], "bonus": float(t.get("bonus", 0))}
        for m in t.get("managers") or []:
            mapping[str(m)] = info
    default = cfg.get("default") or {"key": "U", "label": "未归类（以产品说明书为准）", "bonus": 0}
    return {"mapping": mapping, "default": {"key": default["key"], "label": default["label"], "bonus": float(default.get("bonus", 0))}}


def normalize_manager(name) -> str:
    s = str(name or "").strip()
    s = re.sub(r"(有限责任公司|股份有限公司|有限公司)$", "", s)
    if s == "以产品说明书为准" or s == "":
        return "以产品说明书为准"
    return s


def tier_of(manager: str, tiers: dict) -> dict:
    m = normalize_manager(manager)
    if m in tiers["mapping"]:
        return tiers["mapping"][m]
    if m == "兴银理财":
        return tiers["mapping"].get("兴银理财", tiers["default"])
    return tiers["default"]


_TERM_DAYS_RE = re.compile(r"(\d+(?:\.\d+)?)\s*个月|(\d+)\s*天")


def _term_days_from_desc(desc: str) -> float | None:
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
        return round(float(m.group(1)) * 30 + 30, 0)
    m = re.search(r"(\d+(?:\.\d+)?)\s*个月", s)
    if m:
        return round(float(m.group(1)) * 30, 0)
    m = re.search(r"(\d+)\s*天", s)
    if m:
        return float(m.group(1))
    return None


def _term_days_of(row: dict) -> float | None:
    """以渠道给出的期限描述为准；不用产品名里的「日开」兜底（可能同时是最短持有期产品）。"""
    d = row.get("term_days")
    try:
        if d is not None and not pd.isna(d):
            return float(d)
    except (TypeError, ValueError):
        pass
    return _term_days_from_desc(row.get("term_desc") or row.get("term") or "")


def term_adj(term_days: float | None) -> float:
    if term_days is None:
        return 0.0
    if term_days <= 30:
        return 0.0
    if term_days <= 180:
        return -1.0
    if term_days <= 365:
        return -2.0
    return -4.0


def score_structural(row: dict, tiers: dict) -> tuple[float, dict]:
    risk = str(row.get("risk_level") or "").upper()
    base = RISK_BASE.get(risk, 50.0)
    tinfo = tier_of(str(row.get("manager") or ""), tiers)
    ptype = str(row.get("product_type") or "")
    tadj = TYPE_ADJ.get(ptype, 0.0)
    td = _term_days_of(row)
    ladj = term_adj(td)
    safety = max(0.0, min(100.0, base + tinfo["bonus"] + tadj + ladj))
    return round(safety, 1), {
        "risk_base": base,
        "tier_key": tinfo["key"],
        "tier_label": tinfo["label"],
        "tier_bonus": tinfo["bonus"],
        "type_adj": tadj,
        "term_adj": ladj,
    }


def base_name(name: str) -> str:
    """把同一产品的不同份额（A/B/C/D...、…D份额）归并为同一基础名，用于去重。"""
    s = str(name or "").strip()
    s = re.sub(r"[（(][^（）()]*[）)]\s*[A-Za-z]?\s*$", "", s)
    s = re.sub(r"份额$", "", s)
    s = re.sub(r"[A-Za-z]$", "", s)
    s = re.sub(r"\s+", "", s)
    return s


# ---------------------------------------------------------------------------
# 统一各渠道货架为同一张表
# ---------------------------------------------------------------------------

def _col(df: pd.DataFrame, name: str, default: str = "") -> pd.Series:
    """取列；列缺失或为空时回退到 default（返回 Series，避免标量 .fillna 报错）。"""
    if name in df.columns:
        s = df[name]
        return s.where(s.notna(), default).astype(str)
    return pd.Series([default] * len(df), index=df.index, dtype=object)


def _unify_xingyin(df: pd.DataFrame) -> pd.DataFrame:
    out = pd.DataFrame(
        {
            "channel": "兴银理财官网",
            "source": _col(df, "source", "兴银理财官网公开数据"),
            "product_code": df["product_code"].astype(str),
            "product_name": df["product_name"].astype(str),
            "manager": "兴银理财",
            "product_type": _col(df, "product_type", ""),
            "risk_level": df["risk_level"].astype(str).str.upper(),
            "currency": _col(df, "currency", "CNY"),
            "term_desc": _col(df, "term", ""),
            "term_days": pd.to_numeric(df["term_days"], errors="coerce") if "term_days" in df.columns else pd.NA,
            "purchase_status": _col(df, "purchase_status", ""),
            "rate_value": None,
            "rate_basis": "",
            "ret_12m": pd.to_numeric(df["ret_12m"], errors="coerce") if "ret_12m" in df.columns else pd.NA,
            "source_url": _col(df, "source_url", ""),
        }
    )
    return out


def _unify_spdb(df: pd.DataFrame) -> pd.DataFrame:
    out = pd.DataFrame(
        {
            "channel": "浦发银行代销",
            "source": _col(df, "source", "浦发银行官网公开货架"),
            "product_code": df["product_code"].astype(str),
            "product_name": df["product_name"].astype(str),
            "manager": _col(df, "manager", "以产品说明书为准"),
            "product_type": _col(df, "product_type", "以产品说明书为准"),
            "risk_level": df["risk_level"].astype(str).str.upper(),
            "currency": _col(df, "currency", "CNY"),
            "term_desc": _col(df, "term_desc", ""),
            "term_days": pd.to_numeric(df["term_days"], errors="coerce") if "term_days" in df.columns else pd.NA,
            "purchase_status": _col(df, "purchase_status", ""),
            "rate_value": pd.to_numeric(df["rate_value"], errors="coerce") if "rate_value" in df.columns else pd.NA,
            "rate_basis": _col(df, "rate_basis", ""),
            "ret_12m": pd.NA,
            "source_url": _col(df, "source_url", ""),
        }
    )
    return out


def _unify_cib(df: pd.DataFrame) -> pd.DataFrame:
    out = pd.DataFrame(
        {
            "channel": "兴业银行代销",
            "source": _col(df, "source", "兴业银行官网公开代销货架"),
            "product_code": df["product_code"].astype(str),
            "product_name": df["product_name"].astype(str),
            "manager": _col(df, "manager", "以产品说明书为准").replace({"": "以产品说明书为准"}),
            "product_type": _col(df, "product_type", ""),
            "risk_level": df["risk_level"].astype(str).str.upper(),
            "currency": _col(df, "currency", "CNY"),
            "term_desc": _col(df, "term_desc", ""),
            "term_days": pd.to_numeric(df["term_days"], errors="coerce") if "term_days" in df.columns else pd.NA,
            "purchase_status": "在售",
            "rate_value": None,
            "rate_basis": "",
            "ret_12m": pd.NA,
            "source_url": _col(df, "source_url", ""),
        }
    )
    return out


def _unify_bocwm(df: pd.DataFrame) -> pd.DataFrame:
    out = pd.DataFrame(
        {
            "channel": "中银理财官网",
            "source": _col(df, "source", "中银理财官网公开产品货架"),
            "product_code": df["product_code"].astype(str),
            "product_name": df["product_name"].astype(str),
            "manager": _col(df, "manager", "中银理财").replace({"": "中银理财"}),
            "product_type": _col(df, "product_type", ""),
            "risk_level": df["risk_level"].astype(str).str.upper(),
            "currency": _col(df, "currency", "CNY"),
            "term_desc": _col(df, "term_desc", ""),
            "term_days": pd.to_numeric(df["term_days"], errors="coerce") if "term_days" in df.columns else pd.NA,
            "purchase_status": _col(df, "purchase_status", "在售"),
            "rate_value": None,
            "rate_basis": "",
            "ret_12m": pd.NA,
            "source_url": _col(df, "source_url", ""),
        }
    )
    return out


# ---------------------------------------------------------------------------
# 评分 + 排名
# ---------------------------------------------------------------------------

def _add_scores(df: pd.DataFrame, tiers: dict, rules: dict) -> pd.DataFrame:
    out = df.copy()
    if out.empty:
        for c in ("safety", "perf_pct", "perf_adj", "score", "tenor", "tier_key", "tier_label", "base_name"):
            out[c] = pd.Series(dtype=object if c in ("tenor", "tier_key", "tier_label", "base_name") else float)
        return out
    saf = []
    meta = []
    tenor = []
    for _, r in out.iterrows():
        s, m = score_structural(r.to_dict(), tiers)
        saf.append(s)
        meta.append(m)
        tenor.append(tenor_group(_term_days_of(r.to_dict()), rules))
    out["safety"] = saf
    out["tier_key"] = [m["tier_key"] for m in meta]
    out["tier_label"] = [m["tier_label"] for m in meta]
    out["tenor"] = tenor
    out["base_name"] = out["product_name"].map(base_name)

    # 近1年期收益分位：仅对「同渠道、同档位、同期限档」可取到近1年收益的开放申购样本计算
    out["perf_pct"] = pd.NA
    out["perf_adj"] = 0.0
    usable = out[
        out["ret_12m"].notna()
        & out["purchase_status"].isin(["开放申购", "在售"])
        & out["risk_level"].isin(["R2", "R3"])
    ]
    min_n = int(rules.get("min_peer_sample", 5))
    for (ch, risk, tg), g in usable.groupby(["channel", "risk_level", "tenor"]):
        vals = g["ret_12m"].astype(float)
        if len(vals) < min_n:
            continue
        pcts = vals.rank(pct=True, method="max") * 100.0
        for idx in g.index:
            v = float(out.at[idx, "ret_12m"])
            p = round(float((vals <= v).mean() * 100.0), 1)
            out.at[idx, "perf_pct"] = p
            out.at[idx, "perf_adj"] = round((p - 50.0) / 50.0 * 3.0, 2)
    out["score"] = pd.to_numeric(out["safety"], errors="coerce").round(2)
    return out


def _item(row: pd.Series, perf_metric_label: str = "近1年") -> dict:
    pd_ = row.get("perf_pct")
    perf = None if pd.isna(pd_) else float(pd_)
    rate = row.get("rate_value")
    rate = None if pd.isna(rate) else float(rate)
    r12 = row.get("ret_12m")
    r12 = None if pd.isna(r12) else float(r12)
    td = row.get("term_days")
    td = None if pd.isna(td) else float(td)
    return {
        "product_code": str(row.get("product_code")),
        "product_name": str(row.get("product_name")),
        "manager": str(row.get("manager")),
        "tier_key": str(row.get("tier_key")),
        "tier_label": str(row.get("tier_label")),
        "channel": str(row.get("channel")),
        "risk_level": str(row.get("risk_level")),
        "product_type": str(row.get("product_type") or ""),
        "term_desc": str(row.get("term_desc") or ""),
        "term_days": td,
        "tenor": str(row.get("tenor")),
        "purchase_status": str(row.get("purchase_status") or ""),
        "rate_value": rate,
        "rate_basis": str(row.get("rate_basis") or ""),
        "ret_12m": r12,
        "perf_pct": perf,
        "safety": float(row.get("safety")),
        "score": float(row.get("score")),
        "source_url": str(row.get("source_url") or ""),
    }


def _sort_key(df: pd.DataFrame) -> pd.DataFrame:
    return df.sort_values(["safety", "perf_pct", "product_code"], ascending=[False, False, True], na_position="last")


def rank_universe(
    spdb: pd.DataFrame | None = None,
    cib: pd.DataFrame | None = None,
    xingyin: pd.DataFrame | None = None,
    bocwm: pd.DataFrame | None = None,
    *,
    tiers: dict | None = None,
    rules: dict | None = None,
    in_sale_only: bool = True,
) -> pd.DataFrame:
    """把各渠道货架统一打分，返回带 safety/score/tenor 的明细表（未按渠道拆分）。"""
    tiers = tiers or default_tiers()
    rules = rules or default_rules()
    cib_stats = None
    if cib is not None and len(cib):
        # 兴业代销货架不披露发行机构：用已披露机构的货架按名称保守回填（未命中保留原样）
        try:
            from ..data.cib_onsale import backfill_managers

            xy_ref = xingyin
            if (
                xingyin is not None
                and len(xingyin)
                and "manager" not in xingyin.columns
                and "issuer" not in xingyin.columns
            ):
                xy_ref = xingyin.assign(manager="兴银理财")
            cib, cib_stats = backfill_managers(cib, xy_ref, spdb, bocwm)
        except Exception:  # noqa: BLE001
            cib_stats = None
    frames = []
    if xingyin is not None and len(xingyin):
        frames.append(_unify_xingyin(xingyin))
    if spdb is not None and len(spdb):
        frames.append(_unify_spdb(spdb))
    if cib is not None and len(cib):
        frames.append(_unify_cib(cib))
    if bocwm is not None and len(bocwm):
        frames.append(_unify_bocwm(bocwm))
    if not frames:
        return pd.DataFrame()
    df = pd.concat(frames, ignore_index=True)
    if in_sale_only:
        if "purchase_status" in df.columns:
            df = df[df["purchase_status"].isin(["在售", "开放申购", "募集期"])]
    df = df[df["currency"].fillna("CNY").astype(str) == "CNY"]
    df = df[df["risk_level"].isin(["R1", "R2", "R3", "R4"])]
    out = _add_scores(df.reset_index(drop=True), tiers, rules)
    if cib_stats is not None:
        out.attrs["cib_manager_stats"] = cib_stats
    return out


def build_ranking(
    spdb: pd.DataFrame | None = None,
    cib: pd.DataFrame | None = None,
    xingyin: pd.DataFrame | None = None,
    bocwm: pd.DataFrame | None = None,
    *,
    tiers: dict | None = None,
    rules: dict | None = None,
    top_per_group: int = 3,
) -> dict:
    """生成 snapshot.ranking：机构层级 + 各渠道分档推荐板 + 跨渠道「综合推荐」sections。"""
    tiers = tiers or default_tiers()
    rules = rules or default_rules()
    universe = rank_universe(spdb, cib, xingyin, bocwm, tiers=tiers, rules=rules, in_sale_only=True)
    cib_stats = universe.attrs.get("cib_manager_stats") if len(universe) else None

    channels_meta = {}
    for name, df in (
        ("兴银理财官网", xingyin),
        ("浦发银行代销", spdb),
        ("兴业银行代销", cib),
        ("中银理财官网", bocwm),
    ):
        if df is None or not len(df):
            continue
        sub = universe[universe["channel"] == name]
        channels_meta[name] = {
            "in_sale": int(len(sub)),
            "R2": int((sub["risk_level"] == "R2").sum()),
            "R3": int((sub["risk_level"] == "R3").sum()),
        }

    # 机构层级汇总（用全量在售货架计数）
    issuer_counts: dict[str, int] = {}
    if len(universe):
        for m, g in universe.groupby("manager"):
            issuer_counts[str(m)] = int(len(g))
    tier_order = {"S": 0, "A": 1, "B": 2, "C": 3, "U": 4}
    issuers = []
    for m, cnt in issuer_counts.items():
        info = tier_of(m, tiers)
        issuers.append(
            {
                "manager": m,
                "tier_key": info["key"],
                "tier_label": info["label"],
                "tier_bonus": info["bonus"],
                "in_sale": cnt,
            }
        )
    issuers.sort(key=lambda x: (tier_order.get(x["tier_key"], 9), -x["in_sale"], x["manager"]))

    boards: list[dict] = []
    if len(universe):
        for ch in CHANNEL_ORDER:
            sub_ch = universe[universe["channel"] == ch]
            if not len(sub_ch):
                continue
            for bucket in ("R2", "R3"):
                sub = sub_ch[sub_ch["risk_level"] == bucket]
                if not len(sub):
                    continue
                for tenor in TENOR_ORDER:
                    g = sub[sub["tenor"] == tenor]
                    if not len(g):
                        continue
                    g = _sort_key(g).head(top_per_group)
                    items = [_item(r) for _, r in g.iterrows()]
                    boards.append(
                        {
                            "channel": ch,
                            "risk_level": bucket,
                            "tenor": tenor,
                            "total": int(len(sub[sub["tenor"] == tenor])),
                            "items": items,
                        }
                    )

    # 跨渠道「综合推荐」：每个档位 × 期限档，每个渠道各取最优 1 只，按基础名去重
    sections: list[dict] = []
    for bucket in ("R2", "R3"):
        for tenor in TENOR_ORDER:
            base = universe[(universe["risk_level"] == bucket) & (universe["tenor"] == tenor)]
            if not len(base):
                continue
            picked: list[dict] = []
            seen: set[str] = set()
            for ch in CHANNEL_ORDER:
                cand = _sort_key(base[base["channel"] == ch])
                for _, r in cand.iterrows():
                    bn = str(r.get("base_name") or "")
                    if bn in seen:
                        continue
                    seen.add(bn)
                    picked.append(_item(r))
                    break
            if picked:
                sections.append(
                    {
                        "risk_level": bucket,
                        "tenor": tenor,
                        "items": picked,
                        "note": "每个渠道各取安全系数最高 1 只（并列时近1年收益分位高者优先）；同名不同渠道已去重",
                    }
                )

    dates = []
    for df in (spdb, cib, xingyin, bocwm):
        if df is not None and len(df) and "as_of" in df.columns:
            dates += [str(v) for v in df["as_of"].dropna().tolist()]
    as_of = max(dates)[:10] if dates else ""

    return {
        "as_of": as_of,
        "method": {
            "risk_base": RISK_BASE,
            "type_adj": TYPE_ADJ,
            "tier_bonus": "国有大行 +6 / 股份行 +4 / 城商行·农商行 +2 / 合资 +0（见 config/wealth_issuers.yaml）",
            "term_adj": "<=30天 0 / <=180天 -1 / <=365天 -2 / >365天 -4",
            "perf_pct": "同渠道×同档位×同期限档 开放申购样本(n>=5) 的近1年期收益分位；仅兴银官网有近1年收益口径，其余渠道不参与收益比较",
            "ranking_rule": "安全系数降序；并列时有收益分位者优先（分位高者在前），再按产品代码",
            "cib_manager_backfill": "兴业代销货架不披露发行机构：用兴银/浦发/中银货架按基础名精确匹配，或名称前缀(8→4字, ≥3只且≥90%同机构)推断；未命中记「以产品说明书为准」(U 档 +0)",
            "cib_manager_stats": cib_stats,
            "note": "个人规则评分，不是官方风险评级；收益口径因渠道而异，不可直接横向比较。",
        },
        "channels": channels_meta,
        "issuers": issuers,
        "boards": boards,
        "sections": sections,
        "disclaimer": RANK_DISCLAIMER,
    }
