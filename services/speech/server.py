"""兼容入口 shim：保持 uvicorn server:app 与 LiberAstra 桌面端启动零改动。"""

from speech_service.api.app import app

__all__ = ["app"]
