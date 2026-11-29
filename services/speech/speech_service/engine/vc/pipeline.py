"""分段归一化、窗口切分、padding、crossfade 与 convert 编排。"""

from __future__ import annotations

import math
import os
import tempfile
from pathlib import Path
from typing import Any

from speech_service.engine import runtime
from speech_service.engine.runtime import (
    _drop_asr,
    _drop_tts,
    _drop_vc,
    _lock,
    resolve_device,
)
from speech_service.engine.vc.chatterbox_vc import (
    _CHATTERBOX_SR,
    _chatterbox_convert,
    _load_chatterbox_vc,
)
from speech_service.engine.vc.seed_vc_adapter import (
    _load_seedvc_models,
    _seedvc_convert,
)

_VC_SPECS: dict[str, dict[str, str]] = {
    "chatterbox": {"label": "Chatterbox VC", "kind": "chatterbox"},
    "seed-vc": {"label": "Seed-VC", "kind": "seedvc"},
}
_VC_ALIASES = {
    "chatterbox-vc": "chatterbox",
    "seed_vc": "seed-vc",
    "seedvc": "seed-vc",
    "seed-vc-v1": "seed-vc",
}
_VC_MAX_WINDOW_S = 20.0
_VC_CONTEXT_S = 0.15
_VC_FADE_S = 0.02


def vc_catalog() -> list[dict[str, str]]:
    return [{"id": model_id, "label": spec["label"]} for model_id, spec in _VC_SPECS.items()]


def default_vc_model() -> str:
    raw = os.getenv("LIBER_SPEECH_VC_MODEL", "chatterbox").strip().lower() or "chatterbox"
    return _VC_ALIASES.get(raw, raw)


def resolve_vc_model(model: str | None) -> str:
    raw = (model or "").strip().lower()
    if raw in {"", "default"}:
        raw = default_vc_model()
    key = _VC_ALIASES.get(raw, raw)
    if key not in _VC_SPECS:
        raise ValueError("VC 模型只支持 chatterbox、seed-vc")
    return key


def _load_vc(model_id: str, device: str) -> dict[str, Any]:
    if runtime._vc is not None and runtime._vc_id == model_id:
        return runtime._vc
    _drop_vc()
    if model_id == "chatterbox":
        runtime._vc = {
            "kind": "chatterbox",
            "model": _load_chatterbox_vc(device),
            "sr": _CHATTERBOX_SR,
            "device": device,
        }
    else:
        loaded = _load_seedvc_models(device)
        loaded["kind"] = "seedvc"
        loaded["device"] = device
        runtime._vc = loaded
    runtime._vc_id = model_id
    return runtime._vc


def _normalize_segments(
    segments: list[dict[str, Any]] | None,
    duration: float,
    *,
    merge_gap: float = 0.05,
    min_segment: float = 0.02,
) -> list[tuple[float, float]]:
    if segments is None:
        return [(0.0, duration)]
    raw: list[tuple[float, float]] = []
    for item in segments:
        if isinstance(item, dict):
            start, end = item.get("start"), item.get("end")
        else:
            try:
                start, end = item[0], item[1]
            except (TypeError, IndexError, KeyError):
                continue
        try:
            start = max(0.0, min(duration, float(start)))
            end = max(0.0, min(duration, float(end)))
        except (TypeError, ValueError):
            continue
        if end - start >= min_segment:
            raw.append((start, end))
    raw.sort()
    merged: list[tuple[float, float]] = []
    for start, end in raw:
        if merged and start - merged[-1][1] < merge_gap:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def _split_segment(start: float, end: float, max_window: float) -> list[tuple[float, float]]:
    length = end - start
    if length <= max_window:
        return [(start, end)]
    count = max(2, math.ceil(length / max_window))
    step = length / count
    return [(start + index * step, start + (index + 1) * step) for index in range(count)]


def _plan_windows(
    segments: list[tuple[float, float]],
    duration: float,
    *,
    max_window: float = _VC_MAX_WINDOW_S,
    context: float = _VC_CONTEXT_S,
) -> list[tuple[float, float, float, float]]:
    """返回 (窗口起点, 窗口终点, 写回起点, 写回终点)。"""
    windows: list[tuple[float, float, float, float]] = []
    for index, (start, end) in enumerate(segments):
        left = segments[index - 1][1] if index > 0 else 0.0
        right = segments[index + 1][0] if index + 1 < len(segments) else duration
        for piece_start, piece_end in _split_segment(start, end, max_window):
            win_start = max(piece_start - context, left, 0.0)
            win_end = min(piece_end + context, right, duration)
            if win_end - win_start >= 0.02:
                windows.append((win_start, win_end, piece_start, piece_end))
    return windows


def _resample(audio: Any, source_sr: int, target_sr: int) -> Any:
    import librosa

    if source_sr == target_sr:
        return audio
    return librosa.resample(audio, orig_sr=source_sr, target_sr=target_sr)


def _fit_length(audio: Any, length: int) -> Any:
    import numpy as np

    if length <= 0:
        return np.zeros(0, dtype=np.float32)
    if len(audio) >= length:
        return audio[:length]
    return np.pad(audio, (0, length - len(audio))).astype(np.float32)


def _fade_edges(audio: Any, sample_rate: int, fade_seconds: float = _VC_FADE_S) -> None:
    import numpy as np

    fade = min(int(fade_seconds * sample_rate), len(audio) // 2)
    if fade <= 0:
        return
    ramp = (np.cos(np.linspace(np.pi, 0, fade)) + 1.0) / 2.0
    audio[:fade] *= ramp
    audio[-fade:] *= ramp[::-1]


def _crossfade(chunk1: Any, chunk2: Any, overlap: int) -> Any:
    import numpy as np

    overlap = max(0, min(overlap, len(chunk1), len(chunk2)))
    if overlap == 0:
        return np.concatenate([chunk1, chunk2])
    fade_out = np.cos(np.linspace(0, np.pi / 2, overlap)) ** 2
    fade_in = np.cos(np.linspace(np.pi / 2, 0, overlap)) ** 2
    chunk2 = chunk2.copy()
    chunk2[:overlap] = chunk2[:overlap] * fade_in + chunk1[-overlap:] * fade_out
    return chunk2
def _pad_segments(
    segments: list[tuple[float, float]], duration: float, padding: float
) -> list[tuple[float, float]]:
    if padding <= 0:
        return segments
    padded = [
        {"start": max(0.0, start - padding), "end": min(duration, end + padding)}
        for start, end in segments
    ]
    return _normalize_segments(padded, duration, merge_gap=0.0, min_segment=0.0)


def _prepare_reference(
    prompt: Path,
    *,
    ref_start: float,
    ref_duration: float,
    ref_max_len: float | None,
    temp_dir: Path,
) -> Path:
    import librosa
    import soundfile as sf

    audio, sample_rate = librosa.load(str(prompt), sr=None, mono=True)
    if not len(audio) or sample_rate <= 0:
        raise ValueError("参考音频为空")
    total = len(audio) / float(sample_rate)
    start = max(0.0, min(ref_start, total))
    duration = ref_duration if ref_duration > 0 else max(0.0, total - start)
    if ref_max_len is not None:
        duration = min(duration, ref_max_len)
    if start <= 0 and duration >= total:
        return prompt
    end = min(total, start + duration)
    if end <= start:
        raise ValueError("参考音频切片为空")
    target = temp_dir / f"reference{Path(prompt).suffix or '.wav'}"
    sf.write(
        target,
        audio[int(start * sample_rate) : int(end * sample_rate)],
        sample_rate,
        subtype="PCM_16",
    )
    return target


def convert(
    source: str,
    *,
    model: str | None,
    prompt: str | None,
    segments: list[dict[str, Any]] | None,
    convert_all: bool = False,
    segment_padding: float = 0.0,
    merge_gap: float = 0.05,
    min_segment: float = 0.02,
    ref_start: float = 0.0,
    ref_duration: float = 0.0,
    ref_max_len: float | None = None,
    seed: int | None = None,
    diffusion_steps: int = 10,
    inference_cfg_rate: float = 0.7,
    n_quantizers: int = 3,
    temperature: float = 1.0,
    max_window: float = _VC_MAX_WINDOW_S,
    context: float = _VC_CONTEXT_S,
    fade: float = _VC_FADE_S,
    length_adjust: float = 1.0,
    overlap_frame_len: int = 16,
) -> tuple[Any, int]:
    """按分段换音，未覆盖区间保留原始输入。返回 (音频数组, 采样率)。"""
    import librosa
    import numpy as np
    import soundfile as sf

    model_id = resolve_vc_model(model)
    if not prompt or not Path(prompt).is_file():
        raise ValueError("参考音频不存在")
    if convert_all:
        if segments:
            raise ValueError("convert_all=true 时不能同时传 segments")
        segments = None
    audio, sample_rate = librosa.load(source, sr=None, mono=True)
    audio = np.asarray(audio, dtype=np.float32)
    if not len(audio):
        raise ValueError("源音频为空")
    duration = len(audio) / float(sample_rate)
    normalized = _normalize_segments(
        segments, duration, merge_gap=merge_gap, min_segment=min_segment
    )
    normalized = _pad_segments(normalized, duration, segment_padding)
    if not normalized:
        raise ValueError("没有可用的换音分段")
    windows = _plan_windows(normalized, duration, max_window=max_window, context=context)
    if not windows:
        raise ValueError("没有可用的换音分段")

    device = resolve_device()
    reference_max = (
        10.0 if model_id == "chatterbox" else (ref_max_len if ref_max_len is not None else 25.0)
    )
    with _lock:
        _drop_tts()
        _drop_asr()
        try:
            if seed is not None:
                import torch

                torch.manual_seed(int(seed))
                if torch.cuda.is_available():
                    torch.cuda.manual_seed_all(int(seed))
            vc = _load_vc(model_id, device)
            with tempfile.TemporaryDirectory(prefix="liber-vc-") as temp:
                temp_dir = Path(temp)
                reference = _prepare_reference(
                    Path(prompt),
                    ref_start=ref_start,
                    ref_duration=ref_duration,
                    ref_max_len=reference_max,
                    temp_dir=temp_dir,
                )
                if model_id == "chatterbox":
                    vc["model"].set_target_voice(str(reference))
                output = audio.copy()
                for index, (win_start, win_end, seg_start, seg_end) in enumerate(windows):
                    window_path = temp_dir / f"window-{index:04d}.wav"
                    start_sample = max(0, round(win_start * sample_rate))
                    end_sample = min(len(audio), round(win_end * sample_rate))
                    sf.write(
                        window_path,
                        audio[start_sample:end_sample],
                        sample_rate,
                        subtype="PCM_16",
                    )
                    if model_id == "chatterbox":
                        converted, converted_sr = _chatterbox_convert(vc, window_path)
                    else:
                        converted, converted_sr = _seedvc_convert(
                            window_path,
                            str(reference),
                            vc,
                            diffusion_steps=diffusion_steps,
                            inference_cfg_rate=inference_cfg_rate,
                            n_quantizers=n_quantizers,
                            temperature=temperature,
                            length_adjust=length_adjust,
                            overlap_frame_len=overlap_frame_len,
                        )
                    converted = _resample(
                        np.asarray(converted, dtype=np.float32), converted_sr, sample_rate
                    )
                    window_len = max(0, round((win_end - win_start) * sample_rate))
                    converted = _fit_length(converted, window_len)
                    crop_start = round((seg_start - win_start) * sample_rate)
                    crop_end = round((seg_end - win_start) * sample_rate)
                    crop = converted[crop_start:crop_end]
                    write_start = max(0, round(seg_start * sample_rate))
                    write_end = min(len(output), round(seg_end * sample_rate))
                    crop = _fit_length(crop, write_end - write_start)
                    _fade_edges(crop, sample_rate, fade)
                    output[write_start:write_end] = crop
            return output, sample_rate
        finally:
            _drop_vc()
