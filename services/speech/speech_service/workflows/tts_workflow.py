"""TTS 编排：参考音频切片 → 推理 → speed/loudnorm → 落盘。"""

from __future__ import annotations

import tempfile
import uuid
from pathlib import Path

from fastapi import HTTPException, UploadFile

from speech_service import engine
from speech_service.adapters import audio_io, postprocess
from speech_service.adapters.file_store import FileStore, FileStoreError
from speech_service.config import results_dir
from speech_service.schemas import validation


def synthesize_v1(
    *,
    text: str,
    model: str | None,
    language: str | None,
    format: str | None,
    prompt: UploadFile | None,
) -> dict[str, object]:
    fmt = (format or "wav").strip().lower()
    if fmt == "ogg":
        fmt = "ogg_opus"
    if fmt not in {"wav", "ogg_opus"}:
        raise HTTPException(status_code=400, detail="格式只支持 wav 或 ogg_opus")
    prompt_path: Path | None = None
    if prompt is not None and prompt.filename:
        suffix = Path(prompt.filename).suffix.lower()
        if suffix not in {".wav", ".mp3", ".ogg", ".flac"}:
            raise HTTPException(status_code=400, detail="参考音频只支持 wav、mp3、ogg、flac")
        prompt_path = results_dir() / f"prompt-{uuid.uuid4().hex}{suffix}"
        prompt_path.write_bytes(prompt.file.read())
    stem = uuid.uuid4().hex
    wav_path = results_dir() / f"{stem}.wav"
    out_name = wav_path.name
    try:
        wav, sample_rate = engine.synthesize(
            text,
            model=(model or engine.default_tts_model()),
            language=language,
            audio_prompt=str(prompt_path) if prompt_path else None,
        )
        audio_io.save_wav(wav_path, sample_rate, wav)
        if fmt == "ogg_opus":
            ogg_path = results_dir() / f"{stem}.ogg"
            audio_io.to_ogg(wav_path, ogg_path)
            wav_path.unlink(missing_ok=True)
            out_name = ogg_path.name
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ImportError as exc:
        raise HTTPException(status_code=503, detail=f"TTS 依赖未安装: {exc}") from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"TTS 合成失败: {exc}") from exc
    finally:
        if prompt_path is not None:
            prompt_path.unlink(missing_ok=True)
    return {
        "audio_url": f"/api/v1/results/{out_name}",
        "meta": {"format": fmt, "sample_rate": sample_rate},
    }


def synthesize_v2(body: dict, file_store: FileStore) -> dict[str, object]:
    try:
        checked = validation.validate(
            "tts",
            body.get("model"),
            body,
            default_model=engine.default_tts_model(),
        )
    except validation.ParamValidationError as exc:
        raise HTTPException(status_code=400, detail=exc.as_detail()) from exc

    prompt_path: Path | None = None
    temp_dir: tempfile.TemporaryDirectory | None = None
    try:
        prompt_file_id = checked.values.get("prompt_file_id")
        if prompt_file_id:
            prompt_path = file_store.resolve(str(prompt_file_id))
            start = float(checked.values.get("ref_start") or 0.0)
            duration = float(checked.values.get("ref_duration") or 0.0)
            if start > 0 or duration > 0:
                temp_dir = tempfile.TemporaryDirectory(prefix="liber-tts-ref-")
                suffix = prompt_path.suffix or ".wav"
                prompt_path = postprocess.slice_audio(
                    prompt_path,
                    Path(temp_dir.name) / f"ref{suffix}",
                    start,
                    duration if duration > 0 else None,
                )

        engine_kwargs = {
            key: checked.values[key]
            for key in (
                "exaggeration",
                "cfg_weight",
                "temperature",
                "repetition_penalty",
                "min_p",
                "top_p",
                "top_k",
                "norm_loudness",
            )
            if key in checked.values
        }
        wav, sample_rate = engine.synthesize(
            str(checked.values["text"]),
            model=checked.model,
            language=checked.values.get("language"),
            audio_prompt=str(prompt_path) if prompt_path else None,
            **engine_kwargs,
        )

        fmt = str(checked.values.get("format") or "wav")
        token = uuid.uuid4().hex
        wav_path = results_dir() / f"tts-{token}.wav"
        audio_io.save_wav(wav_path, sample_rate, wav)
        speed = float(checked.values.get("speed") or 1.0)
        if speed != 1.0:
            postprocess.apply_speed(wav_path, speed)
        if checked.values.get("normalize_loudness"):
            postprocess.apply_loudnorm(
                wav_path,
                float(checked.values.get("target_lufs") or -16.0),
            )
        if fmt == "ogg_opus":
            out_path = results_dir() / f"tts-{token}.ogg"
            audio_io.to_ogg(wav_path, out_path)
            wav_path.unlink(missing_ok=True)
        else:
            out_path = wav_path

        return {
            "audio_url": f"/api/v1/results/{out_path.name}",
            "meta": {
                "format": fmt,
                "sample_rate": sample_rate,
                "parameters": checked.values,
                "warnings": checked.warnings,
            },
        }
    except FileStoreError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        ) from exc
    except postprocess.PostProcessError as exc:
        raise HTTPException(
            status_code=500,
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
            detail={"code": "dependency_missing", "message": f"TTS 依赖未安装: {exc}"},
        ) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail={"code": "synthesis_failed", "message": f"语音合成失败: {exc}"},
        ) from exc
    finally:
        if temp_dir is not None:
            temp_dir.cleanup()
