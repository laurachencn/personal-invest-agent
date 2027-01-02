"""产品名称 / 代码解析：把截图 OCR 文本或用户输入的产品名匹配到本地产品表。"""
from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher

import pandas as pd


def normalize_name(value) -> str:
    s = unicodedata.normalize("NFKC", str(value or ""))
    s = s.lower()
    s = re.sub(r"\s+", "", s)
    s = re.sub(r"[（）()【】\[\]{}·•\-—_/\\|,，、:：;；\"'“”‘’]", "", s)
    return s


def _strip_tail(s: str) -> str:
    for tail in ("理财产品", "理财计划", "净值型", "人民币", "公募", "开放式", "封闭式"):
        if s.endswith(tail) and len(s) > len(tail) + 4:
            s = s[: -len(tail)]
    return s


def _code_tokens(text: str) -> set[str]:
    s = unicodedata.normalize("NFKC", str(text or ""))
    return {t.upper() for t in re.findall(r"[A-Za-z0-9][A-Za-z0-9_-]{3,23}", s)}


def _score_one(query: str, row: dict) -> tuple[float, str]:
    q = normalize_name(query)
    if not q:
        return 0.0, ""
    codes = _code_tokens(query)
    for field in ("product_code", "register_code", "short_name"):
        val = str(row.get(field) or "")
        if val and val.upper() in codes:
            return 1.0, f"代码匹配 {field}"
    name = normalize_name(row.get("product_name"))
    short = normalize_name(row.get("short_name"))
    if not name and not short:
        return 0.0, ""
    if q == name or (short and q == short):
        return 0.99, "名称完全匹配"
    targets = [t for t in (name, short, _strip_tail(name)) if t]
    best = 0.0
    for t in targets:
        if q in t or t in q:
            ratio = min(len(q), len(t)) / max(len(q), len(t))
            best = max(best, 0.82 + 0.14 * ratio)
        best = max(best, SequenceMatcher(None, q, t).ratio())
    return min(best, 0.98), "名称相似" if best >= 0.62 else ""


def resolve_product(query: str, products: pd.DataFrame, *, top_k: int = 5) -> list[dict]:
    """Return ranked candidates for a code/name query."""
    if products is None or len(products) == 0 or not str(query or "").strip():
        return []
    hits = []
    for _, row in products.iterrows():
        r = row.to_dict()
        score, how = _score_one(query, r)
        if score >= 0.62:
            hits.append((score, how, r))
    hits.sort(key=lambda x: x[0], reverse=True)
    seen: set[str] = set()
    out: list[dict] = []
    for score, how, r in hits:
        key = str(r.get("product_code") or r.get("product_name"))
        if key in seen:
            continue
        seen.add(key)
        out.append(
            {
                "product_code": r.get("product_code"),
                "product_name": r.get("product_name"),
                "short_name": r.get("short_name", ""),
                "risk_level": r.get("risk_level"),
                "score": round(float(score), 3),
                "match": how,
                "row": r,
            }
        )
        if len(out) >= top_k:
            break
    return out


def segment_text(text: str) -> list[str]:
    """Split OCR output into candidate product-name segments (also keeps the full text)."""
    lines = [ln.strip() for ln in str(text or "").splitlines() if ln.strip()]
    segs: list[str] = []
    for i, ln in enumerate(lines):
        segs.append(ln)
        # 截图里长产品名常被折成两行：拼相邻行一起匹配
        if i + 1 < len(lines):
            nxt = lines[i + 1]
            if len(ln) >= 6 and len(nxt) >= 2 and not re.match(r"^[\d,]+(?:\.\d+)?\s*(元|天|%|万元)$", nxt):
                segs.append(ln + nxt)
        # drop common labels in screenshots: 产品名称：xxx
        cleaned = re.sub(r"^(产品名称|产品名|产品|名称|理财产品)[:：]\s*", "", ln)
        if cleaned != ln and cleaned:
            segs.append(cleaned)
        # also split on separators
        for part in re.split(r"[|｜/]", cleaned):
            part = part.strip()
            if part and part != ln:
                segs.append(part)
    # dedupe, keep longer segments first
    segs = sorted(set(segs), key=len, reverse=True)
    return segs[:80]


def resolve_from_text(text: str, products: pd.DataFrame, *, top_k: int = 5) -> list[dict]:
    """Match free text (OCR / pasted screenshot text) to best product candidates."""
    best: dict[str, dict] = {}
    for seg in segment_text(text):
        if len(normalize_name(seg)) < 4:
            continue
        for hit in resolve_product(seg, products, top_k=3):
            key = str(hit["product_code"])
            prev = best.get(key)
            if prev is None or hit["score"] > prev["score"]:
                hit = dict(hit)
                hit["matched_segment"] = seg
                best[key] = hit
    out = sorted(best.values(), key=lambda x: x["score"], reverse=True)
    return out[:top_k]


def is_confident(hits: list[dict], *, min_score: float = 0.72, margin: float = 0.06) -> bool:
    if not hits or hits[0]["score"] < min_score:
        return False
    if len(hits) == 1:
        return True
    return (hits[0]["score"] - hits[1]["score"]) >= margin or hits[0]["score"] >= 0.96


def parse_intake(text: str) -> dict:
    """从截图 OCR 文本里抽取持有天数、金额等可选用信息。"""
    s = str(text or "")
    held = re.search(r"(?:已?持有(?:天数|时间)?|持有期)[^\d]{0,8}(\d+)\s*天", s)
    amount = re.search(r"持有金额[^\d]{0,8}([\d,]+(?:\.\d+)?)\s*(万元|元)", s)
    code = re.search(r"(?:产品代码|份额代码|登记编码)[^A-Za-z0-9]{0,6}([A-Za-z0-9]{4,20})", s)
    amt = None
    if amount:
        try:
            amt = float(amount.group(1).replace(",", ""))
            if amount.group(2) == "万元":
                amt *= 10000.0
        except ValueError:
            amt = None
    return {
        "held_days": int(held.group(1)) if held else None,
        "amount_cny": amt,
        "code_hint": code.group(1) if code else None,
    }


_CODE_LABEL_RE = re.compile(r"(?:产品代码|份额代码|产品编码|理财代码|登记编码|代码)\s*[:：]?\s*([A-Za-z0-9][A-Za-z0-9-]{3,19})")
_CODE_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9])(9[A-Z][0-9A-Z]{4,8}|[0-9]{10})(?![A-Za-z0-9])")
_NAME_LABEL_RE = re.compile(r"(?:产品名称|产品名|理财产品名称|名称)\s*[:：]?\s*([^\n]{4,60})")
_NAME_HINT_RE = re.compile(r"(理财|稳利|稳添利|日开|定开|封闭式|持有期).{1,40}")


def extract_products(text_or_texts, *, limit: int = 8) -> list[dict]:
    """Pull product code/name references out of one or more OCR texts (dedup, ordered).

    Returns ``[{"code": "...", "name": "..."}]``; either field may be empty.
    Conservative on purpose: only labeled codes, 兴银-style codes (``9K90055W``),
    10-digit numeric codes and labeled / 理财-like product name lines.
    """
    if isinstance(text_or_texts, str):
        texts = [text_or_texts]
    else:
        texts = [str(t or "") for t in (text_or_texts or [])]
    out: list[dict] = []
    seen: set[str] = set()

    def _add(code: str = "", name: str = "") -> None:
        code = str(code or "").strip().strip("：:，,。;；")
        name = re.sub(r"\s+", " ", str(name or "")).strip("：:，,。;；|｜ ")
        if len(name) > 48:
            name = name[:48]
        # drop obvious non-product labels
        if name and (name.endswith("收益") or name in ("产品", "理财产品", "持仓")):
            name = ""
        if not code and not name:
            return
        key = code.upper() if code else normalize_name(name)
        if not key or key in seen:
            return
        seen.add(key)
        out.append({"code": code, "name": name})

    for t in texts:
        if not t.strip():
            continue
        codes: list[str] = []
        names: list[str] = []

        def _push(lst: list[str], val: str) -> None:
            if val and val not in lst:
                lst.append(val)

        # codes: labeled first, then standalone tokens
        for m in _CODE_LABEL_RE.finditer(t):
            _push(codes, m.group(1).strip("：:，,。;；"))
        for m in _CODE_TOKEN_RE.finditer(t):
            _push(codes, m.group(1))
        # labeled names
        for m in _NAME_LABEL_RE.finditer(t):
            cand = re.split(r"(?:产品代码|份额代码|代码|持有|金额|收益|净值)[:：]", m.group(1))[0]
            cand = re.sub(r"\s+", " ", cand).strip("：:，,。;；|｜ ")
            if len(normalize_name(cand)) >= 4:
                _push(names, cand[:48])
        # unlabeled lines that look like a product name
        for ln in t.splitlines():
            ln = re.sub(r"\s+", " ", ln).strip()
            if not (4 <= len(ln) <= 60) or not _NAME_HINT_RE.search(ln):
                continue
            if re.search(r"(%|年化|金额|收益|净值|风险|买入|赎回|确认|持有天数|^[\d,.\s]+$)", ln):
                continue
            _push(names, ln[:48])
        if codes:
            for idx, code in enumerate(codes):
                _add(code=code, name=names[idx] if idx < len(names) else "")
        else:
            for name in names:
                _add(name=name)
        if len(out) >= limit:
            break
    return out[:limit]
