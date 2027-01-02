"""Cross-shelf product matching: 浦发代销货架 → 兴银理财官网产品（补阶段收益）。

浦发银行官网货架只披露单一收益口径（如「近半年年化」），没有 1/3/6/12 月区间涨幅；
而同一只兴银理财产品在兴银理财官网同时以「份额简称 + 阶段收益接口」披露。
实测（2027-01-02）浦发 `product_name` 与兴银 `short_name` 完全一致，例如：

    2301222149 稳利恒盈6号X款 9个月A  ==  9K20928A short_name
    2301222309 稳利恒盈6号H款 9个月A  ==  9K20912A short_name
    2301252832 稳添利周盈74号G        ==  9K41074G short_name

匹配只做「规范化后精确相等」或「去前缀/后缀后基础名 + 份额字母相等」，不做模糊猜测：
无法确定时返回 ``None``，由上层显示「—」而不是编造数字。
"""
from __future__ import annotations

import re
import unicodedata

import pandas as pd

_ISSUER_PREFIXES = (
    "兴银理财",
    "兴业银行天天万利宝",
    "兴业银行",
    "浦银理财",
    "浦发银行",
    "中银理财",
    "中国银行",
    "招银理财",
    "招商银行",
    "交银理财",
    "交通银行",
    "信银理财",
    "中信银行",
    "平安理财",
    "平安银行",
    "华夏理财",
    "华夏银行",
    "光大理财",
    "光大银行",
    "民生理财",
    "民生银行",
    "工银理财",
    "建设银行",
    "建信理财",
    "农业银行",
    "农银理财",
    "邮储银行",
    "中邮理财",
    "广发银行",
    "广银理财",
    "恒丰银行",
)
_TAIL_WORDS = (
    "日开固收类理财产品",
    "日开固收类",
    "固收类理财产品",
    "固定收益类理财产品",
    "混合类理财产品",
    "权益类理财产品",
    "净值型理财产品",
    "净值型",
    "开放式理财产品",
    "封闭式理财产品",
    "理财产品",
    "理财计划",
)
_SHARE_RE = re.compile(r"(?:(\d+)\s*个月)?([A-Za-z])$")
_PAREN_RE = re.compile(r"[（(][^（()）]*[）)]")
_PUNCT_RE = re.compile(r"[\s\u3000·•\-—_/\\|,，.。:：;；\"'“”‘’]+")


def norm_name(value) -> str:
    """Lower-case, NFKC, drop spaces/punctuation (keeps Chinese chars and letters)."""
    s = unicodedata.normalize("NFKC", str(value or "")).strip().lower()
    return _PUNCT_RE.sub("", s)


def strip_parens(value) -> str:
    s = unicodedata.normalize("NFKC", str(value or ""))
    prev = None
    while prev != s:
        prev = s
        s = _PAREN_RE.sub("", s)
    return s


def share_class(name_or_code) -> str:
    """Trailing share letter (A/B/G...) of a product name or code, else ''."""
    s = unicodedata.normalize("NFKC", str(name_or_code or "")).strip()
    if not s:
        return ""
    m = _SHARE_RE.search(s)
    return m.group(2).upper() if m else ""


def base_name(value) -> str:
    """Issuer-free, share-free, parenthetical-free base product name."""
    s = norm_name(strip_parens(value))
    for p in _ISSUER_PREFIXES:
        pn = norm_name(p)
        if s.startswith(pn):
            s = s[len(pn):]
            break
    changed = True
    while changed:
        changed = False
        for t in _TAIL_WORDS:
            tn = norm_name(t)
            if s.endswith(tn) and len(s) > len(tn):
                s = s[: -len(tn)]
                changed = True
    # trailing "9个月a" / "a" share token
    s = re.sub(r"\d+个月[a-z]$", "", s)
    s = re.sub(r"[a-z]$", "", s)
    return s


def _row_share(row: dict) -> str:
    for field in ("short_name", "product_name", "product_code"):
        s = share_class(row.get(field))
        if s:
            return s
    return ""


def _short_name(row: dict) -> str:
    sn = row.get("short_name")
    if sn is None:
        return ""
    s = str(sn).strip()
    return "" if s.lower() in ("", "nan", "none") else s


def match_xingyin_row(spdb_row: dict, xingyin_df: pd.DataFrame) -> dict | None:
    """Find the 兴银官网 row for a 浦发代销 row. Exact-ish only; ``None`` if unsure."""
    if xingyin_df is None or len(xingyin_df) == 0:
        return None
    q_full = norm_name(spdb_row.get("product_name"))
    q_plain = norm_name(strip_parens(spdb_row.get("product_name")))
    if not q_full:
        return None
    q_share = share_class(spdb_row.get("product_name"))

    # pass 1: short_name exact (with/without parenthetical suffix)
    for _, r in xingyin_df.iterrows():
        d = r.to_dict()
        sn = _short_name(d)
        if not sn:
            continue
        sn_plain = norm_name(strip_parens(sn))
        if q_full == norm_name(sn) or q_plain == sn_plain:
            s_share = share_class(sn) or share_class(d.get("product_code"))
            if q_share and s_share and q_share != s_share:
                continue
            return {
                "xingyin_code": str(d.get("product_code") or ""),
                "xingyin_name": str(d.get("product_name") or ""),
                "short_name": sn,
                "match": "short_name 精确匹配",
                "score": 1.0,
            }

    # pass 2: base name + share letter
    q_base = base_name(spdb_row.get("product_name"))
    if not q_base:
        return None
    candidates: list[tuple[int, dict]] = []
    for _, r in xingyin_df.iterrows():
        d = r.to_dict()
        bases = {base_name(d.get("product_name"))}
        if _short_name(d):
            bases.add(base_name(_short_name(d)))
        bases.discard("")
        if q_base not in bases:
            continue
        s_share = share_class(_short_name(d)) or share_class(d.get("product_code"))
        if q_share and s_share != q_share:
            continue
        rank = 2 if (q_share and s_share == q_share) else (1 if not q_share else 0)
        candidates.append(
            (
                rank,
                {
                    "xingyin_code": str(d.get("product_code") or ""),
                    "xingyin_name": str(d.get("product_name") or ""),
                    "short_name": _short_name(d),
                    "match": "基础名称+份额匹配",
                    "score": 0.9,
                },
            )
        )
    if not candidates:
        return None
    candidates.sort(key=lambda x: (-x[0], x[1]["xingyin_code"]))
    return candidates[0][1]
