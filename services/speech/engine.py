"""过渡期 re-export：测试与旧引用可继续 import engine。"""

from speech_service.engine import *  # noqa: F403
from speech_service.engine import (
    _drop_asr,
    _drop_tts,
    _install_dac_stub,
    _load_tts,
    _normalize_segments,
    _pad_segments,
    _plan_windows,
    _prepare_reference,
    _qwen_kwargs,
    _transcribe_qwen,
    _transcribe_whisper,
    _whisper_kwargs,
)
