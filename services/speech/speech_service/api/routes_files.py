"""文件上传与结果下载。"""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse

from speech_service.adapters.file_store import FileStoreError
from speech_service.api.deps import file_http_error, get_file_store, require_key
from speech_service.config import results_dir

router = APIRouter()
_ALLOWED_AUDIO = {".wav", ".ogg", ".mp3"}


@router.post("/api/v2/files", dependencies=[Depends(require_key)])
def upload_file(file: UploadFile | None = File(None)) -> dict[str, object]:
    if file is None or not file.filename:
        raise HTTPException(
            status_code=400,
            detail={"code": "missing_parameter", "message": "必须上传文件"},
        )
    try:
        record = get_file_store().save(file.file, file.filename)
    except FileStoreError as exc:
        raise file_http_error(exc) from exc
    return record.public()


@router.delete("/api/v2/files/{file_id}", dependencies=[Depends(require_key)])
def delete_file(file_id: str) -> dict[str, object]:
    try:
        removed = get_file_store().delete(file_id)
    except FileStoreError as exc:
        raise file_http_error(exc) from exc
    if not removed:
        raise HTTPException(
            status_code=404,
            detail={"code": "file_not_found", "message": "文件不存在"},
        )
    return {"ok": True}


@router.get("/api/v1/results/{filename}", dependencies=[Depends(require_key)])
def download_result(filename: str) -> FileResponse:
    if filename != Path(filename).name or Path(filename).suffix.lower() not in _ALLOWED_AUDIO:
        raise HTTPException(status_code=400, detail="非法文件名")
    path = results_dir() / filename
    if not path.is_file():
        raise HTTPException(status_code=404, detail="文件不存在")
    return FileResponse(path)
