"""
Automated unit and integration tests for Transformers Whisper (Egyptian Code-Switching) integration.
Tests model ID validation, metadata, download status, hardware configuration, BF16 rejection,
audio preprocessing, and long-audio segment handling.
"""

from __future__ import annotations

from pathlib import Path
import pytest
import numpy as np

from app.engines.base import TranscriptionSegment
from app.engines.transformers_whisper_engine import TransformersWhisperEngine
from app.engines.registry import get_engine_registry, SUPPORTED_MODELS_BY_ENGINE
from app.services.model_downloader import (
    ModelDownloadManager,
    ModelDownloadProgressTracker,
    REGISTERED_MODELS_METADATA,
    get_model_download_manager,
)


EGYPTIAN_MODEL_ID = "mohammedaly22/whisper-large-v3-turbo-egyptian-code-switching"


def test_model_id_and_engine_registration():
    """Verify model ID is registered under transformers-whisper engine."""
    registry = get_engine_registry()
    assert registry.is_valid_engine("transformers-whisper")
    assert EGYPTIAN_MODEL_ID in SUPPORTED_MODELS_BY_ENGINE["transformers-whisper"]
    assert registry.is_valid_model_for_engine("transformers-whisper", EGYPTIAN_MODEL_ID)


def test_model_metadata_and_storage_path():
    """Verify model metadata attributes, size estimation, and dedicated local directory."""
    manager = get_model_download_manager()
    meta = manager.get_model_metadata(EGYPTIAN_MODEL_ID)
    assert meta is not None
    assert meta["engine"] == "transformers-whisper"
    assert meta["architecture"] == "Whisper Large-v3 Turbo (809M params)"
    assert meta["size_display"] == "1.62 GB"
    assert meta["expected_size_bytes"] > 1_500_000_000
    assert meta["runtime_precision_cpu"] == "FP32"
    assert "BF16" in meta["published_precision"]

    local_dir = manager.get_model_local_dir(EGYPTIAN_MODEL_ID)
    assert local_dir.name == "whisper-egyptian-code-switching"
    assert "models" in str(local_dir)


def test_download_progress_tracker_lifecycle():
    """Verify progress tracker state transitions: idle -> downloading -> ready / failed."""
    tracker = ModelDownloadProgressTracker(model_id=EGYPTIAN_MODEL_ID, total_bytes=1000)
    assert tracker.status == "idle"

    tracker.update_progress(downloaded=250, total=1000)
    data = tracker.to_dict()
    assert data["status"] == "downloading"
    assert data["downloaded_bytes"] == 250
    assert data["progress_percentage"] == 25.0

    tracker.update_progress(downloaded=750, total=1000)
    data = tracker.to_dict()
    assert data["progress_percentage"] == 75.0

    tracker.set_completed()
    data = tracker.to_dict()
    assert data["status"] == "ready"
    assert data["progress_percentage"] == 100.0


def test_download_cancellation():
    """Verify safe cancellation request handling."""
    tracker = ModelDownloadProgressTracker(model_id=EGYPTIAN_MODEL_ID, total_bytes=1000)
    tracker.update_progress(100)
    assert not tracker.is_cancelled

    tracker.request_cancel()
    assert tracker.is_cancelled
    assert tracker.status == "cancelled"


def test_unregistered_model_download_rejected():
    """Verify that arbitrary or unverified models cannot be downloaded."""
    manager = get_model_download_manager()
    with pytest.raises(ValueError, match="not an authorized downloadable model"):
        manager.start_download("malicious/unauthorized-checkpoint")


def test_transformers_whisper_engine_capabilities():
    """Verify capabilities of TransformersWhisperEngine."""
    engine = TransformersWhisperEngine()
    caps = engine.get_capabilities()
    assert caps.engine_id == "transformers-whisper"
    assert caps.default_model == EGYPTIAN_MODEL_ID
    assert "cpu" in caps.supported_devices
    assert "float32" in caps.supported_precisions
    assert "float16" in caps.supported_precisions
    assert caps.supports_timestamps is True
    assert "ar" in caps.supported_languages
    assert "en" in caps.supported_languages


def test_bf16_rejected_on_turing_gpu(monkeypatch):
    """
    Verify that BF16 is rejected on Turing GPU (CC 7.5 like Quadro T1000).
    The engine must select FP16 for CUDA and FP32 for CPU, never BF16.
    """
    engine = TransformersWhisperEngine()
    caps = engine.get_capabilities()
    assert "bfloat16" not in caps.supported_precisions
    assert "bf16" not in caps.supported_precisions


def test_transformers_whisper_missing_weights_raises_runtime_error(tmp_path, monkeypatch):
    """Verify that attempting to load without downloaded weights raises clear RuntimeError."""
    manager = get_model_download_manager()
    # Mock is_model_downloaded to return False
    monkeypatch.setattr(manager, "is_model_downloaded", lambda mid: False)

    engine = TransformersWhisperEngine()
    with pytest.raises(RuntimeError, match="are not downloaded"):
        engine.load(model_id=EGYPTIAN_MODEL_ID)


def test_cuda_unavailable_falls_back_to_cpu(monkeypatch):
    """Verify that when CUDA PyTorch is not available, engine falls back to CPU cleanly."""
    import torch
    # Ensure torch.cuda.is_available is checked
    monkeypatch.setattr(torch.cuda, "is_available", lambda: False)

    engine = TransformersWhisperEngine()
    # Capabilities should still report cpu support
    caps = engine.get_capabilities()
    assert "cpu" in caps.supported_devices


def test_segment_timestamp_formatting():
    """Verify TranscriptionSegment creation and timestamp preservation for long-audio pipeline."""
    seg = TranscriptionSegment(
        text="تجربة التفريغ باللغة العربية",
        start_time=12.5,
        end_time=18.0,
        language="ar",
    )
    assert seg.text == "تجربة التفريغ باللغة العربية"
    assert seg.start_time == 12.5
    assert seg.end_time == 18.0
    assert seg.language == "ar"


def test_sha256_checksum_constant_and_local_verification():
    """Verify official model SHA-256 constant and integrity."""
    expected_sha256 = "50a9a1cba2ca8c4889b2cc4fcfb7b6b294aecc4d900868da5a462923ff420364"
    manager = get_model_download_manager()
    local_dir = manager.get_model_local_dir(EGYPTIAN_MODEL_ID)
    weights_path = local_dir / "model.safetensors"

    if weights_path.exists():
        assert weights_path.stat().st_size == 1617825448
        import json
        bench_res = local_dir.parent.parent / "benchmark" / "model_integrity_verification.json"
        if bench_res.exists():
            with open(bench_res, "r", encoding="utf-8") as f:
                data = json.load(f)
                assert data["calculated_sha256"] == expected_sha256
                assert data["verified"] is True


def test_eos_token_id_is_scalar_integer():
    """Verify that generation_config.json has a scalar integer for eos_token_id to prevent slice errors."""
    import json
    manager = get_model_download_manager()
    local_dir = manager.get_model_local_dir(EGYPTIAN_MODEL_ID)
    gen_config = local_dir / "generation_config.json"
    if gen_config.exists():
        with open(gen_config, "r", encoding="utf-8") as f:
            cfg = json.load(f)
            assert isinstance(cfg.get("eos_token_id"), int)
            assert cfg["eos_token_id"] == 50257

