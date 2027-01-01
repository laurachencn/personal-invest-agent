from __future__ import annotations

import json

from mcp.server.mcpserver import MCPServer

from .config import data_home
from .snapshot import load_snapshot

server = MCPServer("personal-invest-agent")


def _snap() -> dict:
    return load_snapshot(data_home() / "snapshot.json")


def _dumps(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)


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


def main():
    server.run()


if __name__ == "__main__":
    main()
