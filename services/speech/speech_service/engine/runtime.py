"""全局推理锁、设备解析与 CUDA 释放。"""

from __future__ import annotations

import os
from threading import Lock
from typing import Any

_lock = Lock()
_asr = None
_asr_name = ""
_tts = None
_tts_id = ""
_vc: dict[str, Any] | None = None
_vc_id = ""
_separator: Any | None = None


def resolve_device(choice: str | None = None) -> str:
    """显式传入 cpu 或 cuda 时直接使用。否则读 LIBER_SPEECH_DEVICE，auto 在有显卡时用 cuda。"""
    if choice is None:
        choice = os.getenv("LIBER_SPEECH_DEVICE", "auto")
    choice = choice.strip().lower()
    if choice in {"cpu", "cuda"}:
        return choice
    import torch

    return "cuda" if torch.cuda.is_available() else "cpu"


def asr_ready() -> bool:
    return _asr is not None


def tts_ready() -> bool:
    return _tts is not None


def _release_cuda() -> None:
    import gc

    gc.collect()
    try:
        import torch
    except ImportError:
        return
    if torch.cuda.is_available():
        torch.cuda.empty_cache()


def _drop_tts() -> None:
    """丢掉当前引擎，并尽量交还显存。"""
    global _tts, _tts_id
    _tts = None
    _tts_id = ""
    _release_cuda()


def _drop_asr() -> None:
    """换识别模型前丢掉旧的 faster-whisper，避免两份权重同时占着显存。"""
    global _asr, _asr_name
    _asr = None
    _asr_name = ""
    _release_cuda()


def _drop_vc() -> None:
    global _vc, _vc_id
    _vc = None
    _vc_id = ""
    _release_cuda()


def _drop_separator() -> None:
    global _separator
    _separator = None
    _release_cuda()
