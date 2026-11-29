"""Demucs 权重归一化与人声/伴奏分离。"""

from __future__ import annotations

import importlib.util
import os
import shutil
from pathlib import Path
from typing import Any

from speech_service.engine import runtime
from speech_service.engine.runtime import (
    _drop_asr,
    _drop_separator,
    _drop_tts,
    _lock,
    resolve_device,
)

_DEMUCS_CHECKPOINT = "955717e8-8726e21a.th"


def _models_root() -> Path:
    return Path(os.getenv("HF_HOME", "/models"))


def _model_dir(env_name: str, default_name: str) -> Path:
    raw = os.getenv(env_name, "").strip()
    return Path(raw) if raw else _models_root() / default_name


def _demucs_dir() -> Path:
    return _model_dir("LIBER_SPEECH_DEMUCS_DIR", "demucs")


def _demucs_checkpoints() -> list[Path]:
    root = _demucs_dir()
    return sorted(root.rglob("*.th")) if root.is_dir() else []


def separate_available() -> bool:
    """Demucs 依赖和本地权重都在时才开放「分离背景音」。"""
    if importlib.util.find_spec("demucs") is None:
        return False
    root = _demucs_dir()
    return (root / "hubconf.py").is_file() or bool(_demucs_checkpoints())


def _ensure_demucs_compat() -> Path:
    """把上传目录里的 htdemucs 权重放到 torch.hub 期望的缓存名，离线也能加载。"""
    import torch

    target = Path(os.getenv("TORCH_HOME", str(_models_root()))) / "hub" / "checkpoints" / _DEMUCS_CHECKPOINT
    torch.hub.set_dir(str(target.parent.parent))
    if target.is_file():
        return target
    candidates = _demucs_checkpoints()
    if not candidates:
        raise FileNotFoundError(
            f"找不到 Demucs 权重: {_demucs_dir()}/*.th（期望 {_DEMUCS_CHECKPOINT}）"
        )
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.link(candidates[0], target)
    except OSError:
        shutil.copy2(candidates[0], target)
def separate(source: str) -> tuple[Any, Any, int]:
    """用 Demucs 分离 vocals / accompaniment，返回两个 [channels, samples] 数组。"""
    import numpy as np
    import torchaudio
    from demucs.apply import apply_model
    from demucs.pretrained import get_model

    if not separate_available():
        raise ValueError("Demucs 不可用：缺少依赖或 /models/demucs 权重")
    device = resolve_device()
    with _lock:
        _drop_tts()
        _drop_asr()
        try:
            _ensure_demucs_compat()
            model = get_model("htdemucs")
            model.to(device)
            model.eval()
            runtime._separator = model
            wave, sr = torchaudio.load(source)
            if wave.size(0) == 1:
                wave = wave.repeat(2, 1)
            if sr != model.samplerate:
                wave = torchaudio.functional.resample(wave, sr, model.samplerate)
            ref = wave.mean(0)
            wave = (wave - ref.mean()) / (ref.std() + 1e-8)
            sources = apply_model(
                model,
                wave[None],
                device=device,
                shifts=1,
                split=True,
                overlap=0.25,
                progress=False,
            )[0]
            sources = sources * ref.std() + ref.mean()
            vocals = sources[model.sources.index("vocals")]
            accompaniment = sources.sum(0) - vocals
            return (
                vocals.detach().cpu().numpy().astype(np.float32),
                accompaniment.detach().cpu().numpy().astype(np.float32),
                int(model.samplerate),
            )
        finally:
            _drop_separator()
