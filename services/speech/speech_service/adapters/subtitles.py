"""SRT / VTT 字幕格式化。"""

from __future__ import annotations


def timestamp(seconds: float, separator: str = ",") -> str:
    total_ms = max(0, int(round(float(seconds) * 1000)))
    hours, remainder = divmod(total_ms, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    secs, millis = divmod(remainder, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}{separator}{millis:03d}"


def to_srt(chunks: list[dict]) -> str:
    lines: list[str] = []
    for index, chunk in enumerate(chunks, 1):
        lines.extend(
            [
                str(index),
                f"{timestamp(chunk.get('start', 0))} --> {timestamp(chunk.get('end', 0))}",
                str(chunk.get("text") or ""),
                "",
            ]
        )
    return "\n".join(lines)


def to_vtt(chunks: list[dict]) -> str:
    lines = ["WEBVTT", ""]
    for chunk in chunks:
        lines.extend(
            [
                f"{timestamp(chunk.get('start', 0), '.')} --> {timestamp(chunk.get('end', 0), '.')}",
                str(chunk.get("text") or ""),
                "",
            ]
        )
    return "\n".join(lines)
