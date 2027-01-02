from __future__ import annotations

import json
from pathlib import Path

import pytest

from invest_agent.config import repo_root
from invest_agent.snapshot import build_snapshot, write_snapshot

ROOT = repo_root()
FIX = ROOT / "fixtures"


@pytest.fixture(scope="session")
def fixtures_dir() -> Path:
    return FIX


@pytest.fixture(scope="session")
def sample_snapshot(tmp_path_factory) -> dict:
    look = json.loads((FIX / "lookthrough.sample.json").read_text(encoding="utf-8"))
    snap = build_snapshot(
        holdings_path=FIX / "holdings.sample.csv",
        wealth_path=FIX / "wealth_products.sample.csv",
        rules_path=FIX / "rules.sample.yaml",
        funds_path=FIX / "funds.sample.csv",
        lookthrough=look,
        mode="fixture",
    )
    d = tmp_path_factory.mktemp("snap")
    p = write_snapshot(snap, d / "snapshot.json")
    return {"snap": snap, "path": p, "dir": d}
