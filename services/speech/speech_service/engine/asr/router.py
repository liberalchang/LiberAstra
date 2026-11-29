"""ASR 模型别名规范化、目录探测与分发。"""

from __future__ import annotations

from typing import Any

from speech_service.engine.asr.qwen_asr import _transcribe_qwen
from speech_service.engine.asr.whisper import _transcribe_whisper
from speech_service.engine.catalog import _asr_kind, resolve_asr_model
from speech_service.engine.runtime import _drop_asr, _drop_tts, _lock

def transcribe(
    audio_path: str,
    *,
    language: str | None,
    task: str,
    model: str | None = None,
    **params: Any,
) -> dict:
    """转写。model 为空时用环境变量。结束后释放识别模型显存。"""
    model_id = resolve_asr_model(model)
    kind = _asr_kind(model_id)
    if kind == "qwen" and (task or "transcribe") == "translate":
        raise ValueError("Qwen3-ASR 不支持语音翻译，请改用 large-v3")
    with _lock:
        _drop_tts()
        try:
            if kind == "qwen":
                return _transcribe_qwen(audio_path, language, model_id, params)
            return _transcribe_whisper(audio_path, language, task, model_id, params)
        finally:
            _drop_asr()
