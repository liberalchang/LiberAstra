"""兼容入口 shim：保持 uvicorn server:app 与 LiberAstra 桌面端启动零改动。"""

from speech_service import engine
from speech_service.adapters import postprocess
from speech_service.adapters.audio_io import save_audio as _save_audio
from speech_service.adapters.audio_io import save_wav as _save_wav
from speech_service.api.app import app

__all__ = ["app", "engine", "postprocess", "_save_audio", "_save_wav"]
