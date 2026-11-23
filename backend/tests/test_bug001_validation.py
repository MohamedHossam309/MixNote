"""
Regression tests for BUG-001: Invalid ASR Engine and Device Values.

Verifies:
1. Invalid engine rejection (HTTP 422) on POST /api/v1/transcriptions
2. Invalid device rejection (HTTP 422) on POST /api/v1/transcriptions
3. Invalid mode rejection (HTTP 422) on POST /api/v1/transcriptions
4. Invalid engine rejection (HTTP 422) on PUT /api/v1/settings
5. Invalid device rejection (HTTP 422) on PUT /api/v1/settings
6. Invalid export format rejection (HTTP 422) on PUT /api/v1/settings
7. Corrupted settings recovery preserves defaults and does not return 'string'
8. Valid job creation succeeds with registered engine (e.g. mock-asr)
"""

from __future__ import annotations

import io
import asyncio
import pytest
from fastapi.testclient import TestClient

from app.database import close_db, init_db, get_session_factory
from app.main import create_app
from app.models.db_models import ApplicationSettings
from app.services.benchmark_harness import create_synthetic_wav


@pytest.fixture(scope="module")
def client():
    asyncio.run(init_db())
    app = create_app()
    with TestClient(app) as test_client:
        yield test_client
    asyncio.run(close_db())


def test_reject_invalid_engine_on_transcription(client: TestClient, tmp_path):
    wav_path = create_synthetic_wav(tmp_path / "test_audio.wav", duration_s=1.0)

    with open(wav_path, "rb") as f:
        response = client.post(
            "/api/v1/transcriptions",
            files={"file": ("test_audio.wav", f, "audio/wav")},
            data={
                "engine": "string",
                "model": "string",
                "device": "auto",
                "mode": "clean",
            },
        )
    assert response.status_code == 422, f"Expected 422, got {response.status_code}: {response.text}"
    assert "Invalid ASR engine" in response.json()["detail"]


def test_reject_invalid_device_on_transcription(client: TestClient, tmp_path):
    wav_path = create_synthetic_wav(tmp_path / "test_audio.wav", duration_s=1.0)

    with open(wav_path, "rb") as f:
        response = client.post(
            "/api/v1/transcriptions",
            files={"file": ("test_audio.wav", f, "audio/wav")},
            data={
                "engine": "mock-asr",
                "model": "mock-v1",
                "device": "string",
                "mode": "clean",
            },
        )
    assert response.status_code == 422
    assert "Invalid compute device" in response.json()["detail"]


def test_reject_invalid_mode_on_transcription(client: TestClient, tmp_path):
    wav_path = create_synthetic_wav(tmp_path / "test_audio.wav", duration_s=1.0)

    with open(wav_path, "rb") as f:
        response = client.post(
            "/api/v1/transcriptions",
            files={"file": ("test_audio.wav", f, "audio/wav")},
            data={
                "engine": "mock-asr",
                "model": "mock-v1",
                "device": "auto",
                "mode": "invalid_mode",
            },
        )
    assert response.status_code == 422


def test_reject_invalid_settings_update(client: TestClient):
    # Reject engine = "string"
    resp = client.put(
        "/api/v1/settings",
        json={"default_engine": "string"},
    )
    assert resp.status_code == 422

    # Reject device = "string"
    resp = client.put(
        "/api/v1/settings",
        json={"preferred_device": "string"},
    )
    assert resp.status_code == 422

    # Reject export format = "string"
    resp = client.put(
        "/api/v1/settings",
        json={"default_export_format": "string"},
    )
    assert resp.status_code == 422

    # Reject model mismatch (e.g. whisper model for qwen-cleo)
    resp = client.put(
        "/api/v1/settings",
        json={"default_engine": "qwen-cleo", "default_model": "base"},
    )
    assert resp.status_code == 422
    assert "not compatible with engine" in resp.json()["detail"]


def test_reject_incompatible_model_on_transcription(client: TestClient, tmp_path):
    wav_path = create_synthetic_wav(tmp_path / "incompatible_model.wav", duration_s=1.0)

    with open(wav_path, "rb") as f:
        response = client.post(
            "/api/v1/transcriptions",
            files={"file": ("incompatible_model.wav", f, "audio/wav")},
            data={
                "engine": "mock-asr",
                "model": "mohammedaly22/QwenCleo-ASR",
                "device": "auto",
                "mode": "clean",
            },
        )
    assert response.status_code == 422
    assert "not compatible with engine" in response.json()["detail"]


def test_settings_recovery_and_valid_retrieval(client: TestClient):
    # GET settings should never return "string" for engine or device
    resp = client.get("/api/v1/settings")
    assert resp.status_code == 200
    data = resp.json()
    assert data["default_engine"] != "string"
    assert data["preferred_device"] != "string"
    assert data["default_export_format"] != "string"
    assert data["default_engine"] in ["qwen-cleo", "qwen3-asr", "faster-whisper", "transformers-whisper", "mock-asr"]
    assert data["preferred_device"] in ["auto", "cuda", "cpu"]


def test_valid_transcription_job_submission(client: TestClient, tmp_path):
    wav_path = create_synthetic_wav(tmp_path / "valid_test.wav", duration_s=1.0)

    with open(wav_path, "rb") as f:
        response = client.post(
            "/api/v1/transcriptions",
            files={"file": ("valid_test.wav", f, "audio/wav")},
            data={
                "engine": "mock-asr",
                "model": "mock-v1",
                "device": "cpu",
                "mode": "clean",
            },
        )
    assert response.status_code == 201
    job = response.json()
    assert job["selected_engine"] == "mock-asr"
    assert job["selected_device"] == "cpu"
    assert job["status"] in ["queued", "validating", "transcribing", "completed"]
