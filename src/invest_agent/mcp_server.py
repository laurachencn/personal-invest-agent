from __future__ import annotations

import json
from typing import Any

from mcp.server.mcpserver import MCPServer

from . import DISCLAIMER
from .config import data_home, repo_root
from .core.advisor import advise_with_enrichment, default_rules
from .core.resolver import is_confident, resolve_from_text, resolve_product
from .data import xingyin
from .data.shelf_match import match_xingyin_row
from .data.spdb import load_spdb_shelf
from .data.wealth import load_wealth
from .snapshot import load_snapshot

server = MCPServer("personal-invest-agent")
SPDB_FILE = "wealth_spdb.csv"


def _snap() -> dict:
    return load_snapshot(data_home() / "snapshot.json")


def _dumps(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)


def _live_mode() -> bool:
    try:
        return str((_snap().get("meta") or {}).get("mode") or "") == "live"
    except Exception:  # noqa: BLE001
        return False


def _load_wealth_pool(home):
    """兴银理财产品池：数据目录 → 仓库 local/（live）→ fixtures。"""
    src = home / "wealth_xingyin.csv"
    if not src.exists() and _live_mode():
        src = repo_root() / "local" / "wealth_xingyin.csv"
    if not src.exists():
        src = repo_root() / "fixtures" / "wealth_products.sample.csv"
    return load_wealth(src), src


def _load_spdb_pool(home):
    """浦发代销货架（可为 None）。"""
    candidates = [home / SPDB_FILE]
    if _live_mode():
        candidates.append(repo_root() / "local" / SPDB_FILE)
    for p in candidates:
        if p.exists():
            try:
                df = load_spdb_shelf(p)
            except Exception:  # noqa: BLE001
                continue
            if "short_name" not in df.columns:
                df["short_name"] = ""
            return df, p
    return None, None


def _xingyin_codes(products) -> set[str]:
    if "source_url" not in products.columns:
        return set()
    return set(products.loc[products["source_url"].astype(str).str.startswith(xingyin.BASE), "product_code"].astype(str))


def _advise_row(row: dict, products, days: int, home, cache: dict, xy_codes: set[str]) -> dict:
    def enrich_fn(codes):
        codes = [c for c in codes if str(c) in xy_codes]
        if not codes:
            return {}
        out = xingyin.enrich_codes(codes, cache)
        xingyin.save_price_cache(cache, home)
        return out

    return advise_with_enrichment(row, days, products, default_rules(), enrich_fn=enrich_fn, shortlist_size=8)


def _resolve_with_pools(query: str, products, spdb):
    """Resolve a code/name across 兴银 pool (primary) and 浦发 shelf (fallback).

    Returns one of:
      {"kind": "xingyin", "row": dict, "score": float, "match": str}
      {"kind": "spdb", "row": dict(spdb), "xingyin_row": dict | None, "link": dict | None}
      {"kind": "need_confirm", "candidates": [...]}
      {"kind": "none"}
    """
    hits = resolve_product(query, products, top_k=5) or resolve_from_text(query, products, top_k=5)
    if hits:
        if not is_confident(hits):
            return {
                "kind": "need_confirm",
                "candidates": [{k: h[k] for k in ("product_code", "product_name", "risk_level", "score")} for h in hits],
            }
        return {"kind": "xingyin", "row": dict(hits[0]["row"]), "score": hits[0]["score"], "match": hits[0]["match"]}
    if spdb is not None and len(spdb):
        s_hits = resolve_product(query, spdb, top_k=5) or resolve_from_text(query, spdb, top_k=5)
        if s_hits:
            if not is_confident(s_hits):
                return {
                    "kind": "need_confirm",
                    "candidates": [{k: h[k] for k in ("product_code", "product_name", "risk_level", "score")} for h in s_hits],
                }
            srow = dict(s_hits[0]["row"])
            link = match_xingyin_row(srow, products)
            xy_row = None
            if link:
                m = products[products["product_code"].astype(str) == str(link["xingyin_code"])]
                if len(m):
                    xy_row = dict(m.iloc[0])
            return {"kind": "spdb", "row": srow, "xingyin_row": xy_row, "link": link, "score": s_hits[0]["score"]}
    return {"kind": "none"}


@server.tool()
def get_portfolio_overview() -> str:
    """Return the portfolio x-ray: total, allocation by channel/category/risk bucket, target gaps, data notes and disclaimer."""
    try:
        s = _snap()
    except Exception as e:
        return _dumps({"error": str(e), "hint": "run `invest-agent build ...` or `invest-agent demo` first"})
    p = s["portfolio"]
    return _dumps(
        {
            "as_of": s["meta"]["as_of"],
            "mode": s["meta"]["mode"],
            "total_cny": p["total_cny"],
            "holding_count": p["holding_count"],
            "by_channel": p["by_channel"],
            "by_product_type": p["by_product_type"],
            "by_risk_bucket": p["by_risk_bucket"],
            "weighted_returns": p["weighted_returns"],
            "targets": p["targets"],
            "notes": p["notes"],
            "disclaimer": s["meta"]["disclaimer"],
        }
    )


@server.tool()
def list_holdings() -> str:
    """List holdings with channel, category, risk bucket, amount, weight, 1/3/6/12-month returns, purchase status and data status."""
    try:
        s = _snap()
    except Exception as e:
        return _dumps({"error": str(e)})
    rows = [
        {
            "channel": h["channel"],
            "product_code": h["product_code"],
            "product_name": h["product_name"],
            "product_type": h["product_type"],
            "risk_bucket": h["risk_bucket"],
            "amount_cny": h["amount_cny"],
            "weight": h["weight"],
            "ret_1m": h["ret_1m"],
            "ret_3m": h["ret_3m"],
            "ret_6m": h["ret_6m"],
            "ret_12m": h["ret_12m"],
            "purchase_status": h["purchase_status"],
            "data_status": h["data_status"],
        }
        for h in s["portfolio"]["holdings"]
    ]
    return _dumps({"as_of": s["meta"]["as_of"], "holdings": rows})


@server.tool()
def get_gaps() -> str:
    """Return target-vs-current gaps by risk bucket plus rule-based gap candidates. Candidates are NOT investment advice."""
    try:
        s = _snap()
    except Exception as e:
        return _dumps({"error": str(e)})
    targets = s["portfolio"]["targets"]
    under = [t for t in targets if t.get("status") == "低配"]
    main_gap = max(under, key=lambda t: t["gap"]) if under else None
    return _dumps(
        {
            "as_of": s["meta"]["as_of"],
            "mode": s["meta"]["mode"],
            "main_gap": main_gap,
            "targets": targets,
            "gap_candidates": s.get("gap_candidates", []),
            "disclaimer": s["meta"]["disclaimer"],
        }
    )


@server.tool()
def screen_products(bucket: str = "R3", limit: int = 5) -> str:
    """Return rule-screened candidate products (funds and bank wealth) for a risk bucket (R2 or R3) with category and 1/3/6/12-month returns. Not investment advice."""
    try:
        s = _snap()
    except Exception as e:
        return _dumps({"error": str(e)})
    bucket = str(bucket).upper()
    b = s.get("candidates", {}).get("by_bucket", {}).get(bucket)
    if not b:
        return _dumps({"error": f"no candidates for bucket {bucket}", "available": list(s.get("candidates", {}).get("by_bucket", {}).keys())})
    return _dumps(
        {
            "risk_bucket": bucket,
            "eligible_count": b["eligible_count"],
            "rank_by": b["rank_by"],
            "rules": s["candidates"].get("rules", {}),
            "items": b["items"][: max(1, min(int(limit), 10))],
            "disclaimer": s["candidates"].get("disclaimer"),
            "note": s["candidates"].get("note"),
        }
    )


def _match_text(value, needle) -> bool:
    """Lenient filter: empty -> True; exact / substring either direction."""
    v = str(value or "").strip()
    n = str(needle or "").strip()
    if not n:
        return True
    return n == v or n in v or v in n


KNOWN_CHANNELS = ("兴银理财官网", "浦发银行代销", "兴业银行代销", "中银理财官网")
_CHANNEL_ALIASES = (
    ("兴银", "兴银理财官网"),
    ("兴业", "兴业银行代销"),
    ("浦发", "浦发银行代销"),
    ("中银", "中银理财官网"),
    ("中国银行", "中银理财官网"),
)
KNOWN_RISKS = ("R1", "R2", "R3", "R4", "R5")
KNOWN_TENORS = ("每日开放", "7天内", "8-30天", "31-90天", "91-180天", "181-365天", "1年以上", "未知")


def _norm_risk(raw) -> str:
    """Only accept a real risk level; anything else means 'no filter'."""
    v = str(raw or "").strip().upper()
    return v if v in KNOWN_RISKS else ""


def _norm_channel(raw) -> str:
    """Map aliases (浦发/浦发代销...) to canonical channel; unknown tokens are ignored."""
    v = str(raw or "").strip()
    if not v or v.upper() in KNOWN_RISKS:
        return ""
    for alias, canon in _CHANNEL_ALIASES:
        if alias in v or v in alias:
            return canon
    return ""


def _norm_tenor(raw) -> str:
    """Map tenor-ish text to one of the known tenor buckets; unknown tokens are ignored."""
    v = str(raw or "").strip()
    if not v:
        return ""
    for canon in KNOWN_TENORS:
        if v == canon:
            return canon
    for canon in KNOWN_TENORS:
        if v in canon or canon in v:
            return canon
    return ""


_RANK_ITEM_FIELDS = (
    "product_code", "product_name", "manager", "tier_key", "channel", "risk_level",
    "tenor", "product_type", "safety", "ret_12m", "perf_pct", "rate_value",
    "rate_basis", "purchase_status",
)


def _rank_item(it: dict) -> dict:
    """Compact item; drop None/empty fields so small models do not echo ``null``."""
    out = {}
    for k in _RANK_ITEM_FIELDS:
        v = it.get(k)
        if v is None or v == "" or v == []:
            continue
        out[k] = v
    return out


def _num_or_none(v) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


@server.tool()
def get_holding_advice(product: str = "") -> str:
    """Return the rule-based holding advice already computed in the snapshot for bank-wealth holdings (action, reasons, peer stats, alternatives). Optional ``product`` filters by code or name."""
    try:
        s = _snap()
    except Exception as e:
        return _dumps({"error": str(e), "hint": "run `invest-agent build ...` or `invest-agent demo` first"})
    adv = s.get("advice") or {}
    items = adv.get("items") or []
    q = str(product or "").strip().lower()
    if q:
        items = [
            it for it in items
            if q in str((it.get("product") or {}).get("product_code", "")).lower()
            or q in str((it.get("product") or {}).get("product_name", "")).lower()
        ]
    rows = []
    for it in items[:5]:
        pr = it.get("product") or {}
        alts = []
        for a in (it.get("alternatives") or [])[:3]:
            alts.append({k: a.get(k) for k in (
                "product_code", "product_name", "short_name", "risk_level", "tenor_group",
                "purchase_status", "ret_1m", "ret_3m", "ret_6m", "ret_12m",
                "management_fee", "sales_fee", "redemption_fee",
            )})
        rows.append({
            "product_code": pr.get("product_code"),
            "product_name": pr.get("product_name"),
            "channel": pr.get("channel"),
            "held_days": it.get("held_days"),
            "action": it.get("action"),
            "action_label": it.get("action_label"),
            "reasons": it.get("reasons") or [],
            "notes": it.get("notes") or [],
            "peer_stats": it.get("peer_stats") or {},
            "alternatives": alts,
            "disclaimer": it.get("disclaimer"),
        })
    out = {
        "as_of": s.get("meta", {}).get("as_of"),
        "mode": s.get("meta", {}).get("mode"),
        "match_count": len(rows),
        "items": rows,
        "skipped": adv.get("skipped") or [],
        "note": adv.get("note") or "",
        "disclaimer": s.get("meta", {}).get("disclaimer"),
    }
    if not rows:
        out["hint"] = "快照里没有匹配的换仓建议（可能未录入 held_days，或持仓里没有银行理财）；单品问题可改用 advise_holding(product, held_days)"
    return _dumps(out)


@server.tool()
def get_wealth_ranking(risk_level: str = "", tenor: str = "", channel: str = "", limit: int = 3) -> str:
    """Four-channel bank wealth safety-score ranking from the local snapshot.

    Returns ``top``: the highest-safety products for the filter (safety desc, then 1y return desc) — use it to answer
    "highest / top N" questions. Pass ``tenor`` when the user asks for a specific tenor (e.g. 每日开放 / 8-30天):
    ``sections`` then lists cross-channel recommendations for that risk x tenor. Pass ``channel`` only when the user
    names a channel (兴银理财官网 / 浦发银行代销 / 兴业银行代销 / 中银理财官网): ``boards`` then lists that channel's top
    lists. Optional risk_level (R2/R3...), limit 1..5. Only pass filters the user explicitly mentioned; unknown
    tokens are ignored. The safety score is a personal rule-based score, NOT an official rating; not investment advice.
    """
    try:
        s = _snap()
    except Exception as e:
        return _dumps({"error": str(e), "hint": "run `invest-agent build ...` or `invest-agent demo` first"})
    rk = s.get("ranking")
    if not rk:
        return _dumps({"error": "snapshot has no ranking", "hint": "run refresh-wealth and build --mode live to compute the four-channel ranking"})
    try:
        lim = 3 if limit is None or limit == "" else int(limit)
        lim = max(1, min(lim, 5))
    except Exception:  # noqa: BLE001
        lim = 3

    risk_raw = str(risk_level or "").strip()
    ten_raw = str(tenor or "").strip()
    ch_raw = str(channel or "").strip()
    risk = _norm_risk(risk_raw)
    ten = _norm_tenor(ten_raw)
    ch = _norm_channel(ch_raw)
    ignored = []
    if risk_raw and not risk:
        ignored.append(f"risk_level={risk_raw}")
    if ten_raw and not ten:
        ignored.append(f"tenor={ten_raw}")
    if ch_raw and not ch:
        ignored.append(f"channel={ch_raw}")

    sec_full = []
    for sec in (rk.get("sections") or []):
        if risk and str(sec.get("risk_level", "")).upper() != risk:
            continue
        if ten and _norm_tenor(sec.get("tenor")) != ten:
            continue
        its = [_rank_item(x) for x in (sec.get("items") or [])]
        if its:
            sec_full.append((sec, its))

    board_full = []
    if ch:
        for b in (rk.get("boards") or []):
            if _norm_channel(b.get("channel")) != ch:
                continue
            if risk and str(b.get("risk_level", "")).upper() != risk:
                continue
            if ten and _norm_tenor(b.get("tenor")) != ten:
                continue
            its = [_rank_item(x) for x in (b.get("items") or [])]
            if its:
                board_full.append((b, its))

    pool = []
    if ch:
        for _b, its in board_full:
            pool.extend(its)
    else:
        for _sec, its in sec_full:
            pool.extend(its)

    def _top_key(x):
        r = _num_or_none(x.get("ret_12m"))
        return (-(_num_or_none(x.get("safety")) or 0.0), -(r if r is not None else -1e9))

    seen = set()
    top = []
    for it in sorted(pool, key=_top_key):
        k = (it.get("product_code"), it.get("channel"))
        if k in seen:
            continue
        seen.add(k)
        top.append(it)

    out = {
        "as_of": rk.get("as_of") or s.get("meta", {}).get("as_of"),
        "mode": s.get("meta", {}).get("mode"),
        "filters": {"risk_level": risk or None, "tenor": ten or None, "channel": ch or None, "limit": lim},
        "available": {
            "risk_levels": sorted({str(sec.get("risk_level")) for sec in (rk.get("sections") or [])}),
            "tenors": list(KNOWN_TENORS),
            "channels": list((rk.get("channels") or {}).keys()),
        },
        "top": top[: max(3, lim)],
        "ranking_rule": (rk.get("method") or {}).get("ranking_rule") or "",
        "disclaimer": rk.get("disclaimer") or s.get("meta", {}).get("disclaimer"),
    }

    if ch:
        # one compact board list for the named channel (tenors are the main dimension)
        out["boards"] = [
            {
                "tenor": b.get("tenor"), "risk_level": b.get("risk_level"), "total": b.get("total"),
                "items": its[:lim],
            }
            for b, its in board_full
        ][:12]
    elif ten:
        # cross-channel recommendation for this risk x tenor
        out["sections"] = [
            {"risk_level": sec.get("risk_level"), "tenor": sec.get("tenor"), "items": its[:lim]}
            for sec, its in sec_full
        ][:4]
    elif not risk:
        # "which tenor buckets exist / best per tenor" without a risk filter
        best_by_tenor = {}
        for sec, its in sec_full:
            cand = sorted(its, key=_top_key)[0]
            best_by_tenor.setdefault(str(sec.get("tenor")), []).append(cand)
        out["by_tenor"] = {k: v[:2] for k, v in best_by_tenor.items()}

    if ignored:
        out["ignored_filters"] = ignored
    if not out["top"]:
        out["note"] = "没有匹配的排名条目；请放宽 risk_level / tenor / channel 过滤条件后再试。"
    return _dumps(out)


@server.tool()
def lookup_product(query: str) -> str:
    """Search a product by code or name across holdings, candidates and look-through companies; returns matching returns and sources."""
    try:
        s = _snap()
    except Exception as e:
        return _dumps({"error": str(e)})
    q = str(query).strip()
    if not q:
        return _dumps({"error": "empty query"})
    matches = []
    for h in s["portfolio"]["holdings"]:
        if q in h["product_code"] or q in h["product_name"] or q in h.get("matched_name", ""):
            matches.append({"where": "holding", "kind": h["product_type"], "code": h["product_code"], "name": h["product_name"], "risk_bucket": h["risk_bucket"], "ret_1m": h["ret_1m"], "ret_3m": h["ret_3m"], "ret_6m": h["ret_6m"], "ret_12m": h["ret_12m"], "purchase_status": h["purchase_status"], "data_source": h.get("data_source", "")})
    for bucket, b in s.get("candidates", {}).get("by_bucket", {}).items():
        for it in b["items"]:
            if q in it["product_code"] or q in it["product_name"]:
                matches.append({"where": f"candidate {bucket}", "kind": it["kind"], "code": it["product_code"], "name": it["product_name"], "category": it.get("category"), "risk_bucket": bucket, "ret_1m": it["ret_1m"], "ret_3m": it["ret_3m"], "ret_6m": it["ret_6m"], "ret_12m": it["ret_12m"], "purchase_status": it.get("purchase_status"), "source": it.get("source")})
    for c in s.get("lookthrough", {}).get("top_companies", []):
        if q in c.get("stock_name", "") or q in c.get("stock_code", ""):
            matches.append({"where": "look-through", "kind": "全球公司敞口（穿透估算）", **c})
    return _dumps({"query": q, "match_count": len(matches), "matches": matches[:10], "disclaimer": s["meta"]["disclaimer"]})


@server.tool()
def get_lookthrough() -> str:
    """Return the look-through top companies of fund holdings, report periods, skipped funds and methodology note."""
    try:
        s = _snap()
    except Exception as e:
        return _dumps({"error": str(e)})
    return _dumps(s.get("lookthrough", {}))


@server.tool()
def advise_holding(product: str, held_days: int, amount_cny: float | None = None, refresh: bool = False) -> str:
    """Rule-based hold/watch/switch-candidate advice for ONE bank wealth product the user holds OR is considering.

    product: product code or product name (e.g. 9S65024A, 2301222149 or 稳利恒盈6号X款 9个月A).
      Codes from 浦发银行代销 shelf are mapped to the same 兴银理财 share when possible
      (exact short-name match) so 1/3/6/12m returns and same-group peers are available.
    held_days: how many days the user has held it (0 when unknown / not yet held)
    Returns action (hold/watch/switch_candidate/locked/maturity_plan/insufficient_data), reasons,
    peer percentiles and up to 3 same-risk/same-tenor alternatives with 1/3/6/12m returns and fees.
    This is a rule-based research record, NOT investment advice or a trade instruction.
    """
    try:
        days = int(held_days)
        if days < 0:
            raise ValueError("held_days must be >= 0")
    except Exception:
        return _dumps({"error": "held_days must be a non-negative integer"})
    home = data_home()
    try:
        products, src = _load_wealth_pool(home)
    except Exception as e:  # noqa: BLE001
        return _dumps({"error": f"cannot load wealth products: {e}"})
    q = str(product or "").strip()
    if not q:
        return _dumps({"error": "empty product"})
    spdb, spdb_src = _load_spdb_pool(home)
    resolved = _resolve_with_pools(q, products, spdb)
    kind = resolved["kind"]
    if kind == "none":
        return _dumps({"error": "product not found", "hint": "run invest-agent refresh-wealth first, or pass the exact product code"})
    if kind == "need_confirm":
        return _dumps({"need_confirm": True, "candidates": resolved["candidates"]})

    cache = xingyin.load_price_cache(home)
    xy_codes = _xingyin_codes(products)
    if kind == "xingyin":
        row = resolved["row"]
        res = _advise_row(row, products, days, home, cache, xy_codes)
        res["matched"] = {"product_code": row["product_code"], "score": resolved["score"], "match": resolved["match"]}
        res["data_source"] = str(src.name)
    else:  # spdb shelf
        srow = resolved["row"]
        xy_row = resolved["xingyin_row"]
        if xy_row is None:
            return _dumps(
                {
                    "error": "该产品来自浦发银行代销货架，但未匹配到兴银理财官网同款份额，缺 1/3/6/12 月阶段收益，无法做同类比较",
                    "product": {k: srow.get(k) for k in ("product_code", "product_name", "risk_level", "term_desc", "purchase_status", "rate_value", "rate_basis", "channel")},
                    "hint": "可以只说明产品信息与披露的单一收益口径（注意口径不同），不要编造阶段收益",
                }
            )
        res = _advise_row(xy_row, products, days, home, cache, xy_codes)
        link = resolved["link"] or {}
        notes = list(res.get("notes") or [])
        notes.append(
            f"该产品来自浦发银行代销货架，阶段收益与同类比较按兴银理财官网同款份额 {link.get('xingyin_code')}"
            f"（{link.get('short_name') or link.get('xingyin_name')}）计算；浦发页面披露 {srow.get('rate_basis')} {srow.get('rate_value')}%（口径不同，未混用）"
        )
        res["notes"] = notes
        p = dict(res.get("product") or {})
        p.update(
            {
                "product_code": srow.get("product_code"),
                "product_name": srow.get("product_name"),
                "risk_level": srow.get("risk_level") or p.get("risk_level"),
                "product_type": srow.get("product_type") or p.get("product_type"),
                "term": srow.get("term_desc") or p.get("term"),
                "term_days": srow.get("term_days") if srow.get("term_days") is not None else p.get("term_days"),
                "purchase_status": srow.get("purchase_status") or p.get("purchase_status"),
                "channel": srow.get("channel") or p.get("channel"),
                "issuer": srow.get("manager") or p.get("issuer"),
                "source": srow.get("source") or p.get("source"),
                "source_url": srow.get("source_url") or p.get("source_url"),
                "as_of": srow.get("as_of") or p.get("as_of"),
                "matched_xingyin_code": link.get("xingyin_code"),
                "match_note": f"对应兴银理财官网 {link.get('xingyin_code')}（{link.get('short_name') or ''}，{link.get('match')}）",
                "rate_value": srow.get("rate_value"),
                "rate_basis": srow.get("rate_basis"),
            }
        )
        res["product"] = p
        res["matched"] = {"product_code": srow.get("product_code"), "score": resolved.get("score"), "match": link.get("match")}
        res["data_source"] = str(spdb_src.name) if spdb_src else SPDB_FILE
    if amount_cny is not None:
        res["amount_cny"] = amount_cny
    return _dumps(res)


_TOKEN_STRIP_CHARS = " \t\r\n[](){}<>\"'“”‘’「」【】,，;；、"


def _clean_product_token(value) -> str:
    """Trim whitespace/quotes/brackets small models wrap around list items."""
    s = str(value or "").strip()
    changed = True
    while changed and s:
        changed = False
        ns = s.strip(_TOKEN_STRIP_CHARS)
        if ns != s:
            s, changed = ns, True
    return s


def _coerce_product_list(products) -> list[str]:
    """Accept list / JSON-array string / comma-separated string / list of dicts."""
    if isinstance(products, str):
        raw = products.strip()
        if raw.startswith("[") and raw.endswith("]"):
            try:
                parsed = json.loads(raw)
            except Exception:  # noqa: BLE001 - e.g. [2301, 2302] is not valid JSON
                parsed = None
            if isinstance(parsed, list):
                products = parsed
        if isinstance(products, str):
            raw = (
                products.replace("\n", ",")
                .replace("，", ",")
                .replace("；", ",")
                .replace(";", ",")
                .replace("、", ",")
            )
            products = raw.split(",")
    if isinstance(products, (list, tuple)):
        items = []
        for x in products:
            if isinstance(x, dict):
                x = x.get("code") or x.get("product_code") or x.get("name") or x.get("product_name") or ""
            tok = _clean_product_token(x)
            if tok:
                items.append(tok)
        return items
    tok = _clean_product_token(products)
    return [tok] if tok else []


@server.tool()
def compare_holdings(products: Any, held_days: int | None = None, amount_cny: float | None = None, limit: int = 3) -> str:
    """Compare 1/3/6/12-month returns of 1..8 products the user sent (screenshots / codes / names) against rule-based alternatives.

    Use this instead of calling advise_holding repeatedly when the user gives several products (e.g. multiple screenshots).
    products: list of product codes or names (strings); a comma/newline separated string is also accepted.
      Small local models sometimes send bare numbers like [2301222149, 2301252832] — those are accepted and coerced to strings.
    held_days: optional, only pass when the user or screenshot gives it; DO NOT guess the user's real holding period.
    Returns JSON groups; the chat server renders the comparison table natively — do NOT write a markdown/pipe table yourself.
    Products are only what the user provided in this turn; the tool never reads the user's portfolio.
    """
    items = _coerce_product_list(products)
    # de-dup while keeping order
    items = list(dict.fromkeys(items))[:8]
    if not items:
        return _dumps({"error": "products 不能为空，请传入截图识别到的产品代码或名称"})
    try:
        days = 0 if held_days is None else int(held_days)
        if days < 0:
            raise ValueError
    except Exception:
        return _dumps({"error": "held_days must be a non-negative integer or omitted"})
    try:
        limit = max(1, min(int(limit), 5))
    except Exception:
        limit = 3
    rules = default_rules()
    disclaimer = rules.get("disclaimer") or DISCLAIMER
    home = data_home()
    try:
        products, src = _load_wealth_pool(home)
    except Exception as e:  # noqa: BLE001
        return _dumps({"error": f"cannot load wealth products: {e}"})
    spdb, spdb_src = _load_spdb_pool(home)
    cache = xingyin.load_price_cache(home)
    xy_codes = _xingyin_codes(products)

    groups: list[dict] = []
    seen_keys: set[str] = set()
    as_of_candidates: list[str] = []
    for q in items:
        resolved = _resolve_with_pools(q, products, spdb)
        kind = resolved["kind"]
        if kind == "none":
            groups.append(
                {
                    "query": q,
                    "matched": False,
                    "product": None,
                    "alternatives": [],
                    "missing": f"未收录：本地银行理财货架（兴银理财官网 / 浦发银行代销）没有找到「{q}」",
                }
            )
            continue
        if kind == "need_confirm":
            groups.append({"query": q, "matched": False, "product": None, "alternatives": [], "need_confirm": resolved["candidates"], "missing": "匹配到多个相近产品，请提供准确代码"})
            continue

        listing = None
        if kind == "xingyin":
            row = resolved["row"]
            res = _advise_row(row, products, days, home, cache, xy_codes)
            product_view = dict(res.get("product") or {})
            product_view["channel"] = row.get("channel") or product_view.get("channel") or ""
            product_view["issuer"] = row.get("issuer") or ""
            product_view["match_note"] = ""
            dedupe = f"xy:{product_view.get('product_code') or q}"
        else:
            srow = resolved["row"]
            listing = dict(srow)
            xy_row = resolved["xingyin_row"]
            link = resolved.get("link") or {}
            if xy_row is None:
                product_view = {
                    "product_code": srow.get("product_code"),
                    "product_name": srow.get("product_name"),
                    "risk_level": srow.get("risk_level"),
                    "product_type": srow.get("product_type"),
                    "term": srow.get("term_desc"),
                    "term_days": srow.get("term_days"),
                    "purchase_status": srow.get("purchase_status"),
                    "channel": srow.get("channel"),
                    "issuer": srow.get("manager"),
                    "as_of": srow.get("as_of"),
                    "ret_1m": None,
                    "ret_3m": None,
                    "ret_6m": None,
                    "ret_12m": None,
                    "rate_value": srow.get("rate_value"),
                    "rate_basis": srow.get("rate_basis"),
                    "matched_xingyin_code": "",
                    "match_note": "浦发代销货架未匹配到兴银理财官网同款份额，缺 1/3/6/12 月阶段收益",
                }
                res = None
                dedupe = f"spdb:{srow.get('product_code') or q}"
            else:
                res = _advise_row(xy_row, products, days, home, cache, xy_codes)
                product_view = dict(res.get("product") or {})
                product_view.update(
                    {
                        "product_code": srow.get("product_code"),
                        "product_name": srow.get("product_name"),
                        "risk_level": srow.get("risk_level") or product_view.get("risk_level"),
                        "product_type": srow.get("product_type") or product_view.get("product_type"),
                        "term": srow.get("term_desc") or product_view.get("term"),
                        "term_days": srow.get("term_days") if srow.get("term_days") is not None else product_view.get("term_days"),
                        "purchase_status": srow.get("purchase_status") or product_view.get("purchase_status"),
                        "channel": srow.get("channel") or product_view.get("channel"),
                        "issuer": srow.get("manager") or "",
                        "as_of": srow.get("as_of") or product_view.get("as_of"),
                        "matched_xingyin_code": link.get("xingyin_code"),
                        "match_note": f"对应兴银理财官网 {link.get('xingyin_code')}（{link.get('short_name') or ''}，{link.get('match')}）",
                        "rate_value": srow.get("rate_value"),
                        "rate_basis": srow.get("rate_basis"),
                    }
                )
                dedupe = f"xy:{link.get('xingyin_code') or srow.get('product_code') or q}"
        if dedupe in seen_keys:
            continue
        seen_keys.add(dedupe)
        if product_view.get("as_of"):
            as_of_candidates.append(str(product_view["as_of"])[:10])

        alts = []
        missing_note = ""
        if res is not None:
            alts = list(res.get("alternatives") or [])[:limit]
            if not alts:
                missing_note = "没有找到满足阈值（同风险同期限、收益更高且开放申购）的替代候选"
        else:
            missing_note = "浦发代销货架未匹配到兴银理财官网同款份额，缺阶段收益、未做同类比较"
        if not product_view.get("ret_1m") and not product_view.get("ret_3m"):
            missing_note = (missing_note + "；" if missing_note else "") + "该产品的 1/3/6/12 月阶段收益暂缺，表中显示 —"

        group = {
            "query": q,
            "matched": True,
            "held_days_known": held_days is not None,
            "held_days": days,
            "product": product_view,
            "alternatives": [
                {
                    k: a.get(k)
                    for k in (
                        "product_code",
                        "product_name",
                        "short_name",
                        "risk_level",
                        "tenor_group",
                        "term",
                        "purchase_status",
                        "ret_1m",
                        "ret_3m",
                        "ret_6m",
                        "ret_12m",
                        "management_fee",
                        "sales_fee",
                        "redemption_fee",
                        "channel",
                    )
                }
                for a in alts
            ],
            "peer_stats": (res or {}).get("peer_stats"),
            "action": (res or {}).get("action"),
            "action_label": (res or {}).get("action_label"),
            "notes": list((res or {}).get("notes") or []),
            "missing": missing_note,
        }
        groups.append(group)

    if not groups:
        return _dumps({"error": "没有可比较的产品"})
    as_of = max(as_of_candidates) if as_of_candidates else ""
    return _dumps(
        {
            "as_of": as_of,
            "held_days_known": held_days is not None,
            "groups": groups,
            "disclaimer": disclaimer,
            "scope_note": "对比对象仅来自本次用户提供的产品；工具不读取、也不假设用户的实际持仓。",
        }
    )


def main(argv=None):
    # The chat server passes --data-dir explicitly (ms-agent gives MCP children a
    # curated env, so INVEST_AGENT_HOME cannot be relied on to cross the boundary).
    import argparse
    import os
    from pathlib import Path

    ap = argparse.ArgumentParser(prog="invest-agent-mcp", add_help=True)
    ap.add_argument("--data-dir", default=None, help="data home containing snapshot.json / wealth CSVs")
    args, _unknown = ap.parse_known_args(argv)
    if args.data_dir:
        os.environ["INVEST_AGENT_HOME"] = str(Path(args.data_dir).expanduser().resolve())
    server.run()


if __name__ == "__main__":
    main()
