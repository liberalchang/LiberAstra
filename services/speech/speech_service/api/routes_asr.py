"""ASR 路由。"""

from __future__ import annotations

from fastapi import APIRouter, Body, Depends, File, Form, UploadFile

from speech_service.api.deps import get_file_store, require_key
from speech_service.workflows import asr_workflow

router = APIRouter()


@router.post("/api/v1/asr/transcribe", dependencies=[Depends(require_key)])
def transcribe(
    file: UploadFile | None = File(None),
    language: str | None = Form(None),
    task: str | None = Form(None),
    model: str | None = Form(None),
) -> dict[str, object]:
    return asr_workflow.transcribe_v1(
        file=file,
        language=language,
        task=task,
        model=model,
    )


@router.post("/api/v2/asr/transcribe", dependencies=[Depends(require_key)])
def transcribe_v2(body: dict = Body(...)) -> object:
    return asr_workflow.transcribe_v2(body, get_file_store())
