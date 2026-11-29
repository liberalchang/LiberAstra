"""音频编解码与落盘。"""

from __future__ import annotations

import wave
from pathlib import Path

from fastapi import HTTPException


def save_wav(path: Path, sample_rate: int, wav: object) -> None:
    import numpy as np

    if hasattr(wav, "detach"):
        audio = wav.detach().cpu().numpy()  # type: ignore[union-attr]
    else:
        audio = np.asarray(wav)
    audio = np.squeeze(audio).astype(np.float32)
    pcm = np.clip(audio, -1.0, 1.0)
    pcm = (pcm * 32767.0).astype(np.int16)
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(sample_rate)
        handle.writeframes(pcm.tobytes())


def save_audio(path: Path, audio: object, sample_rate: int) -> None:
    """保存单声道或 [channels, samples] 音频。"""
    import numpy as np
    import soundfile as sf

    array = np.asarray(audio, dtype=np.float32)
    if array.ndim == 1:
        array = array[:, None]
    elif array.ndim == 2:
        array = array.T
    sf.write(str(path), array, sample_rate, subtype="PCM_16")


def to_ogg(wav_path: Path, ogg_path: Path) -> None:
    import shutil
    import subprocess

    if not shutil.which("ffmpeg"):
        raise HTTPException(status_code=500, detail="未找到 ffmpeg，无法输出 ogg_opus")
    proc = subprocess.run(
        ["ffmpeg", "-y", "-i", str(wav_path), "-c:a", "libopus", str(ogg_path)],
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0 or not ogg_path.is_file():
        tail = proc.stderr.decode(errors="replace")[-400:]
        raise HTTPException(status_code=500, detail=f"转码 ogg_opus 失败: {tail}")
