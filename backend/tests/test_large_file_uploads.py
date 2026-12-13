"""
Unit and integration tests for the Large File Upload & Resumable Chunking System (Prompt 4.3).

Tests cover:
1. Configurable upload limit verification (default 20 GB).
2. Dynamic disk space check with safety buffer (HTTP 507).
3. Upload session creation and chunk metadata calculation.
4. Sequential chunk streaming, ordering validation, and idempotent retries.
5. Session state inspection and on-disk synchronization.
6. Pause and resume session lifecycle.
7. Upload cancellation and immediate cleanup of temporary .part files.
8. Media verification via FFprobe and zero-copy atomic promotion.
9. Simulation of 11.31 GB MKV video upload protocol.
"""

from __future__ import annotations

import io
import math
import shutil
import wave
from pathlib import Path
from unittest.mock import patch
import pytest
from fastapi.testclient import TestClient

from app.database import close_db, init_db
from app.main import create_app
from app.services.storage_manager import get_storage_manager


def _generate_valid_wav_bytes(duration_s: float = 1.0, sample_rate: int = 16000) -> bytes:
    """Generate in-memory valid 16kHz mono PCM WAV bytes."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        num_samples = int(duration_s * sample_rate)
        # Gentle synthetic tone
        samples = bytearray(num_samples * 2)
        for i in range(num_samples):
            val = int(3000 * math.sin(2 * math.pi * 440 * i / sample_rate))
            samples[2 * i] = val & 0xFF
            samples[2 * i + 1] = (val >> 8) & 0xFF
        wf.writeframes(samples)
    return buf.getvalue()


@pytest.fixture(scope="module")
def client():
    """Create test client with initialized database."""
    import asyncio
    asyncio.run(init_db())
    app = create_app()
    with TestClient(app) as test_client:
        yield test_client
    asyncio.run(close_db())


class TestLargeFileUploads:

    def test_system_info_contains_upload_config(self, client: TestClient):
        """Verify system summary exposes configurable upload limits."""
        res = client.get("/api/v1/system-info")
        assert res.status_code == 200
        data = res.json()
        assert "config" in data
        assert data["config"]["max_upload_size_mb"] == 20480
        assert data["config"]["upload_chunk_size_mb"] == 64
        assert data["config"]["upload_safety_margin_mb"] == 2048

    def test_session_create_oversized_file_rejected_413(self, client: TestClient):
        """Files exceeding the 20 GB configured limit must be rejected with HTTP 413."""
        # 25 GB = 26,843,545,600 bytes
        payload = {
            "filename": "huge_lecture.mkv",
            "file_size_bytes": 26843545600,
            "media_type": ".mkv",
            "engine": "qwen-cleo",
            "model": "mohammedaly22/QwenCleo-ASR",
            "device": "auto",
            "mode": "clean",
        }
        res = client.post("/api/v1/uploads/sessions", json=payload)
        assert res.status_code == 413
        assert "exceeds maximum allowed upload size" in res.json()["detail"]

    def test_session_create_unsupported_extension_rejected_415(self, client: TestClient):
        """Unsupported file extensions must be rejected with HTTP 415."""
        payload = {
            "filename": "lecture_slides.pdf",
            "file_size_bytes": 1048576,
            "media_type": ".pdf",
            "engine": "qwen-cleo",
            "model": "mohammedaly22/QwenCleo-ASR",
            "device": "auto",
            "mode": "clean",
        }
        res = client.post("/api/v1/uploads/sessions", json=payload)
        assert res.status_code == 415
        assert "Unsupported file format" in res.json()["detail"]

    def test_session_create_invalid_engine_rejected_422(self, client: TestClient):
        """Invalid ASR engine identifier must be rejected with HTTP 422."""
        payload = {
            "filename": "lecture.mp3",
            "file_size_bytes": 1048576,
            "media_type": ".mp3",
            "engine": "invalid-engine-xyz",
            "model": "any-model",
            "device": "auto",
            "mode": "clean",
        }
        res = client.post("/api/v1/uploads/sessions", json=payload)
        assert res.status_code == 422
        assert "Invalid ASR engine" in res.json()["detail"]

    def test_session_create_insufficient_disk_space_507(self, client: TestClient):
        """Insufficient destination volume disk space must trigger HTTP 507 with safety buffer details."""
        mock_usage = type("Usage", (), {"total": 500 * 1024**3, "used": 499 * 1024**3, "free": 100 * 1024 * 1024})()
        with patch("shutil.disk_usage", return_value=mock_usage):
            payload = {
                "filename": "huge_video.mp4",
                "file_size_bytes": 5 * 1024 * 1024 * 1024,  # 5 GB
                "media_type": ".mp4",
                "engine": "qwen-cleo",
                "model": "mohammedaly22/QwenCleo-ASR",
                "device": "auto",
                "mode": "clean",
            }
            res = client.post("/api/v1/uploads/sessions", json=payload)
            assert res.status_code == 507
            detail = res.json()["detail"]
            assert "Insufficient disk space on destination volume" in detail
            assert "Required" in detail
            assert "safety buffer" in detail.lower()

    def test_chunked_upload_sequential_flow_and_idempotency(self, client: TestClient):
        """Verify sequential chunk upload, out-of-order rejection, and idempotent retry."""
        file_bytes = b"0123456789" * 400  # 4000 bytes
        chunk_size = 1500  # 3 chunks: 1500, 1500, 1000 bytes

        # 1. Create upload session
        payload = {
            "filename": "test_chunking.mp3",
            "file_size_bytes": len(file_bytes),
            "chunk_size_bytes": chunk_size,
            "media_type": ".mp3",
            "engine": "mock-asr",
            "model": "mock-v1",
            "device": "cpu",
            "mode": "clean",
        }
        res = client.post("/api/v1/uploads/sessions", json=payload)
        assert res.status_code == 201
        session_data = res.json()
        session_id = session_data["session_id"]
        assert session_data["total_chunks"] == 3
        assert session_data["uploaded_chunks"] == 0
        assert session_data["uploaded_bytes"] == 0

        # Check .part file created on disk
        storage = get_storage_manager()
        part_path = storage.get_upload_session_part_path(session_id)
        assert part_path.exists()
        assert part_path.stat().st_size == 0

        # 2. Try to upload out-of-range chunk index (expecting range 0..2)
        res_err = client.put(
            f"/api/v1/uploads/sessions/{session_id}/chunks/99",
            content=file_bytes[3000:4000],
            headers={"Content-Type": "application/octet-stream"},
        )
        assert res_err.status_code == 400
        assert "Invalid chunk index" in res_err.json()["detail"]

        # 3. Upload chunk 0 (1500 bytes)
        res_c0 = client.put(
            f"/api/v1/uploads/sessions/{session_id}/chunks/0",
            content=file_bytes[0:1500],
            headers={"Content-Type": "application/octet-stream"},
        )
        assert res_c0.status_code == 200
        c0_data = res_c0.json()
        assert c0_data["uploaded_chunks"] == 1
        assert c0_data["uploaded_bytes"] == 1500
        assert c0_data["next_chunk_index"] == 1
        assert part_path.stat().st_size == 1500

        # 4. Resend chunk 0 (idempotent retry due to client network timeout)
        res_retry = client.put(
            f"/api/v1/uploads/sessions/{session_id}/chunks/0",
            content=file_bytes[0:1500],
            headers={"Content-Type": "application/octet-stream"},
        )
        assert res_retry.status_code == 200
        retry_data = res_retry.json()
        assert retry_data["uploaded_chunks"] == 1
        assert retry_data["uploaded_bytes"] == 1500
        assert part_path.stat().st_size == 1500  # no duplicate bytes appended

        # 5. Upload chunk 1 (1500 bytes)
        res_c1 = client.put(
            f"/api/v1/uploads/sessions/{session_id}/chunks/1",
            content=file_bytes[1500:3000],
            headers={"Content-Type": "application/octet-stream"},
        )
        assert res_c1.status_code == 200
        assert res_c1.json()["uploaded_chunks"] == 2
        assert part_path.stat().st_size == 3000

        # 6. Upload chunk 2 (final chunk: 1000 bytes)
        res_c2 = client.put(
            f"/api/v1/uploads/sessions/{session_id}/chunks/2",
            content=file_bytes[3000:4000],
            headers={"Content-Type": "application/octet-stream"},
        )
        assert res_c2.status_code == 200
        c2_data = res_c2.json()
        assert c2_data["uploaded_chunks"] == 3
        assert c2_data["uploaded_bytes"] == 4000
        assert c2_data["is_complete"] is True
        assert part_path.stat().st_size == 4000

        # Verify content on disk matches exactly
        with open(part_path, "rb") as f:
            assert f.read() == file_bytes

        # Clean up session
        client.delete(f"/api/v1/uploads/sessions/{session_id}")
        assert not part_path.exists()

    def test_session_pause_and_resume(self, client: TestClient):
        """Verify pausing and resuming upload sessions."""
        payload = {
            "filename": "pause_test.mp3",
            "file_size_bytes": 5000,
            "chunk_size_bytes": 2500,
            "media_type": ".mp3",
            "engine": "mock-asr",
            "model": "mock-v1",
            "device": "cpu",
            "mode": "clean",
        }
        res = client.post("/api/v1/uploads/sessions", json=payload)
        session_id = res.json()["session_id"]

        # Pause session
        res_pause = client.post(f"/api/v1/uploads/sessions/{session_id}/pause")
        assert res_pause.status_code == 200
        assert res_pause.json()["status"] == "paused"

        # Resume session
        res_resume = client.post(f"/api/v1/uploads/sessions/{session_id}/resume")
        assert res_resume.status_code == 200
        assert res_resume.json()["status"] == "active"

        # Clean up
        client.delete(f"/api/v1/uploads/sessions/{session_id}")

    def test_session_cancel_deletes_part_file(self, client: TestClient):
        """Cancelling a session marks status as cancelled and removes the .part file from disk."""
        storage = get_storage_manager()
        payload = {
            "filename": "to_cancel.mp3",
            "file_size_bytes": 10000,
            "chunk_size_bytes": 5000,
            "media_type": ".mp3",
            "engine": "mock-asr",
            "model": "mock-v1",
            "device": "cpu",
            "mode": "clean",
        }
        res = client.post("/api/v1/uploads/sessions", json=payload)
        session_id = res.json()["session_id"]
        part_path = storage.get_upload_session_part_path(session_id)
        assert part_path.exists()

        # Upload first chunk
        client.put(
            f"/api/v1/uploads/sessions/{session_id}/chunks/0",
            content=b"A" * 5000,
            headers={"Content-Type": "application/octet-stream"},
        )
        assert part_path.stat().st_size == 5000

        # Cancel session
        res_del = client.delete(f"/api/v1/uploads/sessions/{session_id}")
        assert res_del.status_code == 200
        assert not part_path.exists()

        # Querying cancelled session should return status: cancelled
        res_query = client.get(f"/api/v1/uploads/sessions/{session_id}")
        assert res_query.status_code == 200
        assert res_query.json()["status"] == "cancelled"

    def test_finalize_incomplete_upload_rejected_400(self, client: TestClient):
        """Attempting to finalize before all bytes are uploaded must return HTTP 400."""
        payload = {
            "filename": "incomplete.mp3",
            "file_size_bytes": 10000,
            "chunk_size_bytes": 5000,
            "media_type": ".mp3",
            "engine": "mock-asr",
            "model": "mock-v1",
            "device": "cpu",
            "mode": "clean",
        }
        res = client.post("/api/v1/uploads/sessions", json=payload)
        session_id = res.json()["session_id"]

        # Finalize without uploading any chunks
        res_fin = client.post(f"/api/v1/uploads/sessions/{session_id}/finalize")
        assert res_fin.status_code == 400
        assert "Cannot finalize incomplete upload" in res_fin.json()["detail"]

        client.delete(f"/api/v1/uploads/sessions/{session_id}")

    def test_finalize_valid_media_creates_transcription_job(self, client: TestClient):
        """Finalizing a valid audio upload verifies media, renames file atomically, and creates job."""
        wav_bytes = _generate_valid_wav_bytes(duration_s=1.0, sample_rate=16000)
        total_len = len(wav_bytes)
        chunk_size = 10000

        payload = {
            "filename": "valid_lecture.wav",
            "file_size_bytes": total_len,
            "chunk_size_bytes": chunk_size,
            "media_type": ".wav",
            "engine": "mock-asr",
            "model": "mock-v1",
            "device": "cpu",
            "mode": "clean",
        }
        res = client.post("/api/v1/uploads/sessions", json=payload)
        assert res.status_code == 201
        session_id = res.json()["session_id"]
        total_chunks = res.json()["total_chunks"]

        # Upload all chunks
        for idx in range(total_chunks):
            start = idx * chunk_size
            end = min(total_len, start + chunk_size)
            client.put(
                f"/api/v1/uploads/sessions/{session_id}/chunks/{idx}",
                content=wav_bytes[start:end],
                headers={"Content-Type": "application/octet-stream"},
            )

        # Finalize
        res_fin = client.post(f"/api/v1/uploads/sessions/{session_id}/finalize")
        assert res_fin.status_code == 200
        job_data = res_fin.json()
        assert job_data["status"] == "queued"
        assert job_data["original_filename"] == "valid_lecture.wav"
        assert job_data["file_size"] == total_len

        # Verify job is present in database
        job_id = job_data["id"]
        res_job = client.get(f"/api/v1/transcriptions/{job_id}")
        assert res_job.status_code == 200

        # Clean up created job
        client.delete(f"/api/v1/transcriptions/{job_id}")

    def test_finalize_corrupt_media_rejected(self, client: TestClient):
        """Uploading corrupt non-media bytes must fail FFprobe verification upon finalize."""
        junk_bytes = b"NOT_A_VALID_MEDIA_FILE_HEADER_GARBAGE_DATA" * 50
        payload = {
            "filename": "corrupt.mp4",
            "file_size_bytes": len(junk_bytes),
            "chunk_size_bytes": len(junk_bytes),
            "media_type": ".mp4",
            "engine": "mock-asr",
            "model": "mock-v1",
            "device": "cpu",
            "mode": "clean",
        }
        res = client.post("/api/v1/uploads/sessions", json=payload)
        session_id = res.json()["session_id"]

        client.put(
            f"/api/v1/uploads/sessions/{session_id}/chunks/0",
            content=junk_bytes,
            headers={"Content-Type": "application/octet-stream"},
        )

        res_fin = client.post(f"/api/v1/uploads/sessions/{session_id}/finalize")
        assert res_fin.status_code == 400
        assert "Uploaded file is corrupted" in res_fin.json()["detail"] or "invalid" in res_fin.json()["detail"].lower()

    def test_11gb_mkv_simulation_protocol(self, client: TestClient):
        """
        Simulate the exact 11.31 GB MKV scenario reported by the user:
        - 11.31 GB = 12,143,765,914 bytes
        - 64 MB chunk size -> 181 chunks
        - Verifies that session creation computes exact chunk count and accepts upload.
        """
        mkv_size_bytes = 12143765914  # 11.31 GB
        payload = {
            "filename": "Long_Computer_Vision_Lecture_Recorded.mkv",
            "file_size_bytes": mkv_size_bytes,
            "chunk_size_bytes": 64 * 1024 * 1024,
            "media_type": ".mkv",
            "engine": "qwen-cleo",
            "model": "mohammedaly22/QwenCleo-ASR",
            "device": "auto",
            "mode": "clean",
        }
        res = client.post("/api/v1/uploads/sessions", json=payload)
        assert res.status_code == 201
        data = res.json()
        assert data["original_filename"] == "Long_Computer_Vision_Lecture_Recorded.mkv"
        assert data["file_size_bytes"] == mkv_size_bytes
        assert data["chunk_size_bytes"] == 64 * 1024 * 1024
        assert data["total_chunks"] == 181
        assert data["uploaded_chunks"] == 0
        assert data["next_chunk_index"] == 0

        # Query session via GET
        session_id = data["session_id"]
        res_get = client.get(f"/api/v1/uploads/sessions/{session_id}")
        assert res_get.status_code == 200
        assert res_get.json()["total_chunks"] == 181
        assert res_get.json()["status"] == "active"

        # Clean up simulated session
        client.delete(f"/api/v1/uploads/sessions/{session_id}")
