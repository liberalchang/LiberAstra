"""Seed-VC V1 适配、DAC 占位桩与 third_party 桥接。"""

from __future__ import annotations

import importlib.util
import os
import sys
import types
from pathlib import Path
from typing import Any

from speech_service.config import seed_vc_source_dir

_SEEDVC_SR = 22050


def _models_root() -> Path:
    return Path(os.getenv("HF_HOME", "/models"))


def _model_dir(env_name: str, default_name: str) -> Path:
    raw = os.getenv(env_name, "").strip()
    return Path(raw) if raw else _models_root() / default_name


def _seedvc_dirs() -> dict[str, Path]:
    return {
        "model": _model_dir("LIBER_SPEECH_SEEDVC_DIR", "Seed-VC"),
        "whisper": _model_dir("LIBER_SPEECH_WHISPER_SMALL_DIR", "whisper-small"),
        "campplus": _model_dir("LIBER_SPEECH_CAMPPLUS_DIR", "campplus"),
        "bigvgan": _model_dir("LIBER_SPEECH_BIGVGAN_DIR", "bigvgan_v2_22khz_80band_256x"),
    }
def _install_dac_stub() -> None:
    """Seed-VC 的 length_regulator 在 import 时引用 dac；当前配置不会实例化它。"""
    import importlib.machinery

    if "dac.nn.quantize" in sys.modules:
        return
    try:
        if importlib.util.find_spec("dac") is not None:
            return
    except (ImportError, ValueError):
        pass

    dac = types.ModuleType("dac")
    dac.__path__ = []  # type: ignore[attr-defined]
    dac.__spec__ = importlib.machinery.ModuleSpec("dac", loader=None, is_package=True)
    dac_nn = types.ModuleType("dac.nn")
    dac_nn.__path__ = []  # type: ignore[attr-defined]
    dac_nn.__spec__ = importlib.machinery.ModuleSpec("dac.nn", loader=None, is_package=True)
    quantize = types.ModuleType("dac.nn.quantize")
    quantize.__spec__ = importlib.machinery.ModuleSpec("dac.nn.quantize", loader=None)

    class VectorQuantize:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            raise RuntimeError("dac 未安装；当前 VC 模型不需要 vector_quantize")

    quantize.VectorQuantize = VectorQuantize  # type: ignore[attr-defined]
    dac.nn = dac_nn  # type: ignore[attr-defined]
    dac_nn.quantize = quantize  # type: ignore[attr-defined]
    sys.modules["dac"] = dac
    sys.modules["dac.nn"] = dac_nn
    sys.modules["dac.nn.quantize"] = quantize


def _seedvc_source_dir() -> Path:
    return seed_vc_source_dir()


def _ensure_seedvc_compat() -> Path:
    root = _seedvc_source_dir()
    if not root.is_dir():
        raise FileNotFoundError(f"缺少 Seed-VC 源码: {root}")
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    _install_dac_stub()
    return root
def _load_seedvc_models(device: str) -> dict[str, Any]:
    _ensure_seedvc_compat()
    import torch
    import yaml
    from modules.audio import mel_spectrogram
    from modules.bigvgan import bigvgan
    from modules.campplus.DTDNN import CAMPPlus
    from modules.commons import build_model, load_checkpoint, recursive_munch
    from transformers import AutoFeatureExtractor, WhisperModel

    dirs = _seedvc_dirs()
    model_dir = dirs["model"]
    whisper_dir = dirs["whisper"]
    campplus_dir = dirs["campplus"]
    bigvgan_dir = dirs["bigvgan"]
    checkpoint = model_dir / "DiT_seed_v2_uvit_whisper_small_wavenet_bigvgan_pruned.pth"
    config_path = model_dir / "config_dit_mel_seed_uvit_whisper_small_wavenet.yml"
    campplus_path = campplus_dir / "campplus_cn_common.bin"
    required = (
        checkpoint,
        config_path,
        campplus_path,
        whisper_dir / "model.safetensors",
        bigvgan_dir / "config.json",
        bigvgan_dir / "bigvgan_generator.pt",
    )
    missing = [str(path) for path in required if not path.is_file()]
    if missing:
        raise FileNotFoundError("缺少 Seed-VC 权重: " + ", ".join(missing))

    config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    params = recursive_munch(config["model_params"])
    params.dit_type = "DiT"
    params.speech_tokenizer.name = str(whisper_dir)
    params.style_encoder.campplus_path = str(campplus_path)
    params.vocoder.name = str(bigvgan_dir)
    model = build_model(params, stage="DiT")
    hop_length = int(config["preprocess_params"]["spect_params"]["hop_length"])
    sr = int(config["preprocess_params"]["sr"])
    model, _, _, _ = load_checkpoint(
        model,
        None,
        str(checkpoint),
        load_only_params=True,
        ignore_modules=[],
        is_distributed=False,
    )
    for key in model:
        model[key].eval()
        model[key].to(device)
    model.cfm.estimator.setup_caches(max_batch_size=1, max_seq_length=8192)

    dtype = torch.float16 if device.startswith("cuda") else torch.float32
    whisper_model = WhisperModel.from_pretrained(str(whisper_dir), torch_dtype=dtype).to(device)
    del whisper_model.decoder
    feature_extractor = AutoFeatureExtractor.from_pretrained(str(whisper_dir))
    mask_features = getattr(whisper_model, "_mask_input_features", None)

    def semantic_fn(waves_16k: Any) -> Any:
        inputs = feature_extractor(
            [waves_16k.squeeze(0).cpu().numpy()],
            return_tensors="pt",
            return_attention_mask=True,
            sampling_rate=16000,
        )
        features = inputs.input_features
        if mask_features is not None:
            features = mask_features(features, attention_mask=inputs.attention_mask)
        features = features.to(
            device=whisper_model.encoder.device,
            dtype=whisper_model.encoder.dtype,
        )
        with torch.no_grad():
            outputs = whisper_model.encoder(
                features,
                head_mask=None,
                output_attentions=False,
                output_hidden_states=False,
                return_dict=True,
            )
        hidden = outputs.last_hidden_state.to(torch.float32)
        return hidden[:, : waves_16k.size(-1) // 320 + 1]

    campplus_model = CAMPPlus(feat_dim=80, embedding_size=192)
    campplus_model.load_state_dict(torch.load(str(campplus_path), map_location="cpu"))
    campplus_model.eval().to(device)

    bigvgan_model = bigvgan.BigVGAN(
        bigvgan.load_hparams_from_json(str(bigvgan_dir / "config.json")),
        use_cuda_kernel=False,
    )
    generator_state = torch.load(str(bigvgan_dir / "bigvgan_generator.pt"), map_location="cpu")
    try:
        bigvgan_model.load_state_dict(generator_state["generator"])
    except RuntimeError:
        bigvgan_model.remove_weight_norm()
        bigvgan_model.load_state_dict(generator_state["generator"])
    bigvgan_model.remove_weight_norm()
    bigvgan_model = bigvgan_model.eval().to(device)

    spect = config["preprocess_params"]["spect_params"]
    mel_fn_args = {
        "n_fft": int(spect["n_fft"]),
        "win_size": int(spect["win_length"]),
        "hop_size": int(spect["hop_length"]),
        "num_mels": int(spect["n_mels"]),
        "sampling_rate": sr,
        "fmin": float(spect.get("fmin", 0) or 0),
        "fmax": None if str(spect.get("fmax", "None")) == "None" else 8000,
        "center": False,
    }

    def to_mel(wave: Any) -> Any:
        return mel_spectrogram(wave, **mel_fn_args)

    return {
        "model": model,
        "semantic_fn": semantic_fn,
        "vocoder_fn": bigvgan_model,
        "campplus_model": campplus_model,
        "to_mel": to_mel,
        "sr": sr,
        "hop_length": hop_length,
    }
def _seedvc_convert(
    window_path: Path,
    prompt: str,
    models: dict[str, Any],
    *,
    diffusion_steps: int = 10,
    inference_cfg_rate: float = 0.7,
    n_quantizers: int = 3,
    temperature: float = 1.0,
    length_adjust: float = 1.0,
    overlap_frame_len: int = 16,
) -> tuple[Any, int]:
    import librosa
    import numpy as np
    import torch
    import torchaudio

    device = models["device"]
    sr = int(models["sr"])
    hop_length = int(models["hop_length"])
    if not hasattr(torch, "autocast"):
        pass

    source_audio = librosa.load(str(window_path), sr=sr)[0]
    ref_audio = librosa.load(prompt, sr=sr)[0]
    if not len(source_audio):
        raise ValueError("源音频为空")
    if not len(ref_audio):
        raise ValueError("参考音频为空")

    source = torch.tensor(source_audio).unsqueeze(0).float().to(device)
    reference = torch.tensor(ref_audio[: sr * 25]).unsqueeze(0).float().to(device)
    source_16k = torchaudio.functional.resample(source, sr, 16000)
    reference_16k = torchaudio.functional.resample(reference, sr, 16000)
    semantic_fn = models["semantic_fn"]
    s_alt = semantic_fn(source_16k)
    s_ori = semantic_fn(reference_16k)

    mel_fn = models["to_mel"]
    mel = mel_fn(source.float())
    mel2 = mel_fn(reference.float())
    target_lengths = torch.LongTensor(
        [max(1, int(mel.size(2) * length_adjust))]
    ).to(mel.device)
    target2_lengths = torch.LongTensor([mel2.size(2)]).to(mel2.device)

    feat2 = torchaudio.compliance.kaldi.fbank(
        reference_16k,
        num_mel_bins=80,
        dither=0,
        sample_frequency=16000,
    )
    feat2 = feat2 - feat2.mean(dim=0, keepdim=True)
    feat2 = feat2.to(device)
    style2 = models["campplus_model"](feat2.unsqueeze(0))

    model = models["model"]
    cond, _, _, _, _ = model.length_regulator(
        s_alt, ylens=target_lengths, n_quantizers=n_quantizers, f0=None
    )
    prompt_condition, _, _, _, _ = model.length_regulator(
        s_ori, ylens=target2_lengths, n_quantizers=n_quantizers, f0=None
    )

    max_context_window = sr // hop_length * 30
    overlap_wave_len = overlap_frame_len * hop_length
    max_source_window = max_context_window - mel2.size(2)
    if max_source_window <= 0:
        raise ValueError("参考音频过长，Seed-VC 没有可用上下文窗口")

    processed_frames = 0
    generated: list[Any] = []
    previous = None
    vocoder = models["vocoder_fn"]
    while processed_frames < cond.size(1):
        chunk_cond = cond[:, processed_frames : processed_frames + max_source_window]
        is_last = processed_frames + max_source_window >= cond.size(1)
        cat_condition = torch.cat([prompt_condition, chunk_cond], dim=1)
        with torch.autocast(
            device_type=device,
            dtype=torch.float16,
            enabled=device.startswith("cuda"),
        ):
            vc_target = model.cfm.inference(
                cat_condition,
                torch.LongTensor([cat_condition.size(1)]).to(mel2.device),
                mel2,
                style2,
                None,
                diffusion_steps,
                temperature=temperature,
                inference_cfg_rate=inference_cfg_rate,
            )
            vc_target = vc_target[:, :, mel2.size(-1):]
        with torch.no_grad():
            vc_wave = vocoder(vc_target.float()).squeeze()
        vc_wave = vc_wave[None, :]
        if processed_frames == 0:
            if is_last:
                generated.append(vc_wave[0].cpu().numpy())
                break
            generated.append(vc_wave[0, :-overlap_wave_len].cpu().numpy())
            previous = vc_wave[0, -overlap_wave_len:]
            processed_frames += vc_target.size(2) - overlap_frame_len
        elif is_last:
            generated.append(
                _crossfade(previous.cpu().numpy(), vc_wave[0].cpu().numpy(), overlap_wave_len)
            )
            processed_frames += vc_target.size(2) - overlap_frame_len
            break
        else:
            generated.append(
                _crossfade(
                    previous.cpu().numpy(),
                    vc_wave[0, :-overlap_wave_len].cpu().numpy(),
                    overlap_wave_len,
                )
            )
            previous = vc_wave[0, -overlap_wave_len:]
            processed_frames += vc_target.size(2) - overlap_frame_len

    if not generated:
        raise ValueError("Seed-VC 没有生成音频")
    audio = np.concatenate([item.reshape(-1) for item in generated]).astype(np.float32)
    return audio, sr
