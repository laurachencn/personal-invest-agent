"""本地截图 OCR：优先 macOS Vision（tools/ocr.swift）；失败时提示用户改用 --text 粘贴文本。

隐私：图片只在本机处理，不上传；不依赖外部 OCR 服务。
"""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

from .config import repo_root


class OCRUnavailable(RuntimeError):
    pass


def ocr_image(path: str | Path) -> str:
    p = Path(path).expanduser()
    if not p.exists():
        raise FileNotFoundError(f"图片不存在: {p}")
    swift = shutil.which("swift")
    helper = repo_root() / "tools" / "ocr.swift"
    if sys.platform != "darwin" or not swift or not helper.exists():
        raise OCRUnavailable(
            "当前环境无法调用 macOS Vision OCR；请把截图里的产品名称/代码用 --text 传入，或手动输入 --name/--code。"
        )
    proc = subprocess.run([swift, str(helper), str(p)], capture_output=True, text=True, timeout=120)
    if proc.returncode != 0:
        raise OCRUnavailable(f"OCR 失败（退出码 {proc.returncode}）: {proc.stderr.strip()[:200]}")
    text = "\n".join(ln.strip() for ln in proc.stdout.splitlines() if ln.strip())
    if not text:
        raise OCRUnavailable("未在图片中识别到文字；请确认截图清晰，或改用 --text/--name/--code。")
    return text
