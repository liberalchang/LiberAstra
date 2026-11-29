"""VC 协议层路由。"""

from __future__ import annotations

from fastapi import APIRouter, Body, Depends, File, Form, UploadFile

from speech_service.api.deps import get_file_store, require_key
from speech_service.workflows import vc_workflow

router = APIRouter()


@router.post("/api/v1/vc/convert", dependencies=[Depends(require_key)])
def convert_voice(
    file: UploadFile | None = File(None),
    prompt: UploadFile | None = File(None),
    model: str | None = Form(None),
    segments: str | None = Form(None),
) -> dict[str, object]:
    return vc_workflow.convert_v1(
        file=file,
        prompt=prompt,
        model=model,
        segments=segments,
    )


@router.post("/api/v1/audio/separate", dependencies=[Depends(require_key)])
def separate_audio(file: UploadFile | None = File(None)) -> dict[str, object]:
    return vc_workflow.separate_v1(file=file)


@router.post("/api/v2/vc/convert", dependencies=[Depends(require_key)])
def convert_v2(body: dict = Body(...)) -> dict[str, object]:
    return vc_workflow.convert_v2(body, get_file_store())
