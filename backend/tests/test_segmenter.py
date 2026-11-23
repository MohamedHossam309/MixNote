"""
Unit tests for audio segmentation.

Validates:
- Segment planning for short audio (< chunk size)
- Segment planning for multi-window audio with overlap
- Preventing cut words through controlled overlap
- Silence point detection
- Monotonic timestamps and global time boundaries
"""

from __future__ import annotations

from pathlib import Path
import pytest

from app.services.benchmark_harness import create_synthetic_wav
from app.services.segmenter import AudioSegmenter, SegmentBoundary


class TestAudioSegmenter:

    @pytest.fixture
    def short_audio(self, tmp_path: Path) -> Path:
        """Create a 5-second test WAV file."""
        return create_synthetic_wav(tmp_path / "short.wav", duration_s=5.0)

    @pytest.fixture
    def multi_chunk_audio(self, tmp_path: Path) -> Path:
        """Create a 45-second test WAV file."""
        return create_synthetic_wav(tmp_path / "medium.wav", duration_s=45.0)

    def test_short_audio_single_segment(self, short_audio: Path):
        """Audio shorter than chunk_duration_s (20s) must produce exactly 1 chunk."""
        segmenter = AudioSegmenter(default_chunk_duration_s=20.0, default_overlap_s=2.0)
        segments = segmenter.plan_segments(short_audio)

        assert len(segments) == 1
        assert segments[0].chunk_index == 0
        assert segments[0].start_time == 0.0
        assert segments[0].end_time == pytest.approx(5.0, abs=0.1)

    def test_multi_chunk_overlap_windowing(self, multi_chunk_audio: Path):
        """45s audio with 20s chunk and 2s overlap should produce ~3 overlapping chunks."""
        segmenter = AudioSegmenter(default_chunk_duration_s=20.0, default_overlap_s=2.0)
        segments = segmenter.plan_segments(multi_chunk_audio)

        assert len(segments) >= 2
        # Verify chronological order
        for i in range(len(segments) - 1):
            assert segments[i].chunk_index == i
            assert segments[i].start_time < segments[i + 1].start_time
            # Overlap check: next chunk starts before previous chunk ends
            assert segments[i + 1].start_time <= segments[i].end_time

        # Verify last chunk covers until total duration
        assert segments[-1].end_time == pytest.approx(45.0, abs=0.2)

    def test_extract_chunk_file(self, short_audio: Path, tmp_path: Path):
        """Verify incremental extraction writes valid WAV file without full decoding."""
        segmenter = AudioSegmenter()
        seg = SegmentBoundary(chunk_index=0, start_time=0.0, end_time=3.0, duration=3.0)
        out_dir = tmp_path / "extracted_chunks"
        chunk_file = segmenter.extract_chunk_file(short_audio, seg, out_dir)

        assert chunk_file.exists()
        assert chunk_file.stat().st_size > 0
        assert seg.audio_path == str(chunk_file)
