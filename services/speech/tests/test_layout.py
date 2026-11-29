"""分层重构兼容性：入口 shim 与 PROJECT_ROOT / Seed-VC 路径。"""

from __future__ import annotations

from pathlib import Path

import server
from speech_service.config import PROJECT_ROOT, seed_vc_source_dir


def test_server_app_shim() -> None:
    assert server.app.title == "LiberAstra Speech"
    assert "/api/v1/health" in server.app.openapi()["paths"]


def test_project_root_resolves_seed_vc() -> None:
    assert PROJECT_ROOT == Path(__file__).resolve().parents[1]
    root = seed_vc_source_dir()
    assert root == PROJECT_ROOT / "third_party" / "seed_vc"
    assert root.is_dir()
    assert (root / "LICENSE").is_file()
