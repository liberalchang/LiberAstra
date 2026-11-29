"""Qwen3-ASR 适配、transformers 兼容补丁与句子聚合。"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from speech_service.engine import runtime
from speech_service.engine.catalog import (
    _CHUNK_BREAKS,
    _QWEN_LANG,
    _QWEN_TO_ISO,
    _is_filesystem_model,
)
from speech_service.engine.runtime import resolve_device

_QWEN_PARAM_NAMES = frozenset(
    {"timestamps", "max_new_tokens", "max_inference_batch_size", "response_format"}
)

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


def _qwen_language(language: str | None) -> str | None:
    raw = (language or "").strip()
    if not raw:
        return None
    code = raw.split("-")[0].lower()
    if code in _QWEN_LANG:
        return _QWEN_LANG[code]
    titled = raw[:1].upper() + raw[1:].lower()
    if titled in set(_QWEN_LANG.values()):
        return titled
    raise ValueError(f"Qwen3-ASR 不支持语言 {language}")


def _iso_from_qwen(language: str | None) -> str | None:
    raw = (language or "").split(",")[0].strip()
    if not raw:
        return None
    return _QWEN_TO_ISO.get(raw.lower(), raw.lower())


def _local_or_repo(flat_name: str, repo_id: str) -> str:
    """平铺目录里有 config.json 就用本地路径，否则用仓库 id 走 Hugging Face 缓存。"""
    flat = Path(os.environ.get("HF_HOME", "/models")) / flat_name
    if (flat / "config.json").is_file():
        return str(flat)
    return repo_id


def _aggregate_qwen_chunks(items: object) -> list[dict]:
    """字词级时间戳按标点或停顿收成句子，结构与 faster-whisper 的 chunks 一致。"""
    chunks: list[dict] = []
    buf: list[str] = []
    start: float | None = None
    end = 0.0
    prev_end: float | None = None

    def flush() -> None:
        nonlocal buf, start, prev_end
        text = "".join(buf).strip()
        if text and start is not None:
            chunks.append({"start": start, "end": end, "text": text})
        buf = []
        start = None
        prev_end = None

    for item in items or []:
        text = str(getattr(item, "text", "") or "")
        if not text:
            continue
        item_start = float(getattr(item, "start_time", 0.0) or 0.0)
        item_end = float(getattr(item, "end_time", item_start) or item_start)
        if prev_end is not None and item_start - prev_end > 0.6 and buf:
            flush()
        if start is None:
            start = item_start
        buf.append(text)
        end = item_end
        prev_end = item_end
        if text[-1] in _CHUNK_BREAKS:
            flush()
    flush()
    return chunks


def _ensure_qwen_transformers_compat() -> None:
    """qwen-asr 0.0.6 按 transformers 4.57 编写。5.2 删了装饰器，也不再登记 default RoPE。"""
    import torch
    import transformers.modeling_rope_utils as rope_utils
    from transformers.utils import generic

    if not hasattr(generic, "check_model_inputs"):

        def check_model_inputs(func=None):
            def decorator(fn):
                return fn

            if func is None:
                return decorator
            return decorator(func)

        generic.check_model_inputs = check_model_inputs

    if "default" not in rope_utils.ROPE_INIT_FUNCTIONS:

        def _compute_default_rope_parameters(config, device=None, seq_len=None, **rope_kwargs):
            # 与 transformers 4.57 的 default RoPE 相同：theta 与 head 维度决定频率。
            if rope_kwargs:
                base = rope_kwargs["base"]
                dim = rope_kwargs["dim"]
            else:
                base = config.rope_theta
                partial = getattr(config, "partial_rotary_factor", 1.0)
                head_dim = getattr(config, "head_dim", None) or config.hidden_size // config.num_attention_heads
                dim = int(head_dim * partial)
            inv_freq = 1.0 / (
                base ** (torch.arange(0, dim, 2, dtype=torch.int64).to(device=device, dtype=torch.float) / dim)
            )
            return inv_freq, 1.0

        rope_utils.ROPE_INIT_FUNCTIONS["default"] = _compute_default_rope_parameters

    # transformers 5.2 不再给每个 config 自动放 pad_token_id，Qwen thinker 初始化会读它。
    from qwen_asr.core.transformers_backend.configuration_qwen3_asr import (
        Qwen3ASRThinkerConfig,
    )

    if getattr(Qwen3ASRThinkerConfig, "_liber_pad_patched", False):
        return
    original_init = Qwen3ASRThinkerConfig.__init__

    def _thinker_init(self, *args, **kwargs):
        pad_token_id = kwargs.get("pad_token_id")
        original_init(self, *args, **kwargs)
        try:
            object.__getattribute__(self, "pad_token_id")
        except AttributeError:
            self.pad_token_id = pad_token_id

    Qwen3ASRThinkerConfig.__init__ = _thinker_init
    Qwen3ASRThinkerConfig._liber_pad_patched = True

    # transformers 5.2 在初始化 RoPE buffer 时会调用这个方法，qwen-asr 的类里没有。
    import qwen_asr.core.transformers_backend.modeling_qwen3_asr as qwen_modeling

    def compute_default_rope_parameters(self, config, device=None, **kwargs):
        return self.rope_init_fn(config, device)

    for cls in vars(qwen_modeling).values():
        if (
            isinstance(cls, type)
            and "RotaryEmbedding" in cls.__name__
            and "compute_default_rope_parameters" not in cls.__dict__
        ):
            cls.compute_default_rope_parameters = compute_default_rope_parameters

    # qwen-asr 传入 fix_mistral_regex，transformers 5.2 又原样展开 kwargs，会重复传参。
    from transformers import AutoProcessor

    if not getattr(AutoProcessor, "_liber_mistral_patched", False):
        original_processor = AutoProcessor.from_pretrained

        def _processor_from_pretrained(*args, **kwargs):
            kwargs.pop("fix_mistral_regex", None)
            return original_processor(*args, **kwargs)

        AutoProcessor.from_pretrained = staticmethod(_processor_from_pretrained)
        AutoProcessor._liber_mistral_patched = True


def _transcribe_qwen(
    audio_path: str,
    language: str | None,
    model_id: str,
    params: dict[str, Any] | None = None,
) -> dict:
    import torch

    options = _qwen_kwargs(params or {})
    _ensure_qwen_transformers_compat()
    from qwen_asr import Qwen3ASRModel

    if _is_filesystem_model(model_id):
        asr_path = model_id
    else:
        asr_path = _local_or_repo("Qwen3-ASR-1.7B", "Qwen/Qwen3-ASR-1.7B")
    aligner = os.getenv("LIBER_SPEECH_QWEN_ALIGNER_MODEL", "").strip()
    if not aligner:
        aligner = _local_or_repo("Qwen3-ForcedAligner-0.6B", "Qwen/Qwen3-ForcedAligner-0.6B")
    device = "cuda:0" if resolve_device() == "cuda" else "cpu"
    dtype = torch.float16
    if device.startswith("cuda") and torch.cuda.is_bf16_supported():
        dtype = torch.bfloat16
    runtime._asr = Qwen3ASRModel.from_pretrained(
        asr_path,
        dtype=dtype,
        device_map=device,
        max_inference_batch_size=options["max_inference_batch_size"],
        max_new_tokens=options["max_new_tokens"],
        forced_aligner=aligner,
        forced_aligner_kwargs={"dtype": dtype, "device_map": device},
    )
    runtime._asr_name = "qwen3-asr-1.7b"
    qwen_language = _qwen_language(language)
    results = runtime._asr.transcribe(
        audio=audio_path,
        language=qwen_language,
        return_time_stamps=options["return_time_stamps"],
    )
    first = results[0] if results else None
    text = str(getattr(first, "text", "") or "").strip()
    stamps = getattr(first, "time_stamps", None) if first is not None else None
    items = list(stamps) if stamps is not None else []
    chunks = _aggregate_qwen_chunks(items) if options["return_time_stamps"] else []
    if not chunks and text:
        chunks = [{"start": 0.0, "end": 0.0, "text": text}]
    words: list[dict[str, Any]] = []
    if options["timestamps"] == "word":
        for item in items:
            word = str(getattr(item, "text", "") or "")
            if not word:
                continue
            start = float(getattr(item, "start_time", 0.0) or 0.0)
            end = float(getattr(item, "end_time", start) or start)
            words.append({"start": start, "end": end, "text": word})
    detected = _iso_from_qwen(getattr(first, "language", None) if first is not None else None)
    return {
        "text": text or "".join(c["text"] for c in chunks).strip(),
        "chunks": chunks,
        "words": words,
        "language": detected or (language or None),
        "language_probability": None,
        "duration": None,
        "duration_after_vad": None,
        "model": "qwen3-asr-1.7b",
    }
