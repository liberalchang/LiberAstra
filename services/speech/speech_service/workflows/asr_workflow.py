"""ASR 编排：文件解析 → 推理 → json/text/srt/vtt。"""

from __future__ import annotations

import uuid
from pathlib import Path

from fastapi import HTTPException, UploadFile
from fastapi.responses import PlainTextResponse

from speech_service import engine
from speech_service.adapters import subtitles
from speech_service.adapters.file_store import FileStore, FileStoreError
from speech_service.config import results_dir
from speech_service.schemas import validation


def transcribe_v1(
    *,
    file: UploadFile | None,
    language: str | None,
    task: str | None,
    model: str | None,
) -> dict[str, object]:
    if file is None or not file.filename:
        raise HTTPException(status_code=400, detail="必须上传音频文件")
    suffix = Path(file.filename).suffix.lower() or ".wav"
    tmp = results_dir() / f"in-{uuid.uuid4().hex}{suffix}"
    tmp.write_bytes(file.file.read())
    try:
        result = engine.transcribe(
            str(tmp),
            language=language or None,
            task=task or "transcribe",
            model=model,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ImportError as exc:
        raise HTTPException(status_code=503, detail=f"ASR 依赖未安装: {exc}") from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"ASR 转写失败: {exc}") from exc
    finally:
        tmp.unlink(missing_ok=True)
    return {
        "text": result["text"],
        "chunks": result["chunks"],
        "meta": {
            "language": result.get("language"),
            "task": task or "transcribe",
            "model": result.get("model"),
        },
    }


def transcribe_v2(body: dict, file_store: FileStore) -> object:
    try:
        checked = validation.validate(
            "asr",
            body.get("model"),
            body,
            default_model=engine.default_asr_model(),
        )
    except validation.ParamValidationError as exc:
        raise HTTPException(status_code=400, detail=exc.as_detail()) from exc

    try:
        path = file_store.resolve(str(checked.values["file_id"]))
        params = {
            key: value
            for key, value in checked.values.items()
            if key not in {"file_id", "model", "strict", "language", "task"}
        }
        result = engine.transcribe(
            str(path),
            language=checked.values.get("language"),
            task=str(checked.values.get("task") or "transcribe"),
            model=checked.model,
            **params,
        )
    except FileStoreError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "invalid_value", "message": str(exc)},
        ) from exc
    except ImportError as exc:
        raise HTTPException(
            status_code=503,
            detail={"code": "dependency_missing", "message": f"ASR 依赖未安装: {exc}"},
        ) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail={"code": "transcription_failed", "message": f"语音识别失败: {exc}"},
        ) from exc

    fmt = str(checked.values.get("response_format") or "json")
    if fmt == "text":
        return PlainTextResponse(
            str(result.get("text") or ""),
            media_type="text/plain; charset=utf-8",
        )
    if fmt == "srt":
        return PlainTextResponse(
            subtitles.to_srt(result.get("chunks") or []),
            media_type="application/x-subrip",
        )
    if fmt == "vtt":
        return PlainTextResponse(
            subtitles.to_vtt(result.get("chunks") or []),
            media_type="text/vtt",
        )
    return {
        "text": result.get("text", ""),
        "chunks": result.get("chunks", []),
        "words": result.get("words", []),
        "language": result.get("language"),
        "model": result.get("model"),
        "language_probability": result.get("language_probability"),
        "duration": result.get("duration"),
        "duration_after_vad": result.get("duration_after_vad"),
        "meta": {
            "parameters": checked.values,
            "warnings": checked.warnings,
        },
    }
