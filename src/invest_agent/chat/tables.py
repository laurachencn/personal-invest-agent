"""Deterministic chat tables: tool JSON -> native render payload (no LLM formatting).

The 7B local model is good at wording, bad at column alignment and will emit
Markdown/pipe tables that mini-program ``<text>`` shows as raw ``|``. So the
table part is built here from tool results and streamed as a ``table`` SSE event;
clients render it natively and text pipe tables are stripped from the reply.
"""
from __future__ import annotations

import re
from typing import Any

_PIPE_ROW_RE = re.compile(r"^\s*\|.*\|\s*$")
_SEP_RE = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|?\s*$")
_LIST_LINE_RE = re.compile(r"^\s*(?:[-*•·]|\d{1,2}[.、)）])\s+")
_SENT_END_RE = re.compile(r"[。！？!?；;]")
TABLE_REPLY_MAX_CHARS = 320


def fmt_pct(value: Any) -> str:
    """Format a return (%) as ``+1.23%`` / ``-0.45%``; missing -> ``—``."""
    if value is None or isinstance(value, bool):
        return "—"
    try:
        f = float(value)
    except (TypeError, ValueError):
        return "—"
    if f != f:  # NaN
        return "—"
    return f"{f:+.2f}%"


def _product_label(p: dict[str, Any], fallback: str = "") -> str:
    name = str(p.get("product_name") or fallback or "").strip()
    code = str(p.get("product_code") or "").strip()
    if name and code and code not in name:
        return f"{name}（{code}）"
    return name or code or fallback


def build_compare_table(
    payload: Any,
    *,
    table_id: str = "t1",
    held_days_by_code: dict[str, int] | None = None,
) -> dict[str, Any] | None:
    """Build a ``return_compare`` table event from ``compare_holdings`` tool JSON.

    ``held_days_by_code`` (from the screenshots' own OCR, keyed by product code)
    overrides the model-supplied global ``held_days``: when it is a dict, a
    group only shows "图中持有 N 天" if its product code is in the dict.
    """
    if not isinstance(payload, dict) or payload.get("error"):
        return None
    groups_in = payload.get("groups") or []
    if not isinstance(groups_in, list) or not groups_in:
        return None
    groups: list[dict[str, Any]] = []
    for g in groups_in:
        if not isinstance(g, dict):
            continue
        query = str(g.get("query") or "")
        p = g.get("product") if isinstance(g.get("product"), dict) else {}
        if not g.get("matched") or not p:
            note = str(g.get("missing") or "未收录")
            if g.get("need_confirm"):
                cands = "、".join(str(c.get("product_code") or c.get("product_name") or "") for c in (g.get("need_confirm") or [])[:3])
                note = f"{note}（候选：{cands}）"
            groups.append({"title": query or "未识别", "subtitle": "", "rows": [], "note": note, "footnote": ""})
            continue

        title = _product_label(p, query)
        sub_parts: list[str] = []
        if p.get("risk_level"):
            sub_parts.append(str(p["risk_level"]))
        if p.get("term"):
            sub_parts.append(str(p["term"]))
        if p.get("channel"):
            sub_parts.append(str(p["channel"]))
        held_days: int | None = None
        if held_days_by_code is None:
            if g.get("held_days_known") and g.get("held_days") is not None:
                held_days = int(g["held_days"])
        else:
            for key in (p.get("product_code"), p.get("matched_xingyin_code"), query):
                k = str(key or "").strip()
                if k and k in held_days_by_code:
                    held_days = int(held_days_by_code[k])
                    break
        if held_days is not None:
            sub_parts.append(f"图中持有 {held_days} 天")
        if p.get("match_note"):
            sub_parts.append(str(p["match_note"]))

        rows: list[dict[str, Any]] = [
            {
                "role": "图中产品",
                "name": str(p.get("product_name") or title).strip(),
                "code": str(p.get("product_code") or "").strip(),
                "m1": fmt_pct(p.get("ret_1m")),
                "m3": fmt_pct(p.get("ret_3m")),
                "m6": fmt_pct(p.get("ret_6m")),
                "m12": fmt_pct(p.get("ret_12m")),
                "highlight": True,
                "note": str(p.get("purchase_status") or ""),
            }
        ]
        for alt in (g.get("alternatives") or [])[:3]:
            if not isinstance(alt, dict):
                continue
            name = str(alt.get("short_name") or alt.get("product_name") or "").strip()
            rows.append(
                {
                    "role": "推荐候选",
                    "name": name or str(alt.get("product_code") or ""),
                    "code": str(alt.get("product_code") or "").strip(),
                    "m1": fmt_pct(alt.get("ret_1m")),
                    "m3": fmt_pct(alt.get("ret_3m")),
                    "m6": fmt_pct(alt.get("ret_6m")),
                    "m12": fmt_pct(alt.get("ret_12m")),
                    "highlight": False,
                    "note": str(alt.get("purchase_status") or ""),
                }
            )
        foot = ""
        if p.get("rate_value") is not None:
            foot = f"浦发页面披露：{p.get('rate_basis') or '参考收益'} {p.get('rate_value')}%（口径不同，未并入对比）"
        groups.append(
            {
                "title": title,
                "subtitle": " · ".join(sub_parts),
                "rows": rows,
                "note": str(g.get("missing") or ""),
                "footnote": foot,
            }
        )
    if not groups:
        return None
    disclaimer = str(payload.get("disclaimer") or "仅供个人研究记录，不构成投资建议").strip()
    marker = "仅供个人研究记录"
    if marker in disclaimer:
        disclaimer = disclaimer[disclaimer.index(marker):]
    return {
        "type": "table",
        "id": table_id,
        "kind": "return_compare",
        "as_of": str(payload.get("as_of") or ""),
        "title": "阶段收益对比（1个月 / 3个月 / 6个月 / 12个月）",
        "columns": [
            {"key": "name", "label": "产品"},
            {"key": "m1", "label": "1个月"},
            {"key": "m3", "label": "3个月"},
            {"key": "m6", "label": "6个月"},
            {"key": "m12", "label": "12个月"},
        ],
        "groups": groups,
        "footnote": f"单位：区间涨跌幅 %（非年化）· 缺失「—」· {disclaimer} · 对比仅基于你本次提供的产品，不代表你的实际持仓",
    }


def annualized_pct(product: dict[str, Any]) -> float | None:
    """Annualized return (%) for a wealth product, from stage returns only.

    Prefer the near-1-year window (``ret_12m``, already a 1-year figure); when
    it is missing, compound the longest available window (6 / 3 / 1 month) to
    a 1-year equivalent. Never uses ``latest_nav`` (unit NAV is not a yield).
    """
    if not isinstance(product, dict):
        return None

    def _num(key: str) -> float | None:
        value = product.get(key)
        if value is None or isinstance(value, bool):
            return None
        try:
            f = float(value)
        except (TypeError, ValueError):
            return None
        return None if f != f else f

    year = _num("ret_12m")
    if year is not None:
        return year
    for key, months in (("ret_6m", 6), ("ret_3m", 3), ("ret_1m", 1)):
        r = _num(key)
        if r is None:
            continue
        base = 1.0 + r / 100.0
        if base <= 0:
            return None
        return (base ** (12.0 / months) - 1.0) * 100.0
    return None


ADVICE_COLUMNS: list[dict[str, str]] = [
    {"key": "annual", "label": "年化收益率"},
    {"key": "tenor", "label": "期限"},
    {"key": "status", "label": "申购状态"},
]


def _advice_entries(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Normalize both ``advise_holding`` (single product) and ``get_holding_advice``
    (``items[]``) payloads into a list of entries with a ``product`` dict."""
    items = payload.get("items")
    if isinstance(items, list) and items:
        return [it for it in items if isinstance(it, dict)]
    if isinstance(payload.get("product"), dict):
        return [payload]
    return []


def build_advice_table(
    payload: Any,
    *,
    table_id: str = "t1",
    held_days_by_code: dict[str, int] | None = None,
) -> dict[str, Any] | None:
    """Build a native ``advice`` table: one row per alternative product.

    The 7B model used to echo the ``alternatives`` arrays as a wall of raw
    pipe-separated numbers (unit NAV / stage returns mixed together). Here the
    list is rendered deterministically from the tool JSON: each product on its
    own row, one 年化收益率 column, no NAV / fee columns.
    """
    if not isinstance(payload, dict) or payload.get("error"):
        return None
    groups: list[dict[str, Any]] = []
    for it in _advice_entries(payload):
        p = it.get("product") if isinstance(it.get("product"), dict) else it
        p = p if isinstance(p, dict) else {}
        alts = [a for a in (it.get("alternatives") or []) if isinstance(a, dict)]
        if not alts:
            continue
        rows: list[dict[str, Any]] = []
        for alt in alts[:5]:
            name = str(alt.get("short_name") or alt.get("product_name") or "").strip()
            code = str(alt.get("product_code") or "").strip()
            rows.append(
                {
                    "role": "替代候选",
                    "name": name or code,
                    "code": code,
                    "annual": fmt_pct(annualized_pct(alt)),
                    "tenor": str(alt.get("tenor_group") or alt.get("term") or "").strip() or "—",
                    "status": str(alt.get("purchase_status") or "").strip() or "—",
                    "highlight": False,
                }
            )
        sub_parts: list[str] = []
        if it.get("action_label"):
            sub_parts.append(str(it["action_label"]))
        held_days: int | None = None
        if held_days_by_code is not None:
            for key in (p.get("product_code"), p.get("matched_xingyin_code"), it.get("product_code")):
                k = str(key or "").strip()
                if k and k in held_days_by_code:
                    held_days = int(held_days_by_code[k])
                    break
        elif it.get("held_days") is not None:
            try:
                held_days = int(it["held_days"])
            except (TypeError, ValueError):
                held_days = None
        if held_days is not None:
            sub_parts.append(f"持有 {held_days} 天")
        groups.append(
            {
                "title": _product_label(p, str(it.get("query") or "")),
                "subtitle": " · ".join(sub_parts),
                "rows": rows,
                "note": str(it.get("missing") or ""),
                "footnote": "",
            }
        )
    if not groups:
        return None
    disclaimer = str(payload.get("disclaimer") or "仅供个人研究记录，不构成投资建议").strip()
    marker = "仅供个人研究记录"
    if marker in disclaimer:
        disclaimer = disclaimer[disclaimer.index(marker):]
    return {
        "type": "table",
        "id": table_id,
        "kind": "advice",
        "as_of": str(payload.get("as_of") or ""),
        "title": "替代候选（同风险同期限 · 按年化收益率）",
        "columns": [{"key": "name", "label": "产品"}] + ADVICE_COLUMNS,
        "groups": groups,
        "footnote": (
            "年化收益率：优先取近1年区间涨跌幅，缺失时按近6/3/1月区间涨跌幅折算；"
            f"历史业绩不代表未来，不含净值 · {disclaimer}"
        ),
    }


def trim_reply_for_table(text: str, *, max_chars: int = TABLE_REPLY_MAX_CHARS) -> str:
    """Keep only a short prose conclusion when a native table is shown.

    Small models ignore "2-4 sentences" and dump every tool field as bullets;
    the native table already carries the numbers, so drop bullet/numbered rows
    and bound the remaining prose to a few sentences.
    """
    s = str(text or "").strip()
    if not s:
        return ""
    if len(s) <= max_chars and not any(_LIST_LINE_RE.match(ln) for ln in s.splitlines()):
        return s
    prose = [ln.strip() for ln in s.splitlines() if ln.strip() and not _LIST_LINE_RE.match(ln)]
    body = " ".join(prose).strip()
    if not body:
        return ""
    if len(body) <= max_chars:
        return body
    cut = body[: max(1, max_chars - 1)]
    ends = [m.end() for m in _SENT_END_RE.finditer(cut)]
    if ends and ends[-1] >= 40:
        return body[: ends[-1]].strip()
    return cut.rstrip() + "…"


def _split_pipe_row(line: str) -> list[str]:
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    return [c.strip() for c in s.split("|")]


def extract_markdown_tables(
    text: str, *, start_id: int = 1
) -> tuple[str, list[dict[str, Any]]]:
    """Pull markdown pipe tables out of a reply and turn them into native ``table`` events.

    Small models still fall back to pipe tables for non-comparison answers
    (e.g. the gap / candidate tables from ``get_gaps``); a mini-program
    ``<text>`` would show them as raw ``| --- |``. Each table becomes a generic
    table event (``kind: "markdown"``) using the same columns/rows shape as
    ``return_compare``; returns the remaining prose with those lines removed.
    """
    lines = str(text or "").splitlines()
    keep: list[str] = []
    tables: list[dict[str, Any]] = []
    i = 0
    while i < len(lines):
        ln = lines[i]
        nxt = lines[i + 1] if i + 1 < len(lines) else ""
        if ln.count("|") >= 1 and _SEP_RE.match(nxt):
            header = _split_pipe_row(ln)
            ncol = len(header)
            rows: list[list[str]] = []
            j = i + 2
            last_blank = -1
            while j < len(lines):
                row_ln = lines[j]
                if not row_ln.strip():
                    if rows:  # a blank line ends the table body
                        break
                    j += 1
                    continue
                if _SEP_RE.match(row_ln):
                    j += 1
                    continue
                if row_ln.count("|") < 1:
                    break
                rows.append(_split_pipe_row(row_ln))
                j += 1
            if header and rows:
                title = "数据表"
                for idx in range(len(keep) - 1, -1, -1):
                    prev = keep[idx].strip()
                    if not prev:
                        continue
                    if len(prev) <= 24 and prev[-1] in "：:":
                        title = prev.rstrip("：:").strip() or title
                        keep.pop(idx)
                    break
                keys = [f"c{k}" for k in range(1, ncol)]
                columns = [{"key": "name", "label": header[0]}]
                for k, label in enumerate(header[1:], 1):
                    columns.append({"key": f"c{k}", "label": label or f"列{k + 1}"})
                out_rows: list[dict[str, Any]] = []
                for cells in rows:
                    norm = (cells + [""] * ncol)[:ncol]
                    r: dict[str, Any] = {
                        "role": "",
                        "name": norm[0],
                        "code": "",
                        "highlight": False,
                    }
                    for k in range(1, ncol):
                        r[f"c{k}"] = norm[k] or "—"
                    out_rows.append(r)
                tables.append(
                    {
                        "type": "table",
                        "id": f"m{start_id + len(tables)}",
                        "kind": "markdown",
                        "as_of": "",
                        "title": title,
                        "columns": columns,
                        "groups": [
                            {
                                "title": "",
                                "subtitle": "",
                                "rows": out_rows,
                                "note": "",
                                "footnote": "",
                            }
                        ],
                        "footnote": "",
                    }
                )
                i = j
                continue
        keep.append(ln)
        i += 1
    out = "\n".join(keep)
    out = re.sub(r"\n{3,}", "\n\n", out).strip()
    return out, tables


def strip_pipe_tables(text: str, *, strip_rows: bool = False) -> str:
    """Remove markdown / pipe table lines from a reply.

    ``strip_rows=True`` is used when a native table was already emitted: any
    line with 2+ ``|`` is considered duplicate tabular text and dropped.
    """
    s = str(text or "")
    if not s.strip():
        return ""
    lines = s.splitlines()
    keep: list[str] = []
    i = 0
    while i < len(lines):
        ln = lines[i]
        if _SEP_RE.match(ln):
            i += 1
            continue
        if strip_rows:
            if ln.count("|") >= 2 or _PIPE_ROW_RE.match(ln):
                i += 1
                continue
        keep.append(ln)
        i += 1
    out = "\n".join(keep)
    out = re.sub(r"\n{3,}", "\n\n", out).strip()
    return out
