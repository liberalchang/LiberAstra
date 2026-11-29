"""TTS / ASR / 配置模型目录。"""

from __future__ import annotations

import os
from pathlib import Path

# 23 种多语言 language_id，与主服务 LiberSpeech 保持一致。
LANGS_23: tuple[str, ...] = (
    "ar", "da", "de", "el", "en", "es", "fi", "fr", "he", "hi", "it", "ja", "ko",
    "ms", "nl", "no", "pl", "pt", "ru", "sv", "sw", "tr", "zh",
)

_BASE_REPO = "ResembleAI/chatterbox"
_BASE_FILES = (
    "ve.pt",
    "conds.pt",
    "grapheme_mtl_merged_expanded_v1.json",
    "Cangjie5_TC.json",
)

# 旧请求里的 multilingual 等同 Multilingual V2。
ALIASES = {"multilingual": "multilingual_v2"}

# id -> 加载方式。kind: mtl / turbo / standard / pack。
_SPECS: dict[str, dict] = {
    "multilingual_v3": {
        "label": "Chatterbox-Multilingual V3",
        "group": "multilingual",
        "languages": LANGS_23,
        "kind": "mtl",
        "t3": "v3",
    },
    "multilingual_v2": {
        "label": "Chatterbox-Multilingual V2",
        "group": "multilingual",
        "languages": LANGS_23,
        "kind": "mtl",
        "t3": "v2",
    },
    "turbo": {
        "label": "Chatterbox-Turbo",
        "group": "english",
        "languages": ("en",),
        "kind": "turbo",
        "nano": False,
    },
    "nano": {
        "label": "Chatterbox-Nano",
        "group": "english",
        "languages": ("en",),
        "kind": "turbo",
        "nano": True,
    },
    "standard": {
        "label": "Chatterbox",
        "group": "english",
        "languages": ("en",),
        "kind": "standard",
    },
    "zh-cmn": {
        "label": "Chinese (zh-CMN)",
        "group": "pack",
        "languages": ("zh",),
        "kind": "pack",
        "repo": "ResembleAI/Chatterbox-Multilingual-zh-cmn",
        "t3": "t3_zh_cmn.safetensors",
    },
    "es-mx": {
        "label": "Latam Spanish",
        "group": "pack",
        "languages": ("es",),
        "kind": "pack",
        "repo": "ResembleAI/Chatterbox-Multilingual-es-mx-latam",
        "t3": "t3_es_mx_latam.safetensors",
    },
    "pt-br": {
        "label": "Brazilian Portuguese",
        "group": "pack",
        "languages": ("pt",),
        "kind": "pack",
        "repo": "ResembleAI/Chatterbox-Multilingual-pt-br",
        "t3": "t3_pt_br.safetensors",
    },
    "es-es": {
        "label": "Spain Spanish",
        "group": "pack",
        "languages": ("es",),
        "kind": "pack",
        "repo": "ResembleAI/Chatterbox-Multilingual-es-es",
        "t3": "t3_es_es.safetensors",
    },
    "pt-pt": {
        "label": "Portugal Portuguese",
        "group": "pack",
        "languages": ("pt",),
        "kind": "pack",
        "repo": "ResembleAI/Chatterbox-Multilingual-pt-pt",
        "t3": "t3_pt_pt.safetensors",
    },
    "hi": {
        "label": "Hindi",
        "group": "pack",
        "languages": ("hi",),
        "kind": "pack",
        "repo": "ResembleAI/Chatterbox-Multilingual-hi",
        "t3": "t3_hi.safetensors",
    },
}

def resolve_model(model: str) -> str:
    """把别名解析成目录里的 id。未知 id 抛出 ValueError。"""
    key = ALIASES.get((model or "").strip(), (model or "").strip())
    if key not in _SPECS:
        raise ValueError(f"未知模型 {model}")
    return key


def default_tts_model() -> str:
    """服务环境变量里的默认 TTS。别名会展开；未知值原样返回，合成时再报错。"""
    raw = os.getenv("LIBER_SPEECH_TTS_MODEL", "multilingual_v3").strip() or "multilingual_v3"
    return ALIASES.get(raw, raw)


def tts_catalog() -> list[dict]:
    """供设置页使用的模型包列表。"""
    return [
        {
            "id": model_id,
            "label": spec["label"],
            "group": spec["group"],
            "languages": list(spec["languages"]),
        }
        for model_id, spec in _SPECS.items()
    ]


# 对外模型 id。别名在请求里展开，空值回退到 LIBER_SPEECH_ASR_MODEL。
_ASR_CANONICAL = ("large-v3", "large-v3-turbo", "qwen3-asr-1.7b")
_ASR_ALIASES = {
    "turbo": "large-v3-turbo",
    "faster-whisper-large-v3": "large-v3",
    "faster-whisper-large-v3-turbo": "large-v3-turbo",
    "systran/faster-whisper-large-v3": "large-v3",
    "systran/faster-whisper-large-v3-turbo": "large-v3-turbo",
    # faster-whisper 官方把 large-v3-turbo 指到这个仓库，Systran 没有同名权重。
    "mobiuslabsgmbh/faster-whisper-large-v3-turbo": "large-v3-turbo",
    "qwen3-asr": "qwen3-asr-1.7b",
    "qwen/qwen3-asr-1.7b": "qwen3-asr-1.7b",
}
# ISO 语言代码 -> Qwen3-ASR 要求的英文语言名。
_QWEN_LANG = {
    "zh": "Chinese",
    "en": "English",
    "yue": "Cantonese",
    "ar": "Arabic",
    "de": "German",
    "fr": "French",
    "es": "Spanish",
    "pt": "Portuguese",
    "id": "Indonesian",
    "it": "Italian",
    "ko": "Korean",
    "ru": "Russian",
    "th": "Thai",
    "vi": "Vietnamese",
    "ja": "Japanese",
    "tr": "Turkish",
    "hi": "Hindi",
    "ms": "Malay",
    "nl": "Dutch",
    "sv": "Swedish",
    "da": "Danish",
    "fi": "Finnish",
    "pl": "Polish",
    "cs": "Czech",
    "fil": "Filipino",
    "tl": "Filipino",
    "fa": "Persian",
    "el": "Greek",
    "ro": "Romanian",
    "hu": "Hungarian",
    "mk": "Macedonian",
}
_QWEN_TO_ISO = {name.lower(): code for code, name in _QWEN_LANG.items()}
_CHUNK_BREAKS = set("。！？；，,.;!?、")


def asr_catalog() -> list[dict[str, str]]:
    """可选识别模型。空请求回退到环境变量。"""
    return [
        {"id": "large-v3", "label": "faster-whisper large-v3"},
        {"id": "large-v3-turbo", "label": "faster-whisper large-v3-turbo"},
        {"id": "qwen3-asr-1.7b", "label": "Qwen3-ASR-1.7B"},
    ]


def default_asr_model() -> str:
    """环境变量里的默认识别模型 id。本地目录会折回 large-v3 这类标准名。"""
    model_id = _canonical_asr_id(os.getenv("LIBER_SPEECH_ASR_MODEL", "large-v3"))
    if not _is_filesystem_model(model_id):
        return model_id
    name = Path(model_id).name
    if name.lower().startswith("qwen3-asr"):
        return "qwen3-asr-1.7b"
    name = name.removeprefix("faster-whisper-")
    return name if name in _ASR_CANONICAL else model_id


def resolve_asr_model(model: str | None) -> str:
    """未传入时用 LIBER_SPEECH_ASR_MODEL。返回标准 id 或本地目录。"""
    raw = (model or "").strip()
    if raw.lower() in {"", "default", "whisper", "whisper-1"}:
        raw = os.getenv("LIBER_SPEECH_ASR_MODEL", "large-v3").strip() or "large-v3"
    return _canonical_asr_id(raw)


def _canonical_asr_id(raw: str) -> str:
    text = (raw or "").strip()
    if not text or any(ch in text for ch in "\r\n"):
        raise ValueError("ASR 模型名无效")
    if _is_filesystem_model(text):
        path = Path(text)
        if (path / "model.bin").is_file() or (path / "config.json").is_file():
            return str(path)
        raise ValueError(
            "ASR 本地目录里需要有 model.bin（faster-whisper）或 config.json（Qwen3-ASR）。"
        )
    key = text.lower()
    if key.startswith("faster-whisper-"):
        key = _ASR_ALIASES.get(key, key[len("faster-whisper-") :])
    key = _ASR_ALIASES.get(key, key)
    if key not in _ASR_CANONICAL:
        raise ValueError(
            "ASR 模型只支持 large-v3、large-v3-turbo、qwen3-asr-1.7b，或对应的本地目录。"
        )
    return key


def _is_filesystem_model(name: str) -> bool:
    return name.startswith(("/", "\\")) or (len(name) > 2 and name[1] == ":")


def _asr_kind(model_id: str) -> str:
    path = Path(model_id)
    if path.is_dir():
        # faster-whisper 的目录里同时有 model.bin 和 config.json。有 model.bin 就走 CTranslate2。
        if (path / "model.bin").is_file():
            return "whisper"
        return "qwen"
    if model_id == "qwen3-asr-1.7b":
        return "qwen"
    return "whisper"



def configured_models() -> list[dict[str, str]]:
    """当前配置的 ASR / TTS 模型名。语言代码不是模型。"""
    asr = default_asr_model()
    tts = default_tts_model()
    label = _SPECS.get(tts, {}).get("label", tts)
    asr_label = asr if asr == "qwen3-asr-1.7b" else f"faster-whisper-{asr}"
    return [
        {"name": asr_label, "role": "ASR"},
        {"name": label, "role": "TTS"},
    ]
