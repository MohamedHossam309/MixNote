"""
Tests for Faster-Whisper Windows Security & Smart App Control compatibility bridge.
"""

from __future__ import annotations

from pathlib import Path
import pytest
import numpy as np

from app.engines.faster_whisper_compat import (
    ensure_faster_whisper_compat,
    fallback_decode_audio,
)
from app.engines.faster_whisper_engine import FasterWhisperEngine


def test_ensure_faster_whisper_compat_idempotent() -> None:
    """Verify that calling ensure_faster_whisper_compat is idempotent and succeeds."""
    res1 = ensure_faster_whisper_compat()
    res2 = ensure_faster_whisper_compat()
    assert res1 is True
    assert res2 is True


def test_fallback_decode_audio_wav() -> None:
    """Verify fallback_decode_audio decodes a WAV file to float32 numpy array."""
    sample_wav = Path(__file__).parent.parent / "data" / "benchmark" / "bench_sample.wav"
    assert sample_wav.exists()

    audio = fallback_decode_audio(sample_wav, sampling_rate=16000)
    assert isinstance(audio, np.ndarray)
    assert audio.dtype == np.float32
    assert len(audio) > 0
    # Values should be normalized between -1.0 and 1.0
    assert np.max(np.abs(audio)) <= 1.0


def test_fallback_decode_audio_split_stereo() -> None:
    """Verify fallback_decode_audio handles split_stereo parameter."""
    sample_wav = Path(__file__).parent.parent / "data" / "benchmark" / "bench_sample.wav"
    left, right = fallback_decode_audio(sample_wav, sampling_rate=16000, split_stereo=True)
    assert isinstance(left, np.ndarray)
    assert isinstance(right, np.ndarray)
    assert left.dtype == np.float32
    assert right.dtype == np.float32


def test_faster_whisper_engine_capabilities() -> None:
    """Verify FasterWhisperEngine metadata and capabilities."""
    engine = FasterWhisperEngine()
    caps = engine.get_capabilities()
    assert caps.engine_id == "faster-whisper"
    assert caps.default_model == "base"
    assert "cpu" in caps.supported_devices
    assert caps.supports_timestamps is True


def test_faster_whisper_engine_cpu_inference() -> None:
    """Verify FasterWhisperEngine loads on CPU and transcribes benchmark sample."""
    sample_wav = Path(__file__).parent.parent / "data" / "benchmark" / "bench_sample.wav"
    engine = FasterWhisperEngine()

    try:
        engine.load(model_id="base", device="cpu")
        assert engine.is_loaded

        segments = engine.transcribe(sample_wav, language="en")
        assert len(segments) >= 1
        full_text = " ".join(s.text for s in segments)
        assert len(full_text.strip()) > 0
        assert segments[0].start_time is not None
        assert segments[0].end_time is not None
    finally:
        engine.unload()
        assert not engine.is_loaded
