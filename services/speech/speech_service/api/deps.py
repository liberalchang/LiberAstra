"""鉴权、FileStore 单例与错误映射。"""

from __future__ import annotations

import os

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from speech_service.adapters.file_store import FileStore, FileStoreError

_bearer = HTTPBearer(auto_error=False)
_FILE_STORE: FileStore | None = None


def require_key(credentials: HTTPAuthorizationCredentials | None = Depends(_bearer)) -> None:
    expected = os.getenv("LIBER_SPEECH_API_KEY", "").strip()
    if not expected:
        return
    token = credentials.credentials if credentials else ""
    if token != expected:
        raise HTTPException(status_code=401, detail="API Key 无效")


def get_file_store() -> FileStore:
    global _FILE_STORE
    if _FILE_STORE is None:
        _FILE_STORE = FileStore()
    return _FILE_STORE


def reset_file_store() -> None:
    """测试用：清空 FileStore 单例。"""
    global _FILE_STORE
    _FILE_STORE = None


def file_http_error(exc: FileStoreError) -> HTTPException:
    return HTTPException(
        status_code=exc.status_code,
        detail={"code": exc.code, "message": exc.message},
    )
