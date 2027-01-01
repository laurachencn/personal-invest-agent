"""换仓 / 持有建议引擎（确定性规则，LLM 只负责转述）。

输入：一条持仓（产品 + 已持有天数，可选金额/渠道）+ 同类产品池 + 规则。
输出：action ∈ {hold, watch, switch_candidate, locked, maturity_plan, insufficient_data}
      + 理由（逐条可追溯）+ 同组优选替代（含 1/3/6/12 月收益、费率、申购状态）+ 固定声明。
"""
from __future__ import annotations

from datetime import date, datetime, timezone, timedelta
from typing import Callable

import pandas as pd

from .. import DISCLAIMER
from ..config import load_yaml, repo_root

TZ = timezone(timedelta(hours=8))
ACTION_LABELS = {
    "hold": "持有",
    "watch": "观察",
    "switch_candidate": "换仓候选",
    "locked": "锁定期",
    "maturity_plan": "到期再配置",
    "insufficient_data": "数据不足",
}
OPEN_STATUSES = {"开放申购", "募集期"}
METRIC_LABELS = {"ret_1m": "近1月", "ret_3m": "近3月", "ret_6m": "近6月", "ret_12m": "近1年"}


def default_rules() -> dict:
    return load_yaml(repo_root() / "config" / "action_rules.yaml")


def _num(value) -> float | None:
    if value is None:
        return None
    if isinstance(value, (int, float)) and not pd.isna(value):
        return float(value)
    s = str(value).strip().replace("%", "")
    if s in ("", "nan", "None", "--", "-"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _days_from_text(value) -> float | None:
    s = str(value or "")
    digits = "".join(ch for ch in s if ch.isdigit())
    return float(digits) if digits else None


def parse_term_days(row: dict) -> float | None:
    d = _num(row.get("term_days"))
    if d is not None:
        return d
    name = str(row.get("product_name") or "")
    term = str(row.get("term") or "")
    for txt in (term, name):
        if "每日" in txt or "日开" in txt:
            return 1.0
        # 30天 / 90天持有
        digits = _days_from_text(txt)
        if digits:
            return digits
    return None


def tenor_group(term_days: float | None, rules: dict) -> str:
    if term_days is None:
        return "未知"
    for g in rules.get("tenor_groups", []):
        if term_days <= g["max_days"]:
            return g["name"]
    return "1年以上"


def _parse_date(value) -> date | None:
    s = str(value or "").strip()[:10]
    if not s:
        return None
    try:
        return datetime.strptime(s, "%Y-%m-%d").date()
    except ValueError:
        return None


def _window_rows(row: dict) -> dict[str, float | None]:
    return {w: _num(row.get(w)) for w in ("ret_1m", "ret_3m", "ret_6m", "ret_12m")}


def advise(product: dict, held_days: int, peers: pd.DataFrame, rules: dict | None = None) -> dict:
    rules = rules or default_rules()
    as_of = str(product.get("as_of") or datetime.now(TZ).strftime("%Y-%m-%d"))[:10]
    as_of_date = _parse_date(as_of) or datetime.now(TZ).date()
    code = str(product.get("product_code") or "")
    risk = str(product.get("risk_level") or "").upper()
    term_days = parse_term_days(product)
    group = tenor_group(term_days, rules)
    requested_group = group
    open_form = str(product.get("open_form") or "")
    rets = _window_rows(product)
    pct_metric = rules.get("percentile_metric", "ret_12m")
    switch_metric = rules.get("switch_metric", "ret_3m")
    min_sample = int(rules.get("min_peer_sample", 5))

    # ---------- peer universe (same risk + same tenor group, broad list-level data) ----------
    universe = peers.copy() if peers is not None else pd.DataFrame()
    if len(universe):
        universe = universe[universe["product_code"].astype(str) != code]
        if risk:
            universe = universe[universe["risk_level"].astype(str).str.upper() == risk]
        if "currency" in universe.columns:
            cur_ccy = str(product.get("currency") or "CNY")
            universe = universe[universe["currency"].fillna("CNY").astype(str) == cur_ccy]
        if group != "未知" and "term_days" in universe.columns:
            ug = universe.apply(lambda r: tenor_group(parse_term_days(r.to_dict()), rules), axis=1)
            same = universe[ug == group]
            if len(same) >= min_sample:
                universe = same
            else:
                group = "未知"  # fall back to risk-only comparison, flagged in notes
        else:
            group = "未知"

    metric_vals = pd.to_numeric(universe[pct_metric], errors="coerce") if len(universe) and pct_metric in universe.columns else pd.Series([], dtype=float)
    metric_vals = metric_vals.dropna()
    cur_pct_val = rets.get(pct_metric)

    percentile = None
    median = None
    if cur_pct_val is not None and len(metric_vals) >= min_sample:
        percentile = round(float((metric_vals <= cur_pct_val).mean() * 100.0), 1)
        median = round(float(metric_vals.median()), 3)

    # ---------- lock / maturity state ----------
    due = _parse_date(product.get("due_date"))
    lock_remaining = None
    locked_reason = ""
    if open_form == "封闭式":
        if due and due > as_of_date:
            lock_remaining = (due - as_of_date).days
            locked_reason = f"封闭式产品，到期日 {due.isoformat()}（剩余 {lock_remaining} 天），到期前不可赎回"
        elif term_days and held_days < term_days:
            lock_remaining = int(term_days - held_days)
            locked_reason = f"封闭式产品，剩余约 {lock_remaining} 天"
    elif term_days and term_days > 1 and held_days < term_days:
        lock_remaining = int(term_days - held_days)
        locked_reason = f"最短持有期 {int(term_days)} 天，还差 {lock_remaining} 天可赎回"

    due_soon = None
    if due and 0 <= (due - as_of_date).days <= int(rules.get("maturity_watch_days", 90)):
        due_soon = (due - as_of_date).days

    # ---------- alternatives among enriched peers (same risk + same group) ----------
    alt_metric = switch_metric if rets.get(switch_metric) is not None else "ret_12m"
    cur_alt_val = rets.get(alt_metric)
    alternatives: list[dict] = []
    eligible_alt_count = 0
    alt_median = None
    if cur_alt_val is not None and len(universe) and alt_metric in universe.columns:
        cand = universe.copy()
        cand[alt_metric] = pd.to_numeric(cand[alt_metric], errors="coerce")
        cand = cand[cand[alt_metric].notna()]
        if len(cand) >= 1:
            alt_median = round(float(cand[alt_metric].median()), 3)
            gapp = float(rules.get("switch_gap_pct", 0.40))
            better = cand[cand[alt_metric] >= cur_alt_val + gapp]
            if "purchase_status" in better.columns:
                better = better[better["purchase_status"].isin(OPEN_STATUSES) | (better["purchase_status"].astype(str) == "")]
            better = better.sort_values(alt_metric, ascending=False)
            eligible_alt_count = int(len(better))
            better = better.head(3)
            for _, r in better.iterrows():
                d = r.to_dict()
                alternatives.append(
                    {
                        "product_code": str(d.get("product_code")),
                        "product_name": d.get("product_name"),
                        "short_name": d.get("short_name", ""),
                        "risk_level": d.get("risk_level"),
                        "product_type": d.get("product_type", ""),
                        "term": d.get("term", ""),
                        "term_days": _num(d.get("term_days")),
                        "tenor_group": tenor_group(parse_term_days(d), rules),
                        "purchase_status": d.get("purchase_status", ""),
                        "ret_1m": _num(d.get("ret_1m")),
                        "ret_3m": _num(d.get("ret_3m")),
                        "ret_6m": _num(d.get("ret_6m")),
                        "ret_12m": _num(d.get("ret_12m")),
                        "adv_gap_pp": round(float(d.get(alt_metric)) - cur_alt_val, 3),
                        "management_fee": _num(d.get("management_fee")),
                        "sales_fee": _num(d.get("sales_fee")),
                        "custody_fee": _num(d.get("custody_fee")),
                        "redemption_fee": _num(d.get("redemption_fee")),
                        "channel": d.get("channel", ""),
                        "issuer": d.get("issuer", ""),
                        "source": d.get("source", ""),
                        "source_url": d.get("source_url", ""),
                        "as_of": d.get("as_of", ""),
                    }
                )

    # ---------- decision ----------
    reasons: list[str] = []
    notes: list[str] = []
    action = "watch"
    under_pct = float(rules.get("underperform_percentile", 30))
    under_gap = float(rules.get("underperform_gap_pct", 0.30))
    min_days = int(rules.get("min_held_days_to_switch", 7))

    if due_soon is not None and lock_remaining is not None and lock_remaining <= due_soon:
        action = "maturity_plan"
        reasons.append(f"持有产品将于 {due_soon} 天后到期，进入再配置评估窗口")
    elif lock_remaining is not None and lock_remaining > 0:
        action = "locked"
        reasons.append(locked_reason)
    elif held_days < min_days:
        action = "watch"
        reasons.append(f"持有仅 {held_days} 天（< {min_days} 天），短期赎回费/确认规则通常不划算，先观察")
    elif percentile is None:
        action = "insufficient_data"
        reasons.append(f"同风险档位+同期限样本不足（需 >= {min_sample} 只可比产品），暂不给出换仓判断")
    else:
        gap_to_median = round(cur_pct_val - median, 3)
        under = percentile <= under_pct and (median - cur_pct_val) >= under_gap
        if under:
            if alternatives:
                action = "switch_candidate"
                reasons.append(
                    f"同类同期限近1年收益分位 {percentile}%（<= {under_pct:.0f}%），低于中位数 {abs(gap_to_median):.2f}pp"
                )
                reasons.append(
                    f"同组有 {len(alternatives)} 只候选在{METRIC_LABELS.get(alt_metric, alt_metric)}收益上高出当前 "
                    f">= {rules.get('switch_gap_pct', 0.40)}pp，且处于开放申购/募集期"
                )
            else:
                action = "watch"
                reasons.append(
                    f"同类同期限近1年收益分位 {percentile}%（落后），但未找到{METRIC_LABELS.get(alt_metric, alt_metric)}明显更优且可申购的同组产品"
                )
        elif percentile >= 50:
            action = "hold"
            reasons.append(f"同类同期限近1年收益分位 {percentile}%（>= 50%），近1年收益不低于中位数")
        else:
            action = "watch"
            reasons.append(f"同类同期限近1年收益分位 {percentile}%，处于中下游但未达到落后阈值，继续观察")

    if alternatives and action in ("locked", "watch", "hold"):
        notes.append("已列出同组优选替代品供到期/开放后评估；当前时点不构成换仓指令")

    if group == "未知" and requested_group != "未知":
        notes.append(f"同期限（{requested_group}）可比样本不足，比较已退化为同风险档位")
    elif group == "未知":
        notes.append("未识别到可靠期限/最短持有期，同组比较退化为同风险档位比较")
    if cur_pct_val is None:
        notes.append(f"当前产品缺少{METRIC_LABELS.get(pct_metric, pct_metric)}数据，分位判断缺失")
    if rets.get(alt_metric) is None:
        notes.append(f"当前产品缺少{METRIC_LABELS.get(alt_metric, alt_metric)}数据，替代品比较参考近1年收益")

    return {
        "as_of": as_of,
        "held_days": int(held_days),
        "action": action,
        "action_label": ACTION_LABELS.get(action, action),
        "reasons": reasons,
        "notes": notes,
        "product": {
            "product_code": code,
            "product_name": product.get("product_name"),
            "short_name": product.get("short_name", ""),
            "risk_level": risk,
            "product_type": product.get("product_type", ""),
            "term": product.get("term", ""),
            "term_days": term_days,
            "tenor_group": group,
            "open_form": open_form,
            "purchase_status": product.get("purchase_status", ""),
            "due_date": product.get("due_date", ""),
            "ret_1m": rets.get("ret_1m"),
            "ret_3m": rets.get("ret_3m"),
            "ret_6m": rets.get("ret_6m"),
            "ret_12m": rets.get("ret_12m"),
            "management_fee": _num(product.get("management_fee")),
            "sales_fee": _num(product.get("sales_fee")),
            "custody_fee": _num(product.get("custody_fee")),
            "redemption_fee": _num(product.get("redemption_fee")),
            "channel": product.get("channel", ""),
            "issuer": product.get("issuer", ""),
            "source": product.get("source", ""),
            "source_url": product.get("source_url", ""),
        },
        "peer_stats": {
            "peer_count": int(len(universe)),
            "percentile_metric": pct_metric,
            "percentile": percentile,
            "peer_median": median,
            "switch_metric": alt_metric,
            "switch_peer_median": alt_median,
            "switch_peer_count": eligible_alt_count,
        },
        "alternatives": alternatives,
        "disclaimer": rules.get("disclaimer") or DISCLAIMER,
    }


def advise_with_enrichment(
    product: dict,
    held_days: int,
    peers: pd.DataFrame,
    rules: dict | None = None,
    *,
    enrich_fn: Callable[[list[str]], dict[str, dict]] | None = None,
    shortlist_size: int | None = None,
) -> dict:
    """Select a same-group shortlist, optionally fetch 1/3/6/12m returns, then advise."""
    rules = rules or default_rules()
    df = peers.copy()
    code = str(product.get("product_code") or "")
    risk = str(product.get("risk_level") or "").upper()
    group = tenor_group(parse_term_days(product), rules)
    shortlist_size = shortlist_size or int(rules.get("shortlist_size", 12))

    need: list[str] = []
    if len(df):
        if "term_days" not in df.columns:
            df["term_days"] = None
        same = df[(df["risk_level"].astype(str).str.upper() == risk)]
        if "currency" in same.columns:
            cur_ccy = str(product.get("currency") or "CNY")
            same = same[same["currency"].fillna("CNY").astype(str) == cur_ccy]
        if group != "未知":
            g = same.apply(lambda r: tenor_group(parse_term_days(r.to_dict()), rules), axis=1)
            same = same[g == group]
        same = same[same["product_code"].astype(str) != code].copy()
        same["_r12"] = pd.to_numeric(same["ret_12m"], errors="coerce")
        same = same.sort_values("_r12", ascending=False).head(shortlist_size)
        need = [str(c) for c in same["product_code"].tolist()]
    if enrich_fn is not None:
        fetch_codes = list(dict.fromkeys(([code] if code else []) + need))
        fetched = enrich_fn(fetch_codes)
        # update current product
        if code in fetched and "error" not in fetched[code]:
            product = dict(product)
            for k in ("ret_1m", "ret_3m", "ret_6m", "ret_12m"):
                if fetched[code].get(k) is not None:
                    product[k] = fetched[code][k]
        # update peers
        if len(df) and fetched:
            for idx, r in df.iterrows():
                c = str(r.get("product_code"))
                f = fetched.get(c)
                if f and "error" not in f:
                    for k in ("ret_1m", "ret_3m", "ret_6m", "ret_12m"):
                        if f.get(k) is not None:
                            df.at[idx, k] = f[k]
    return advise(product, held_days, df, rules)
