"""TTS 路由。"""

from __future__ import annotations

from fastapi import APIRouter, Body, Depends, File, Form, UploadFile

from speech_service.api.deps import get_file_store, require_key
from speech_service.workflows import tts_workflow

router = APIRouter()


@router.post("/api/v1/tts/synthesize", dependencies=[Depends(require_key)])
def synthesize(
    text: str = Form(...),
    model: str | None = Form(None),
    language: str | None = Form(None),
    format: str | None = Form(None),
    prompt: UploadFile | None = File(None),
) -> dict[str, object]:
    return tts_workflow.synthesize_v1(
        text=text,
        model=model,
        language=language,
        format=format,
        prompt=prompt,
    )


@router.post("/api/v2/tts/synthesize", dependencies=[Depends(require_key)])
def synthesize_v2(body: dict = Body(...)) -> dict[str, object]:
    return tts_workflow.synthesize_v2(body, get_file_store())
