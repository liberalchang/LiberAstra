"""VC 独立引擎子层（含音频分离）。"""

from speech_service.engine.vc.demucs_separator import separate, separate_available
from speech_service.engine.vc.pipeline import (
    convert,
    default_vc_model,
    resolve_vc_model,
    vc_catalog,
    _normalize_segments,
    _pad_segments,
    _plan_windows,
    _prepare_reference,
)

__all__ = [
    "convert",
    "default_vc_model",
    "resolve_vc_model",
    "separate",
    "separate_available",
    "vc_catalog",
    "_normalize_segments",
    "_pad_segments",
    "_plan_windows",
    "_prepare_reference",
]
