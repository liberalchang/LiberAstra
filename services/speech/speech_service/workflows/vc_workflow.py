"""VC 编排：denoise → convert / separate → resample/loudnorm。"""

from __future__ import annotations

import json
import shutil
import tempfile
import uuid
from pathlib import Path

from fastapi import HTTPException, UploadFile

from speech_service import engine
from speech_service.adapters import audio_io, postprocess
from speech_service.adapters.file_store import FileStore, FileStoreError
from speech_service.config import results_dir
from speech_service.schemas import validation

_ALLOWED_INPUT = {".wav", ".mp3", ".ogg", ".flac", ".m4a"}


def _parse_segments(raw: str | None) -> list[dict[str, float]] | None:
    if raw is None or not raw.strip():
        return None
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail="segments 必须是 JSON 数组") from exc
    if not isinstance(data, list):
        raise HTTPException(status_code=400, detail="segments 必须是 JSON 数组")
    return [item for item in data if isinstance(item, dict)]


def convert_v1(
    *,
    file: UploadFile | None,
    prompt: UploadFile | None,
    model: str | None,
    segments: str | None,
) -> dict[str, object]:
    if file is None or not file.filename:
        raise HTTPException(status_code=400, detail="必须上传音频文件")
    if prompt is None or not prompt.filename:
        raise HTTPException(status_code=400, detail="必须上传参考音频")
    suffix = Path(file.filename).suffix.lower()
    prompt_suffix = Path(prompt.filename).suffix.lower()
    if suffix not in _ALLOWED_INPUT:
        raise HTTPException(status_code=400, detail="换音素材只支持 wav、mp3、ogg、flac、m4a")
    if prompt_suffix not in _ALLOWED_INPUT:
        raise HTTPException(status_code=400, detail="参考音频只支持 wav、mp3、ogg、flac、m4a")

    token = uuid.uuid4().hex
    source_path = results_dir() / f"vc-in-{token}{suffix}"
    prompt_path = results_dir() / f"vc-ref-{token}{prompt_suffix}"
    out_path = results_dir() / f"vc-out-{token}.wav"
    source_path.write_bytes(file.file.read())
    prompt_path.write_bytes(prompt.file.read())
    try:
        audio, sample_rate = engine.convert(
            str(source_path),
            model=model,
            prompt=str(prompt_path),
            segments=_parse_segments(segments),
        )
        audio_io.save_audio(out_path, audio, sample_rate)
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ImportError as exc:
        raise HTTPException(status_code=503, detail=f"VC 依赖未安装: {exc}") from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"换音失败: {exc}") from exc
    finally:
        source_path.unlink(missing_ok=True)
        prompt_path.unlink(missing_ok=True)
    return {
        "audio_url": f"/api/v1/results/{out_path.name}",
        "meta": {"format": "wav", "sample_rate": sample_rate},
    }


def separate_v1(*, file: UploadFile | None) -> dict[str, object]:
    if file is None or not file.filename:
        raise HTTPException(status_code=400, detail="必须上传音频文件")
    suffix = Path(file.filename).suffix.lower()
    if suffix not in _ALLOWED_INPUT:
        raise HTTPException(status_code=400, detail="分离只支持 wav、mp3、ogg、flac、m4a")
    token = uuid.uuid4().hex
    source_path = results_dir() / f"sep-in-{token}{suffix}"
    vocals_path = results_dir() / f"sep-vocals-{token}.wav"
    accompaniment_path = results_dir() / f"sep-accompaniment-{token}.wav"
    source_path.write_bytes(file.file.read())
    try:
        vocals, accompaniment, sample_rate = engine.separate(str(source_path))
        audio_io.save_audio(vocals_path, vocals, sample_rate)
        audio_io.save_audio(accompaniment_path, accompaniment, sample_rate)
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ImportError as exc:
        raise HTTPException(status_code=503, detail=f"Demucs 依赖未安装: {exc}") from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"背景音分离失败: {exc}") from exc
    finally:
        source_path.unlink(missing_ok=True)
    return {
        "vocals_url": f"/api/v1/results/{vocals_path.name}",
        "accompaniment_url": f"/api/v1/results/{accompaniment_path.name}",
        "meta": {"format": "wav", "sample_rate": sample_rate},
    }


def convert_v2(body: dict, file_store: FileStore) -> dict[str, object]:
    try:
        checked = validation.validate(
            "vc",
            body.get("model"),
            body,
            default_model=engine.default_vc_model(),
        )
    except validation.ParamValidationError as exc:
        raise HTTPException(status_code=400, detail=exc.as_detail()) from exc

    temp_dir: tempfile.TemporaryDirectory | None = None
    try:
        source = file_store.resolve(str(checked.values["file_id"]))
        prompt = file_store.resolve(str(checked.values["prompt_file_id"]))
        if checked.values.get("denoise"):
            temp_dir = tempfile.TemporaryDirectory(prefix="liber-vc-source-")
            denoised = Path(temp_dir.name) / f"source{source.suffix or '.wav'}"
            shutil.copy2(source, denoised)
            postprocess.apply_denoise(denoised)
            source = denoised

        params = {
            key: value
            for key, value in checked.values.items()
            if key
            not in {
                "file_id",
                "prompt_file_id",
                "model",
                "strict",
                "segments",
                "normalize_loudness",
                "target_lufs",
                "denoise",
                "output_sample_rate",
            }
        }
        audio, sample_rate = engine.convert(
            str(source),
            model=checked.model,
            prompt=str(prompt),
            segments=checked.values.get("segments"),
            **params,
        )

        token = uuid.uuid4().hex
        out_path = results_dir() / f"vc-{token}.wav"
        audio_io.save_audio(out_path, audio, sample_rate)
        target_rate = int(checked.values.get("output_sample_rate") or 0)
        if target_rate:
            postprocess.apply_resample(out_path, target_rate)
            sample_rate = target_rate
        if checked.values.get("normalize_loudness"):
            postprocess.apply_loudnorm(
                out_path,
                float(checked.values.get("target_lufs") or -16.0),
            )
        return {
            "audio_url": f"/api/v1/results/{out_path.name}",
            "meta": {
                "format": "wav",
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
            detail={"code": "dependency_missing", "message": f"VC 依赖未安装: {exc}"},
        ) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail={"code": "conversion_failed", "message": f"换音失败: {exc}"},
        ) from exc
    finally:
        if temp_dir is not None:
            temp_dir.cleanup()
