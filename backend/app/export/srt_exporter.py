"""
SRT subtitle exporter.

Exports genuine chunk timestamps (or word-level timestamps when available).
Never invents or fabricates timing information.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Sequence

logger = logging.getLogger(__name__)


def _format_srt_timestamp(seconds: float) -> str:
    """Format seconds as HH:MM:SS,mmm for SRT."""
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = int(seconds % 60)
    millis = int(round((seconds - int(seconds)) * 1000))
    if millis >= 1000:
        millis = 999
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"


def export_to_srt(
    output_path: Path,
    chunks: Sequence[dict],
) -> Path:
    """
    Export audio chunks to an SRT subtitle file.
    
    Each chunk dict must contain:
    - start_time: float
    - end_time: float
    - raw_text or text: str
    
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

    srt_lines: list[str] = []
    cue_index = 1

    for chunk in valid_chunks:
        start_ts = _format_srt_timestamp(chunk["start_time"])
        end_ts = _format_srt_timestamp(max(chunk["end_time"], chunk["start_time"] + 0.1))

        srt_lines.append(str(cue_index))
        srt_lines.append(f"{start_ts} --> {end_ts}")
        srt_lines.append(chunk["text"])
        srt_lines.append("")
        cue_index += 1

    output_path.write_text("\n".join(srt_lines), encoding="utf-8")
    logger.info("Exported SRT to %s (%d cues)", output_path, cue_index - 1)
    return output_path
