"""FastAPI 应用实例与路由注册。"""

from __future__ import annotations

from fastapi import FastAPI

from speech_service.api import (
    routes_asr,
    routes_files,
    routes_system,
    routes_tts,
    routes_vc,
)

APP_VERSION = "1.1.0"

app = FastAPI(title="LiberAstra Speech", version=APP_VERSION)
app.include_router(routes_system.router)
app.include_router(routes_files.router)
app.include_router(routes_tts.router)
app.include_router(routes_asr.router)
app.include_router(routes_vc.router)
