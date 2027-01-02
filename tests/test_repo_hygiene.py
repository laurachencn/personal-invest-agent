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


def test_docs_and_design_sync_with_current_version():
    """A feature PR must bump the version and update CHANGELOG + chat docs + design diagrams."""
    from invest_agent import __version__

    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert f'version = "{__version__}"' in pyproject, "pyproject version != __version__"
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert f"## [{__version__}]" in changelog, "CHANGELOG.md is missing the current version entry"
    chat_doc = (ROOT / "docs" / "03-CHAT-AGENT.md").read_text(encoding="utf-8")
    assert f"v{__version__}" in chat_doc, "docs/03-CHAT-AGENT.md header/checklist is not updated to the current version"
    # design assets must exist (arch diagram, user flow, UX mock and its exports)
    for rel in (
        "docs/design/chat-architecture.svg",
        "docs/design/chat-architecture.png",
        "docs/design/chat-user-flow.svg",
        "docs/design/chat-user-flow.png",
        "docs/design/chat-ux-mock.html",
        "docs/design/chat-ux-mock.png",
        "docs/design/chat-ux-web.png",
        "docs/design/chat-ux-mp.png",
    ):
        assert (ROOT / rel).is_file(), f"missing design asset {rel}"
    # every /api/... endpoint and /api/health feature flag must be documented AND drawn
    server_py = (ROOT / "src" / "invest_agent" / "chat" / "server.py").read_text(encoding="utf-8")
    endpoints = sorted(set(re.findall(r'Route\(\s*"(/api/[A-Za-z0-9_/{}]+)"', server_py)))
    assert endpoints, "no /api endpoints found in server.py"
    arch_svg = (ROOT / "docs" / "design" / "chat-architecture.svg").read_text(encoding="utf-8")
    for ep in endpoints:
        base = re.sub(r"/\{[^}]+\}", "", ep)
        assert base in chat_doc, f"{ep} is missing from docs/03-CHAT-AGENT.md"
        assert base in arch_svg, f"{ep} is missing from docs/design/chat-architecture.svg"
    features_block = re.search(r'"features":\s*\{(.*?)\n\s*\},', server_py, re.S)
    assert features_block, "features block not found in server.py"
    flags = re.findall(r'^\s*"([a-z_]+)":', features_block.group(1), re.M)
    assert "voice_input" in flags and "resumable_turns" in flags
    for flag in flags:
        assert flag in chat_doc, f"feature flag {flag} is missing from docs/03-CHAT-AGENT.md"
    pr_tpl = (ROOT / ".github" / "PULL_REQUEST_TEMPLATE.md").read_text(encoding="utf-8")
    assert "chat-architecture.svg" in pr_tpl and "chat-user-flow.svg" in pr_tpl and "chat-ux-mock.html" in pr_tpl
