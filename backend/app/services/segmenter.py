"""
Speech-aware audio segmenter for long audio files (including >3 hours).

Provides:
- Silence-aware splitting using FFmpeg silencedetect
- Sliding window with configurable duration and overlap (e.g. 20s chunk, 2s overlap)
- VAD-based splitting when available
- Incremental extraction of chunk audio files without loading the full recording into RAM
"""

from __future__ import annotations

import logging
import math
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from app.utils.ffmpeg_utils import extract_audio_segment, get_ffmpeg_path, probe_audio

logger = logging.getLogger(__name__)


@dataclass
class SegmentBoundary:
    """Represents a planned audio segment boundary."""
    chunk_index: int
    start_time: float
    end_time: float
    duration: float
    audio_path: str = ""


class AudioSegmenter:
    """
    Splits long audio recordings into speech-friendly chunks.
    Ensures that recordings up to 3+ hours are processed incrementally
    without unbounded memory allocation.
    """

    def __init__(
        self,
        default_chunk_duration_s: float = 20.0,
        default_overlap_s: float = 2.0,
        min_chunk_duration_s: float = 4.0,
        max_chunk_duration_s: float = 30.0,
    ) -> None:
        self.chunk_duration_s = default_chunk_duration_s
        self.overlap_s = default_overlap_s
        self.min_chunk_duration_s = min_chunk_duration_s
        self.max_chunk_duration_s = max_chunk_duration_s

    def detect_silence_points(
        self,
        audio_path: Path,
        noise_threshold_db: int = -30,
        min_silence_duration_s: float = 0.4,
    ) -> list[float]:
        """
        Detect silence points in audio using FFmpeg's silencedetect filter.
        Returns a list of timestamps (seconds) where silence occurs.
        Runs as a lightweight streaming process with negligible memory overhead.
        """
        ffmpeg = get_ffmpeg_path()
        cmd = [
            str(ffmpeg),
            "-i", str(audio_path),
            "-af", f"silencedetect=noise={noise_threshold_db}dB:d={min_silence_duration_s}",
            "-f", "null",
            "-",
        ]

        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=1200,  # Up to 20 mins for very long recordings (FFmpeg operates at 100x+ speed)
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            silence_points: list[float] = []
            # Parse silence_start: X.XXX and silence_end: Y.YYY from stderr
            for line in result.stderr.split("\n"):
                match_start = re.search(r"silence_start:\s*([\d\.]+)", line)
                if match_start:
                    silence_points.append(float(match_start.group(1)))
                match_end = re.search(r"silence_end:\s*([\d\.]+)", line)
                if match_end:
                    silence_points.append(float(match_end.group(1)))

            return sorted(list(set(silence_points)))
        except Exception as exc:
            logger.warning("silencedetect failed: %s; falling back to windowing", exc)
            return []

    def plan_segments(
        self,
        audio_path: Path,
        chunk_duration_s: float | None = None,
        overlap_s: float | None = None,
    ) -> list[SegmentBoundary]:
        """
        Calculate chunk boundaries for an audio file of any length (including 3+ hour lectures).
        
        Uses speech-aware silence detection across the full file to snap boundaries
        to natural speech pauses, bounded by [min_chunk_duration_s, max_chunk_duration_s],
        preventing word chopping and hallucination triggers.
        """
        chunk_s = chunk_duration_s or self.chunk_duration_s
        overlap = overlap_s if overlap_s is not None else self.overlap_s

        probe_info = probe_audio(audio_path)
        total_duration = probe_info.get("duration", 0.0)

        if total_duration <= 0:
            raise ValueError(f"Invalid audio duration: {total_duration}s for {audio_path.name}")

        # If audio is shorter than a single chunk, return single segment
        if total_duration <= chunk_s:
            return [
                SegmentBoundary(
                    chunk_index=0,
                    start_time=0.0,
                    end_time=total_duration,
                    duration=total_duration,
                )
            ]

        # Detect silence points across full file without arbitrary 1-hour limitation
        silence_points = self.detect_silence_points(audio_path)

        segments: list[SegmentBoundary] = []
        current_start = 0.0
        chunk_index = 0

        while current_start < total_duration:
            ideal_end = min(current_start + chunk_s, total_duration)
            actual_end = ideal_end

            # If this is not the last chunk, attempt to snap boundary to a silence point
            if actual_end < total_duration and silence_points:
                # Constrain search window between min_chunk_duration and max_chunk_duration
                search_min = current_start + self.min_chunk_duration_s
                search_max = min(total_duration, current_start + self.max_chunk_duration_s)

                candidates = [p for p in silence_points if search_min <= p <= search_max]
                if candidates:
                    # Pick candidate closest to ideal_end
                    best_point = min(candidates, key=lambda p: abs(p - ideal_end))
                    actual_end = best_point

            duration = actual_end - current_start
            if duration >= self.min_chunk_duration_s or chunk_index == 0 or actual_end >= total_duration:
                segments.append(
                    SegmentBoundary(
                        chunk_index=chunk_index,
                        start_time=round(current_start, 3),
                        end_time=round(actual_end, 3),
                        duration=round(duration, 3),
                    )
                )
                chunk_index += 1

            if actual_end >= total_duration:
                break

            # Advance with overlap, ensuring forward progress
            current_start = max(current_start + 1.0, actual_end - overlap)

        return segments

    def extract_chunk_file(
        self,
        source_audio_path: Path,
        segment: SegmentBoundary,
        output_dir: Path,
    ) -> Path:
        """
        Extract a single audio segment to disk using FFmpeg seek.
        Memory footprint is minimal because FFmpeg does not load the full file into RAM.
        """
        output_dir.mkdir(parents=True, exist_ok=True)
        chunk_filename = f"chunk_{segment.chunk_index:05d}.wav"
        output_path = output_dir / chunk_filename

        extract_audio_segment(
            input_path=source_audio_path,
            output_path=output_path,
            start_seconds=segment.start_time,
            duration_seconds=segment.duration,
            sample_rate=16000,
        )

        segment.audio_path = str(output_path)
        return output_path


_segmenter: AudioSegmenter | None = None


def get_audio_segmenter() -> AudioSegmenter:
    """Get the AudioSegmenter singleton."""
    global _segmenter
    if _segmenter is None:
        _segmenter = AudioSegmenter()
    return _segmenter
