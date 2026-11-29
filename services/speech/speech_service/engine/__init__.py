"""核心推理引擎层：按能力拆包，统一锁与显存释放。"""

from __future__ import annotations

from speech_service.engine.asr.qwen_asr import _qwen_kwargs, _transcribe_qwen
from speech_service.engine.asr.router import transcribe
from speech_service.engine.asr.whisper import _transcribe_whisper, _whisper_kwargs
from speech_service.engine.catalog import (
    ALIASES,
    LANGS_23,
    _SPECS,
    _asr_kind,
    _canonical_asr_id,
    _is_filesystem_model,
    asr_catalog,
    configured_models,
    default_asr_model,
    default_tts_model,
    resolve_asr_model,
    resolve_model,
    tts_catalog,
)
from speech_service.engine.runtime import (
    _drop_asr,
    _drop_separator,
    _drop_tts,
    _drop_vc,
    _lock,
    _release_cuda,
    asr_ready,
    resolve_device,
    tts_ready,
)
from speech_service.engine.tts.chatterbox import (
    _build_tts,
    _checked_language,
    _language_code,
    _load_tts,
    synthesize,
)
from speech_service.engine.vc.demucs_separator import separate, separate_available
from speech_service.engine.vc.pipeline import (
    _normalize_segments,
    _pad_segments,
    _plan_windows,
    _prepare_reference,
    convert,
    default_vc_model,
    resolve_vc_model,
    vc_catalog,
)
from speech_service.engine.vc.seed_vc_adapter import _install_dac_stub

__all__ = [
    "ALIASES",
    "LANGS_23",
    "_SPECS",
    "_asr_kind",
    "_build_tts",
    "_canonical_asr_id",
    "_checked_language",
    "_drop_asr",
    "_drop_separator",
    "_drop_tts",
    "_drop_vc",
    "_install_dac_stub",
    "_is_filesystem_model",
    "_language_code",
    "_load_tts",
    "_lock",
    "_normalize_segments",
    "_pad_segments",
    "_plan_windows",
    "_prepare_reference",
    "_qwen_kwargs",
    "_release_cuda",
    "_transcribe_qwen",
    "_transcribe_whisper",
    "_whisper_kwargs",
    "asr_catalog",
    "asr_ready",
    "configured_models",
    "convert",
    "default_asr_model",
    "default_tts_model",
    "default_vc_model",
    "resolve_asr_model",
    "resolve_device",
    "resolve_model",
    "resolve_vc_model",
    "separate",
    "separate_available",
    "synthesize",
    "transcribe",
    "tts_catalog",
    "tts_ready",
    "vc_catalog",
]
