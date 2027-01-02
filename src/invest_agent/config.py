from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml


def repo_root() -> Path:
    """Project root (source layout: <repo>/src/invest_agent/config.py)."""
    return Path(__file__).resolve().parents[2]


def data_home(data_dir: str | os.PathLike | None = None) -> Path:
    if data_dir:
        return Path(data_dir).expanduser().resolve()
    env = os.environ.get("INVEST_AGENT_HOME") or "local"
    p = Path(env)
    if not p.is_absolute():
        p = repo_root() / p
    return p


def load_yaml(path: str | os.PathLike) -> dict[str, Any]:
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}
