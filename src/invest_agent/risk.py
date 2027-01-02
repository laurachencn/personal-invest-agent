from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from .config import load_yaml, repo_root

DEFAULT_RISK_CONFIG = repo_root() / "config" / "risk_buckets.yaml"


def load_risk_rules(path: str | Path | None = None) -> tuple[list[tuple[str, str]], str]:
    cfg = load_yaml(path or DEFAULT_RISK_CONFIG)
    rules = [(str(r["prefix"]), str(r["bucket"])) for r in cfg.get("rules", [])]
    default = str(cfg.get("default_bucket", "未映射"))
    return rules, default


def classify_fund_bucket(
    fund_type: str, rules: list[tuple[str, str]], default: str = "未映射"
) -> str:
    """Heuristic category -> risk bucket. Not an official channel rating."""
    t = str(fund_type or "")
    # 最长前缀优先，避免规则顺序影响（如「债券型」与「债券型-混合二级」并存）
    matches = [(p, b) for p, b in rules if p and t.startswith(p)]
    if not matches:
        return default
    return max(matches, key=lambda x: len(x[0]))[1]


def category_of(fund_type: str) -> str:
    t = str(fund_type or "").strip()
    if not t:
        return "未分类"
    return t.split("-")[0]
