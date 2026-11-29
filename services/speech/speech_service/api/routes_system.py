"""系统路由：health / models / help。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import PlainTextResponse

from speech_service import engine
from speech_service.api.deps import require_key
from speech_service.schemas import help_api

router = APIRouter()


@router.get("/api/v1/models")
def models() -> dict[str, object]:
    """当前 ASR / TTS，以及可选的 11 个 TTS 模型包。语言代码不是模型。"""
    return {
        "models": engine.configured_models(),
        "tts_models": engine.tts_catalog(),
        "asr_models": engine.asr_catalog(),
        "vc_models": engine.vc_catalog(),
        "default_tts_model": engine.default_tts_model(),
        "default_asr_model": engine.default_asr_model(),
        "default_vc_model": engine.default_vc_model(),
        "separate_available": engine.separate_available(),
    }


@router.get("/api/v1/health")
def health() -> dict[str, object]:
    from speech_service.api.app import APP_VERSION

    return {
        "status": "ok",
        "version": APP_VERSION,
        "asr_ready": engine.asr_ready(),
        "tts_ready": engine.tts_ready(),
    }


def _help_response(
    function: str | None,
    model: str | None,
    include: str | None,
    fmt: str,
):
    if fmt not in {"json", "markdown"}:
        raise HTTPException(
            status_code=400,
            detail={"code": "invalid_enum", "message": "format 只支持 json 或 markdown"},
        )
    try:
        payload = help_api.build_help(function, model, include)
    except ValueError as exc:
        message = str(exc)
        status = 404 if ("未知功能" in message or "不支持模型" in message) else 400
        code = "invalid_model" if model else "invalid_function"
        raise HTTPException(
            status_code=status,
            detail={"code": code, "message": message},
        ) from exc
    if fmt == "markdown":
        return PlainTextResponse(
            help_api.render_markdown(payload),
            media_type="text/markdown; charset=utf-8",
        )
    return payload


@router.get("/api/v2/models", dependencies=[Depends(require_key)])
def models_v2() -> dict[str, object]:
    return help_api.build_models()


@router.get("/api/v2/help", dependencies=[Depends(require_key)])
def help_all(
    function: str | None = Query(None),
    model: str | None = Query(None),
    include: str | None = Query(None),
    format: str = Query("json"),
):
    return _help_response(function, model, include, format)


@router.get("/api/v2/help/{function}", dependencies=[Depends(require_key)])
def help_function(
    function: str,
    include: str | None = Query(None),
    format: str = Query("json"),
):
    return _help_response(function, None, include, format)


@router.get("/api/v2/help/{function}/{model}", dependencies=[Depends(require_key)])
def help_model(
    function: str,
    model: str,
    include: str | None = Query(None),
    format: str = Query("json"),
):
    return _help_response(function, model, include, format)
