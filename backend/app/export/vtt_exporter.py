"""
WebVTT subtitle exporter.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Sequence

logger = logging.getLogger(__name__)


def _format_vtt_timestamp(seconds: float) -> str:
    """Format seconds as HH:MM:SS.mmm for WebVTT."""
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = int(seconds % 60)
    millis = int(round((seconds - int(seconds)) * 1000))
    if millis >= 1000:
        millis = 999
    return f"{hours:02d}:{minutes:02d}:{secs:02d}.{millis:03d}"


def export_to_vtt(
    output_path: Path,
    chunks: Sequence[dict],
) -> Path:
    """
    Export chunks to WebVTT format.
    
    Guarantees:
    - Eliminates temporal overlap between consecutive cues (cue[i].end <= cue[i+1].start).
    - Respects non-empty text from either text or raw_text.
    """
    output_path.parent.mkdir(parents=True, exist_ok=True)
    
    valid_chunks: list[dict] = []
    for chunk in chunks:
        text = (chunk.get("text") or chunk.get("raw_text") or "").strip()
        if not text:
            continue
        valid_chunks.append({
            "start_time": max(0.0, float(chunk.get("start_time", 0.0))),
            "end_time": max(0.0, float(chunk.get("end_time", 0.0))),
            "text": text,
        })

    # Sort chunks by start time
    valid_chunks.sort(key=lambda c: c["start_time"])

    # Eliminate temporal overlap between consecutive cues
    for i in range(len(valid_chunks) - 1):
        if valid_chunks[i]["end_time"] > valid_chunks[i + 1]["start_time"]:
            valid_chunks[i]["end_time"] = valid_chunks[i + 1]["start_time"]
            if valid_chunks[i]["end_time"] < valid_chunks[i]["start_time"]:
                valid_chunks[i]["end_time"] = valid_chunks[i]["start_time"]

    vtt_lines: list[str] = ["WEBVTT", ""]

    for chunk in valid_chunks:
        start_ts = _format_vtt_timestamp(chunk["start_time"])
        end_ts = _format_vtt_timestamp(max(chunk["end_time"], chunk["start_time"] + 0.1))

        vtt_lines.append(f"{start_ts} --> {end_ts}")
        vtt_lines.append(chunk["text"])
        vtt_lines.append("")

    output_path.write_text("\n".join(vtt_lines), encoding="utf-8")
    logger.info("Exported VTT to %s (%d cues)", output_path, len(valid_chunks))
    return output_path
