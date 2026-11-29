"""Chatterbox VC 适配器。"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

_CHATTERBOX_SR = 24000


def _models_root() -> Path:
    return Path(os.getenv("HF_HOME", "/models"))


def _chatterbox_vc_dir() -> Path:
    raw = os.getenv("LIBER_SPEECH_CHATTERBOX_VC_DIR", "").strip()
    if raw:
        path = Path(raw)
    else:
        root = _models_root() / "models--ResembleAI--chatterbox" / "snapshots"
        candidates = sorted(
            (item for item in root.glob("*") if (item / "s3gen.safetensors").is_file()),
            key=lambda item: item.stat().st_mtime,
        )
        if not candidates:
            raise FileNotFoundError(f"找不到 Chatterbox VC 权重: {root}/*/s3gen.safetensors")
        path = candidates[-1]
    if not (path / "s3gen.safetensors").is_file():
        raise FileNotFoundError(f"缺少 Chatterbox VC 权重: {path / 's3gen.safetensors'}")
    return path
def _load_chatterbox_vc(device: str) -> Any:
    from chatterbox.vc import ChatterboxVC

    return ChatterboxVC.from_local(str(_chatterbox_vc_dir()), device)
def _chatterbox_convert(vc: dict[str, Any], window_path: Path) -> tuple[Any, int]:
    import numpy as np

    wave = vc["model"].generate(str(window_path))
    if hasattr(wave, "detach"):
        wave = wave.detach().cpu().numpy()
    audio = np.asarray(wave, dtype=np.float32).squeeze()
    return audio, int(_CHATTERBOX_SR)
