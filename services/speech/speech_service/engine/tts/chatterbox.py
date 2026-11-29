"""Chatterbox TTS 适配：11 包拼装与 synthesize。"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

from speech_service.engine import runtime
from speech_service.engine.catalog import (
    _SPECS,
    _BASE_FILES,
    _BASE_REPO,
    resolve_model,
)
from speech_service.engine.runtime import (
    _drop_asr,
    _drop_tts,
    _lock,
    resolve_device,
)

def _place(src: Path, dest: Path) -> None:
    """把缓存文件放进组装目录。优先硬链接，失败再复制。不改 Hugging Face 缓存本身。"""
    if dest.exists() or dest.is_symlink():
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.link(src, dest)
    except OSError:
        shutil.copy2(src, dest)


def _assemble_pack(spec: dict, model_id: str) -> Path:
    """单语言包：底座来自 ResembleAI/chatterbox，权重来自语言包仓库。"""
    from huggingface_hub import hf_hub_download

    root = Path(os.environ.get("HF_HOME", ".")) / "liber-speech-packs" / model_id
    root.mkdir(parents=True, exist_ok=True)
    for name in _BASE_FILES:
        src = Path(hf_hub_download(repo_id=_BASE_REPO, filename=name))
        _place(src, root / name)
    t3_name = spec["t3"]
    _place(Path(hf_hub_download(repo_id=spec["repo"], filename=t3_name)), root / t3_name)
    s3gen = Path(hf_hub_download(repo_id=spec["repo"], filename="s3gen_v3.pt"))
    _place(s3gen, root / "s3gen_v3.pt")
    _place(s3gen, root / "s3gen.pt")
    return root


def _build_tts(model_id: str, device: str):
    spec = _SPECS[model_id]
    kind = spec["kind"]
    if kind == "mtl":
        from chatterbox.mtl_tts import ChatterboxMultilingualTTS

        return ChatterboxMultilingualTTS.from_pretrained(device, t3_model=spec["t3"])
    if kind == "turbo":
        from chatterbox.tts_turbo import ChatterboxTurboTTS

        return ChatterboxTurboTTS.from_pretrained(device, nano=spec["nano"])
    if kind == "standard":
        from chatterbox.tts import ChatterboxTTS

        return ChatterboxTTS.from_pretrained(device)
    from chatterbox.mtl_tts import ChatterboxMultilingualTTS

    ckpt = _assemble_pack(spec, model_id)
    return ChatterboxMultilingualTTS.from_local(str(ckpt), device, t3_model=spec["t3"])


def _load_tts(model_id: str):
    """调用方已持有 _lock。同一时间只留一个引擎。"""
    if runtime._tts is not None and runtime._tts_id == model_id:
        return runtime._tts
    _drop_tts()
    runtime._tts = _build_tts(model_id, resolve_device())
    runtime._tts_id = model_id
    return runtime._tts


def _language_code(language: str | None) -> str:
    return (language or "").strip().split("-")[0].lower()


def _checked_language(spec: dict, language: str | None) -> str | None:
    """按模型包决定要不要传 language_id。不匹配则报错。"""
    code = _language_code(language)
    allowed = spec["languages"]
    kind = spec["kind"]
    if kind == "mtl":
        if code not in allowed:
            raise ValueError(f"语言 {language or '（空）'} 不在该模型支持的 23 种语言内")
        return code
    fixed = allowed[0]
    if code and code != fixed:
        raise ValueError(f"该模型只支持 {fixed}")
    if kind == "pack":
        return fixed
    return None


def synthesize(
    text: str,
    *,
    model: str,
    language: str | None,
    audio_prompt: str | None,
    exaggeration: float | None = None,
    cfg_weight: float | None = None,
    temperature: float | None = None,
    repetition_penalty: float | None = None,
    min_p: float | None = None,
    top_p: float | None = None,
    top_k: int | None = None,
    norm_loudness: bool | None = None,
) -> tuple[object, int]:
    """返回 (waveform tensor, sample_rate)。结束后释放 TTS 显存。"""
    model_id = resolve_model(model)
    spec = _SPECS[model_id]
    language_id = _checked_language(spec, language)
    with _lock:
        _drop_asr()
        try:
            tts = _load_tts(model_id)
            kwargs: dict = {"audio_prompt_path": audio_prompt}
            if language_id:
                kwargs["language_id"] = language_id
            if spec["kind"] == "turbo":
                for name, value in (
                    ("exaggeration", exaggeration),
                    ("cfg_weight", cfg_weight),
                    ("min_p", min_p),
                ):
                    if value is not None:
                        raise ValueError(f"模型 {model_id} 不支持 {name}")
                for name, value in (
                    ("temperature", temperature),
                    ("repetition_penalty", repetition_penalty),
                    ("top_p", top_p),
                    ("top_k", top_k),
                    ("norm_loudness", norm_loudness),
                ):
                    if value is not None:
                        kwargs[name] = value
            else:
                for name, value in (
                    ("top_k", top_k),
                    ("norm_loudness", norm_loudness),
                ):
                    if value is not None:
                        raise ValueError(f"模型 {model_id} 不支持 {name}")
                for name, value in (
                    ("exaggeration", exaggeration),
                    ("cfg_weight", cfg_weight),
                    ("temperature", temperature),
                    ("repetition_penalty", repetition_penalty),
                    ("min_p", min_p),
                    ("top_p", top_p),
                ):
                    if value is not None:
                        kwargs[name] = value
            try:
                wav = tts.generate(text, **kwargs)
            except AssertionError as exc:
                message = str(exc)
                if "5 seconds" in message:
                    raise ValueError("Turbo / Nano 的参考音频需要长于 5 秒") from exc
                raise ValueError(message) from exc
            sample_rate = int(tts.sr)
            if hasattr(wav, "detach"):
                wav = wav.detach().cpu().clone()
            return wav, sample_rate
        finally:
            _drop_tts()
