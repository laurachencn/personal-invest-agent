"""Screenshot intake for the chat tab: local OCR + field hints.

Privacy: the image is written to a private temp file only while the local
macOS Vision helper reads it, then deleted; nothing is uploaded or kept.
Non-macOS hosts degrade with ``ocr_unavailable`` (the UI can still type text).
"""
from __future__ import annotations

import base64
import binascii
import os
import shutil
import sys
import tempfile
from pathlib import Path

from ..config import repo_root
from ..core.resolver import parse_intake
from ..ocr import OCRUnavailable, ocr_image
from .engine import MAX_ATTACHMENT_CHARS

MAX_IMAGE_BYTES = 4 * 1024 * 1024
MAX_BASE64_CHARS = (MAX_IMAGE_BYTES * 4) // 3 + 16
ALLOWED_SUFFIXES = (".png", ".jpg", ".jpeg", ".bmp", ".heic", ".tif", ".tiff")


class ScreenshotError(ValueError):
    """A rejected screenshot request, carrying the wire error code/status."""

    def __init__(self, message: str, *, code: str = "bad_request", status: int = 400):
        super().__init__(message)
        self.code = code
        self.status = status


def ocr_available() -> bool:
    """Cheap readiness check for ``GET /api/health`` (does not run OCR)."""
    helper = repo_root() / "tools" / "ocr.swift"
    return sys.platform == "darwin" and bool(shutil.which("swift")) and helper.exists()


def _sniff_suffix(data: bytes, filename: str | None) -> str:
    if isinstance(filename, str) and filename.strip():
        suffix = Path(filename.strip()).suffix.lower()
        if suffix not in ALLOWED_SUFFIXES:
            raise ScreenshotError("仅支持 png / jpg / jpeg / bmp / heic / tif 截图")
        return ".jpg" if suffix == ".jpeg" else suffix
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if data.startswith(b"BM"):
        return ".bmp"
    return ".png"


def decode_image(image_base64: object, filename: object = None) -> tuple[bytes, str]:
    """Decode and size-check a base64 screenshot (data: URL prefix tolerated)."""
    if not isinstance(image_base64, str) or not image_base64.strip():
        raise ScreenshotError("缺少图片数据（image_base64）")
    raw = image_base64.strip()
    if raw.startswith("data:") and "," in raw:
        raw = raw.split(",", 1)[1]
    if len(raw) > MAX_BASE64_CHARS:
        raise ScreenshotError(
            f"截图过大（上限 {MAX_IMAGE_BYTES // (1024 * 1024)} MB）", code="too_large", status=413
        )
    try:
        data = base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError):
        raise ScreenshotError("图片不是合法的 base64 编码") from None
    if not data:
        raise ScreenshotError("缺少图片数据（image_base64）")
    if len(data) > MAX_IMAGE_BYTES:
        raise ScreenshotError(
            f"截图过大（上限 {MAX_IMAGE_BYTES // (1024 * 1024)} MB）", code="too_large", status=413
        )
    suffix = _sniff_suffix(data, filename if isinstance(filename, str) else None)
    return data, suffix


def analyze_screenshot(image_base64: object, filename: object = None) -> dict:
    """OCR a screenshot with local macOS Vision and return text + field hints."""
    data, suffix = decode_image(image_base64, filename)
    if not ocr_available():
        raise ScreenshotError(
            "当前环境无法调用本地 OCR（仅支持 macOS + swift + tools/ocr.swift）；请改用文字输入。",
            code="ocr_unavailable",
            status=503,
        )
    fd, tmp = tempfile.mkstemp(prefix="chat_shot_", suffix=suffix)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        try:
            text = ocr_image(tmp)
        except (OCRUnavailable, FileNotFoundError, OSError) as e:
            raise ScreenshotError(f"截图识别失败：{str(e)[:160]}", code="ocr_unavailable", status=503) from e
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass
    text = text.strip()
    if not text:
        raise ScreenshotError("未在截图中识别到文字，请换一张更清晰的截图或改用文字输入。", code="no_text", status=422)
    full_chars = len(text)
    truncated = full_chars > MAX_ATTACHMENT_CHARS
    if truncated:
        text = text[:MAX_ATTACHMENT_CHARS]
    hints = parse_intake(text)
    return {
        "text": text,
        "chars": full_chars,
        "truncated": truncated,
        "held_days": hints.get("held_days"),
        "amount_cny": hints.get("amount_cny"),
        "code_hint": hints.get("code_hint"),
    }
