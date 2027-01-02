"""本机语音转文字（语音输入）：faster-whisper 本地推理，音频不离开本机。

* 可选依赖：``pip install -e ".[voice]"``（或 ``uv pip install faster-whisper``）。
  未安装时 ``asr_available()`` 为 False，``/api/asr`` 返回 503 ``asr_unavailable``，
  文字/截图输入不受影响。
* 模型默认 ``small``（中文普通话 + 金融产品名/代码识别较稳）；可用环境变量
  ``INVEST_ASR_MODEL`` 改为 ``base`` / ``medium`` 等。模型首次使用时下载到
  ``local/asr_models/``（已 gitignore），之后离线可用。
* 国内网络默认走 ``HF_ENDPOINT=https://hf-mirror.com``（可用环境变量覆盖）。
* 隐私：音频写入临时文件 → 本地转写 → ``finally`` 删除；不保存、不上传、不写日志。
"""
from __future__ import annotations

import importlib.util
import logging
import os
import tempfile
import threading
import uuid
from pathlib import Path
from typing import Any

from ..config import repo_root

log = logging.getLogger(__name__)

DEFAULT_MODEL = "small"
ALLOWED_FORMATS = frozenset({"wav", "mp3", "m4a", "webm", "ogg", "oga", "aac", "mp4", "aiff", "aif", "caf", "flac"})
# 语音提问一般 3–15 秒；上下文提示让产品代码/金融词更准（只影响解码先验，不引入数据）
ZH_PROMPT = "以下是普通话语音输入，内容是关于银行理财、基金、持仓、收益、换仓、风险等级的个人提问。"

_LOCK = threading.Lock()
_MODEL: Any | None = None
_MODEL_KEY: str = ""


class ASRUnavailable(RuntimeError):
    """faster-whisper 未安装或当前环境无法运行本地语音识别。"""


class ASRError(RuntimeError):
    """识别失败（音频损坏 / 模型加载或下载失败 / 推理异常）。"""


def asr_available() -> bool:
    try:
        return importlib.util.find_spec("faster_whisper") is not None
    except Exception:  # noqa: BLE001
        return False


def asr_model_name() -> str:
    return (os.environ.get("INVEST_ASR_MODEL") or DEFAULT_MODEL).strip() or DEFAULT_MODEL


def _model_root() -> Path:
    root = repo_root() / "local" / "asr_models"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _get_model():
    global _MODEL, _MODEL_KEY
    name = asr_model_name()
    if _MODEL is not None and _MODEL_KEY == name:
        return _MODEL
    if not asr_available():
        raise ASRUnavailable(
            '本机语音识别未安装：请执行 uv pip install faster-whisper（或 pip install -e ".[voice]"），重启 chat-server 后重试。'
        )
    os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
    try:
        from faster_whisper import WhisperModel
    except Exception as e:  # noqa: BLE001
        raise ASRUnavailable(f"本机语音识别依赖加载失败：{str(e)[:160]}") from e
    # A pre-downloaded local copy (e.g. local/asr_models/whisper-small/ from ModelScope)
    # avoids the HF download at first use; otherwise faster-whisper pulls from HF.
    local_dir = _model_root() / f"whisper-{name}"
    source = str(local_dir) if (local_dir / "model.bin").exists() else name
    try:
        model = WhisperModel(
            source,
            device="cpu",
            compute_type="int8",
            download_root=str(_model_root()),
        )
    except Exception as e:  # noqa: BLE001
        raise ASRError(f"语音模型加载失败（首次使用需下载 {name} 模型）：{str(e)[:200]}") from e
    _MODEL = model
    _MODEL_KEY = name
    return model


def _decode_audio_f32(path: Path, sampling_rate: int = 16000):
    """Decode any browser/WeChat audio container to 16 kHz mono float32 PCM.

    Done here (instead of faster-whisper's own decoder) because PyAV 19 dropped
    the ``metadata_errors`` kwarg its bundled decoder still passes; decoding
    ourselves keeps us compatible with current PyAV wheels and needs no ffmpeg.
    """
    import av
    import numpy as np

    resampler = av.audio.resampler.AudioResampler(format="s16", layout="mono", rate=sampling_rate)
    fifo = av.audio.fifo.AudioFifo()
    chunks: list[bytes] = []

    def _resample(frame) -> None:
        if frame is None:
            return
        frame.pts = None
        for rf in resampler.resample(frame):
            chunks.append(rf.to_ndarray().tobytes())

    try:
        with av.open(str(path), mode="r") as container:
            for frame in container.decode(audio=0):
                frame.pts = None
                fifo.write(frame)
                if fifo.samples >= 500000:
                    _resample(fifo.read())
        if fifo.samples > 0:
            _resample(fifo.read())
        for rf in resampler.resample(None):
            chunks.append(rf.to_ndarray().tobytes())
        del resampler
    except Exception as e:  # noqa: BLE001
        raise ASRError(f"无法解码语音文件（格式不支持或已损坏）：{str(e)[:160]}") from e
    if not chunks:
        return np.zeros(0, dtype=np.float32)
    return np.frombuffer(b"".join(chunks), dtype=np.int16).astype(np.float32) / 32768.0


def transcribe_audio_bytes(data: bytes, fmt: str = "webm", *, language: str | None = "zh") -> str:
    """Transcribe one audio blob locally; returns plain text (possibly empty)."""
    if not data:
        return ""
    if not asr_available():
        raise ASRUnavailable(
            '本机语音识别未安装：请执行 uv pip install faster-whisper（或 pip install -e ".[voice]"），重启 chat-server 后重试。'
        )
    suffix = "." + (fmt.strip().lower().lstrip(".") or "webm")
    tmp = Path(tempfile.gettempdir()) / f"invest_voice_{uuid.uuid4().hex[:10]}{suffix}"
    tmp.write_bytes(data)
    try:
        pcm = _decode_audio_f32(tmp)
        if pcm.size == 0:
            return ""
        with _LOCK:  # one CPU-heavy decode at a time (single-worker local demo)
            model = _get_model()
            try:
                segments, _info = model.transcribe(
                    pcm,
                    language=(language or None),
                    beam_size=5,
                    vad_filter=True,
                    condition_on_previous_text=False,
                    initial_prompt=ZH_PROMPT if (language or "zh") == "zh" else None,
                )
                parts = [str(getattr(seg, "text", "") or "") for seg in segments]
            except Exception as e:  # noqa: BLE001
                raise ASRError(f"语音识别失败：{str(e)[:200]}") from e
        return "".join(parts).strip()
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
