"""Mini-program chat tab: JS helper tests (via node) + static wiring checks."""
from __future__ import annotations

import json
import re
import shutil
import subprocess

import pytest

from invest_agent.config import repo_root

ROOT = repo_root()
MP = ROOT / "apps" / "miniprogram"


def test_miniprogram_chat_utils_node():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    r = subprocess.run(
        [node, "--test", str(ROOT / "tests" / "js" / "chat_utils.test.mjs")],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert r.returncode == 0, r.stdout + "\n" + r.stderr


def test_miniprogram_chat_tab_wiring():
    wxml = (MP / "pages" / "index" / "index.wxml").read_text(encoding="utf-8")
    js = (MP / "pages" / "index" / "index.js").read_text(encoding="utf-8")
    wxss = (MP / "pages" / "index" / "index.wxss").read_text(encoding="utf-8")

    # chat panel + standalone floating entry (not buried in the tab list)
    assert "问一问" in wxml and "chat-fab" in wxml
    assert 'data-tab="chat"' not in wxml
    assert "openChat" in wxml and re.search(r"^\s+openChat\(", js, re.M)
    assert "tab == 'chat'" in wxml
    assert "chatMessages" in wxml and "chatInput" in wxml

    # every handler bound in the chat markup exists on the Page
    handlers = ["onChatInput", "onSuggestionTap", "sendChat", "clearChat", "chooseScreenshot", "removeChatAttach", "retryLastChat"]
    for h in handlers:
        assert re.search(rf'(?:bind|catch)(?:tap|input|confirm)="{h}"', wxml), f"wxml missing handler {h}"
        assert re.search(rf"^\s+{h}\(", js, re.M), f"index.js missing method {h}"

    # streaming + non-streaming fallbacks are wired
    assert "enableChunked" in js and "onChunkReceived" in js
    assert "/api/chat" in js and "/api/suggestions" in js and "/api/screenshot" in js
    utils_js = (MP / "utils" / "chat.js").read_text(encoding="utf-8")
    assert "wx.chooseMedia" in js and "buildChatPayload" in js and "attachments" in utils_js
    assert "chatAttachments" in wxml and "chatAttachments" in js
    assert "ocrOneFile" in js and "appendAttachments" in utils_js
    assert "normalizeTableEvent" in utils_js and "cmp-table" in wxml
    assert "chatUtil.parseSseBuffer" in js
    # resumable turns + retry wiring
    assert "startChatStream" in js and "retryLastChat" in js
    assert "turn_id" in js and "since" in js and "自动重连" in js
    assert "newTurnId" in utils_js and "isRetryText" in utils_js
    assert "msg-retry" in wxml

    # voice input wiring: hold-to-talk / slide-up cancel / local ASR endpoint
    assert 'bindtouchstart="startVoice"' in wxml and 'bindtouchmove="moveVoice"' in wxml
    assert 'bindtouchend="endVoice"' in wxml and 'bindtouchcancel="cancelVoice"' in wxml
    assert 'catchtap="finishVoiceTap"' in wxml
    for h in ("startVoice", "moveVoice", "endVoice", "cancelVoice", "finishVoiceTap", "uploadVoice", "checkChatFeatures", "initVoiceRecorder"):
        assert re.search(rf"^\s+{h}\(", js, re.M), f"index.js missing method {h}"
    assert "getRecorderManager" in js and "/api/asr" in js and "audio_base64" in js
    assert "appendVoiceText" in js and "appendVoiceText" in utils_js
    assert "chatRecording" in wxml and "chatAsrBusy" in wxml and "chatVoiceReady" in wxml
    assert "voiceHandsfree" in wxml and "voiceCancelArmed" in wxml and "voice-bar" in wxml

    # CSS for the new elements exists
    for cls in (".chat-panel", ".chat-list", ".msg-bubble", ".chat-input-row", ".tool-chip", ".chat-attach-btn", ".msg-attach", ".chat-fab", ".cmp-card", ".attach-strip", ".msg-retry", ".chat-mic-btn", ".voice-bar", ".voice-dot", ".voice-hint"):
        assert cls in wxss

    # repo copy keeps the local default URL only (no real device IP / no secrets)
    cfg = (MP / "config.js").read_text(encoding="utf-8")
    assert "http://127.0.0.1:8787" in cfg
    assert "\n  appid" not in cfg and not re.search(r"wx[0-9a-f]{16}", cfg)
    # project.config.json ships only the tourist placeholder; real AppIDs stay in local/
    project_cfg = json.loads((MP / "project.config.json").read_text(encoding="utf-8"))
    assert project_cfg["appid"] == "touristappid"


def test_miniprogram_js_syntax():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    for rel in ("pages/index/index.js", "utils/chat.js", "config.js", "data/snapshot.js"):
        r = subprocess.run([node, "--check", str(MP / rel)], capture_output=True, text=True, timeout=30)
        assert r.returncode == 0, f"{rel}: {r.stderr}"
