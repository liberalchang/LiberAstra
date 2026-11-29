"""环境变量、PROJECT_ROOT 与路径集中管理。"""

from __future__ import annotations

import os
from pathlib import Path

# speech_service/config.py -> parents[1] == 服务根目录（含 third_party）
PROJECT_ROOT = Path(__file__).resolve().parents[1]


def env(name: str, default: str = "") -> str:
    return os.getenv(name, default)


def results_dir() -> Path:
    path = Path(os.getenv("LIBER_SPEECH_RESULTS_DIR", "results"))
    path.mkdir(parents=True, exist_ok=True)
    return path


def models_root() -> Path:
    return Path(os.getenv("HF_HOME", "/models"))


def seed_vc_source_dir() -> Path:
    return PROJECT_ROOT / "third_party" / "seed_vc"
