"""Repository hygiene: keep real account identifiers out of the tracked tree.

A WeChat mini-program AppID looks like ``wx`` + 16 hex chars. The repo only
ships the ``touristappid`` placeholder; the real AppID lives in git-ignored
``local/`` projects (e.g. ``local/mp_live``). WeChat devtools may write the
real AppID back into ``apps/miniprogram/project.config.json`` when that folder
is opened directly, so CI guards against committing it again.
"""
from __future__ import annotations

import json
import re

from invest_agent.config import repo_root

ROOT = repo_root()
APPID_RE = re.compile(r"wx[0-9a-f]{16}")
SKIP_DIRS = {
    ".git",
    ".venv",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".ms_agent",
    ".tmp",
    "local",
}
TEXT_SUFFIXES = {
    ".md",
    ".py",
    ".js",
    ".mjs",
    ".json",
    ".yaml",
    ".yml",
    ".html",
    ".htm",
    ".wxml",
    ".wxss",
    ".txt",
    ".csv",
    ".toml",
}


def _iter_text_files():
    for path in ROOT.rglob("*"):
        if not path.is_file():
            continue
        rel = path.relative_to(ROOT)
        if any(part in SKIP_DIRS for part in rel.parts):
            continue
        if path.suffix.lower() in TEXT_SUFFIXES:
            yield path


def test_template_project_uses_tourist_appid():
    cfg = json.loads(
        (ROOT / "apps" / "miniprogram" / "project.config.json").read_text(encoding="utf-8")
    )
    assert cfg["appid"] == "touristappid"


def test_no_real_wechat_appid_in_repo_text():
    hits = []
    for path in _iter_text_files():
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        if APPID_RE.search(text):
            hits.append(str(path.relative_to(ROOT)))
    assert not hits, (
        "real WeChat AppID literal found in committed text: "
        f"{hits}; keep real AppIDs in local/ and use touristappid / placeholders"
    )
