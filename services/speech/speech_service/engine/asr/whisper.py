"""faster-whisper 加载与转写。"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from speech_service.engine import runtime
from speech_service.engine.catalog import _is_filesystem_model
from speech_service.engine.runtime import resolve_device

def _whisper_load_target(model_id: str) -> str:
    """平铺目录优先，否则把别名交给 faster-whisper 去 Hugging Face 缓存里找。"""
    if _is_filesystem_model(model_id):
        return model_id
    flat = Path(os.environ.get("HF_HOME", "/models")) / f"faster-whisper-{model_id}"
    if (flat / "model.bin").is_file():
        return str(flat)
    return model_id


_WHISPER_PARAM_NAMES = frozenset(
    {
        "beam_size",
        "best_of",
        "patience",
        "length_penalty",
        "repetition_penalty",
        "no_repeat_ngram_size",
        "temperature",
        "compression_ratio_threshold",
        "log_prob_threshold",
        "no_speech_threshold",
        "condition_on_previous_text",
        "prompt_reset_on_temperature",
        "initial_prompt",
        "prefix",
        "hotwords",
        "suppress_blank",
        "suppress_tokens",
        "max_initial_timestamp",
        "prepend_punctuations",
        "append_punctuations",
        "multilingual",
        "vad_filter",
        "vad_parameters",
        "chunk_length",
        "clip_timestamps",
        "hallucination_silence_threshold",
        "language_detection_threshold",
        "language_detection_segments",
        "max_new_tokens",
    }
)
_QWEN_PARAM_NAMES = frozenset(
    {"timestamps", "max_new_tokens", "max_inference_batch_size", "response_format"}
)


def _whisper_kwargs(params: dict[str, Any]) -> dict[str, Any]:
    timestamps = params.get("timestamps", "segment")
    if timestamps not in {"none", "segment", "word"}:
        raise ValueError(f"未知 timestamps 粒度 {timestamps}")
    kwargs: dict[str, Any] = {}
    if timestamps == "none":
        kwargs["without_timestamps"] = True
    elif timestamps == "word":
        kwargs["word_timestamps"] = True
    for name in _WHISPER_PARAM_NAMES:
        value = params.get(name)
        if value is not None:
            kwargs[name] = value
    unknown = set(params) - _WHISPER_PARAM_NAMES - {"timestamps", "response_format"}
    if unknown:
        raise ValueError(f"faster-whisper 不支持参数 {', '.join(sorted(unknown))}")
    return kwargs


def _qwen_kwargs(params: dict[str, Any]) -> dict[str, Any]:
    timestamps = params.get("timestamps", "segment")
    if timestamps not in {"none", "segment", "word"}:
        raise ValueError(f"未知 timestamps 粒度 {timestamps}")
    unknown = set(params) - _QWEN_PARAM_NAMES
    if unknown:
        raise ValueError(f"Qwen3-ASR 不支持参数 {', '.join(sorted(unknown))}")
    return {
        "timestamps": timestamps,
        "return_time_stamps": timestamps != "none",
        "max_new_tokens": int(params.get("max_new_tokens", 512)),
        "max_inference_batch_size": int(params.get("max_inference_batch_size", 4)),
    }


def _transcribe_whisper(
    audio_path: str,
    language: str | None,
    task: str,
    model_id: str,
    params: dict[str, Any] | None = None,
) -> dict:
    from faster_whisper import WhisperModel

    target = _whisper_load_target(model_id)
    runtime._asr = WhisperModel(target, device=resolve_device(), compute_type="float16")
    runtime._asr_name = model_id
    kwargs = _whisper_kwargs(params or {})
    segments, info = runtime._asr.transcribe(
        audio_path, language=language or None, task=task, **kwargs
    )
    chunks: list[dict[str, Any]] = []
    words_all: list[dict[str, Any]] = []
    for segment in segments:
        chunk: dict[str, Any] = {
            "start": segment.start,
            "end": segment.end,
            "text": segment.text.strip(),
        }
        segment_words = getattr(segment, "words", None)
        if segment_words:
            words = [
                {
                    "start": word.start,
                    "end": word.end,
                    "text": word.word,
                    "probability": word.probability,
                }
                for word in segment_words
            ]
            chunk["words"] = words
            words_all.extend(words)
        chunks.append(chunk)
    public = model_id if not _is_filesystem_model(model_id) else Path(model_id).name
    return {
        "text": "".join(c["text"] for c in chunks).strip(),
        "chunks": chunks,
        "words": words_all,
        "language": info.language,
        "language_probability": getattr(info, "language_probability", None),
        "duration": getattr(info, "duration", None),
        "duration_after_vad": getattr(info, "duration_after_vad", None),
        "model": public,
    }
