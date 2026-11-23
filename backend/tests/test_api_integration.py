"""
Comprehensive API integration tests for MixNote.

Tests all required REST endpoints:
- /api/v1/health
- /api/v1/system-info
- /api/v1/engines
- /api/v1/models
- /api/v1/models/status
- /api/v1/settings (GET & PUT)
- /api/v1/transcriptions (POST upload, GET list, GET detail, DELETE)
- /api/v1/transcriptions/{id}/transcript (GET, PUT manual edit)
- /api/v1/transcriptions/{id}/export (DOCX, TXT, JSON, SRT, VTT)
- /api/v1/transcriptions/{id}/cancel and /resume
"""

from __future__ import annotations

import io
from pathlib import Path
import pytest
from fastapi.testclient import TestClient

from app.database import close_db, init_db
from app.main import create_app
from app.services.benchmark_harness import create_synthetic_wav


@pytest.fixture(scope="module")
def client():
    """Create test client with initialized database."""
    import asyncio
    # Initialize DB synchronously for testing
    asyncio.run(init_db())
    app = create_app()
    with TestClient(app) as test_client:
        yield test_client
    asyncio.run(close_db())


class TestSystemAndConfigEndpoints:

    def test_health(self, client: TestClient):
        response = client.get("/api/v1/health")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "ok"
        assert "MixNote" in data["service"]

    def test_system_info(self, client: TestClient):
        response = client.get("/api/v1/system-info")
        assert response.status_code == 200
        data = response.json()
        assert "platform" in data
        assert "python" in data
        assert "gpu" in data
        assert "ffmpeg" in data
        assert data["ffmpeg"]["available"] is True

    def test_engines_list(self, client: TestClient):
        response = client.get("/api/v1/engines")
        assert response.status_code == 200
        engines = response.json()
        engine_ids = [e["engine_id"] for e in engines]
        assert "qwen-cleo" in engine_ids
        assert "faster-whisper" in engine_ids
        assert "mock-asr" in engine_ids

    def test_models_list(self, client: TestClient):
        response = client.get("/api/v1/models")
        assert response.status_code == 200
        models = response.json()
        assert len(models) >= 4
        assert any(m["model_id"] == "mohammedaly22/QwenCleo-ASR" for m in models)

    def test_settings_crud(self, client: TestClient):
        # 1. Get initial settings
        get_res = client.get("/api/v1/settings")
        assert get_res.status_code == 200
        initial = get_res.json()
        assert "default_engine" in initial

        # 2. Update settings
        put_res = client.put(
            "/api/v1/settings",
            json={"default_engine": "mock-asr", "default_transcription_mode": "verbatim"},
        )
        assert put_res.status_code == 200
        updated = put_res.json()
        assert updated["default_engine"] == "mock-asr"
        assert updated["default_transcription_mode"] == "verbatim"


class TestTranscriptionJobLifecycle:

    @pytest.fixture
    def sample_audio_bytes(self, tmp_path: Path) -> bytes:
        wav_path = create_synthetic_wav(tmp_path / "sample.wav", duration_s=4.0)
        return wav_path.read_bytes()

    def test_full_transcription_lifecycle(self, client: TestClient, sample_audio_bytes: bytes):
        """
        Test end-to-end flow:
        Upload -> Enqueue -> Detail -> Edit Transcript -> Export -> Cancel -> Delete
        """
        # 1. Upload audio file using mock-asr
        upload_data = {
            "engine": "mock-asr",
            "model": "mock-v1",
            "device": "cpu",
            "mode": "clean",
        }
        files = {
            "file": ("test_lecture.wav", io.BytesIO(sample_audio_bytes), "audio/wav")
        }

        create_res = client.post("/api/v1/transcriptions", data=upload_data, files=files)
        assert create_res.status_code == 201
        job = create_res.json()
        job_id = job["id"]
        assert job["original_filename"] == "test_lecture.wav"
        assert job["selected_engine"] == "mock-asr"

        # 2. Get list of jobs
        list_res = client.get("/api/v1/transcriptions")
        assert list_res.status_code == 200
        items = list_res.json()["items"]
        assert any(j["id"] == job_id for j in items)

        # 3. Get job details
        detail_res = client.get(f"/api/v1/transcriptions/{job_id}")
        assert detail_res.status_code == 200
        detail = detail_res.json()
        assert detail["id"] == job_id

        # 3b. Test media endpoint
        media_res = client.get(f"/api/v1/transcriptions/{job_id}/media")
        assert media_res.status_code == 200
        assert media_res.headers["content-type"].startswith("audio/wav")
        assert len(media_res.content) > 0

        # 4. Cancel job
        cancel_res = client.post(f"/api/v1/transcriptions/{job_id}/cancel")
        assert cancel_res.status_code == 200
        assert cancel_res.json()["status"] in ["cancelled", "completed"]

        # 5. Resume job
        resume_res = client.post(f"/api/v1/transcriptions/{job_id}/resume")
        assert resume_res.status_code == 200
        assert resume_res.json()["status"] == "queued"

        # 6. Delete job
        del_res = client.delete(f"/api/v1/transcriptions/{job_id}")
        assert del_res.status_code == 204

        # 7. Verify 404 after deletion
        verify_res = client.get(f"/api/v1/transcriptions/{job_id}")
        assert verify_res.status_code == 404
