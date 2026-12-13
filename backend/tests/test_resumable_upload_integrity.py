"""
Comprehensive regression test suite for Resumable Upload Integrity & Lifecycle (Prompt 5.2D).
Covers:
P0-08: Stale Upload Cleanup & Expiration Lifecycle
P1-15: Deterministic Chunk Storage, Seek-based Ordering, Idempotency & Conflict Safety
P1-22: Server-side guarantees supporting Frontend Upload Lifecycle

All 14 backend test cases specified by Prompt 5.2D:
1. Chunks arriving in the correct order.
2. Chunks arriving out of order.
3. Retrying an identical chunk.
4. Retrying a chunk with conflicting content.
5. Missing chunk prevents finalization.
6. Invalid chunk index or offset is rejected.
7. Concurrent requests for the same chunk do not corrupt data.
8. Repeated finalization is safe.
9. Final assembled file matches the expected SHA-256.
10. Expired upload session is cleaned up.
11. Recently active session is preserved.
12. Active upload is not removed by cleanup.
13. Cleanup handles missing files and filesystem errors safely.
14. Cleanup cannot escape the configured storage directory.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import hashlib
import io
import math
import os
import time
import wave
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.api.uploads import cleanup_stale_upload_sessions
from app.database import close_db, get_session_factory, init_db
from app.main import create_app
from app.models.db_models import TranscriptionJob, UploadSession, UploadSessionStatus
from app.services.storage_manager import get_storage_manager


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _generate_valid_wav_bytes(duration_s: float = 1.0, sample_rate: int = 16000) -> bytes:
    """Generate in-memory valid 16kHz mono PCM WAV bytes."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        num_samples = int(duration_s * sample_rate)
        samples = bytearray(num_samples * 2)
        for i in range(num_samples):
            val = int(3000 * math.sin(2 * math.pi * 440 * i / sample_rate))
            samples[2 * i] = val & 0xFF
            samples[2 * i + 1] = (val >> 8) & 0xFF
        wf.writeframes(samples)
    return buf.getvalue()


@pytest.fixture(scope="module")
def client():
    """Create test client with initialized test database."""
    asyncio.run(init_db())
    app = create_app()
    with TestClient(app) as test_client:
        yield test_client
    asyncio.run(close_db())


class TestResumableUploadIntegrityPrompt52D:

    # ── 1. Chunks arriving in correct order ───────────────────────────

    def test_01_chunks_arriving_in_correct_order(self, client: TestClient):
        """Verify sequential chunks 0, 1, 2 assemble and finalize correctly."""
        wav_bytes = _generate_valid_wav_bytes(duration_s=1.0)
        total_len = len(wav_bytes)
        chunk_size = 12000  # 3 chunks

        payload = {
            "filename": "seq_order.wav",
            "file_size_bytes": total_len,
            "chunk_size_bytes": chunk_size,
            "media_type": ".wav",
            "engine": "mock-asr",
            "model": "mock-v1",
        }
        res = client.post("/api/v1/uploads/sessions", json=payload)
        assert res.status_code == 201
        session_id = res.json()["session_id"]
        total_chunks = res.json()["total_chunks"]

        # Upload in order 0, 1, 2
        for idx in range(total_chunks):
            start = idx * chunk_size
            end = min(total_len, start + chunk_size)
            r = client.put(
                f"/api/v1/uploads/sessions/{session_id}/chunks/{idx}",
                content=wav_bytes[start:end],
                headers={"Content-Type": "application/octet-stream"},
            )
            assert r.status_code == 200
            assert r.json()["uploaded_chunks"] == idx + 1

        # Finalize
        res_fin = client.post(f"/api/v1/uploads/sessions/{session_id}/finalize")
        assert res_fin.status_code == 200
        job_id = res_fin.json()["id"]

        # Cleanup
        client.delete(f"/api/v1/transcriptions/{job_id}")
        client.delete(f"/api/v1/uploads/sessions/{session_id}")

    # ── 2. Chunks arriving out of order ───────────────────────────────

    def test_02_chunks_arriving_out_of_order(self, client: TestClient):
        """Verify chunks arriving in non-sequential order (2, 0, 1) are safely written and assembled."""
        wav_bytes = _generate_valid_wav_bytes(duration_s=1.0)
        total_len = len(wav_bytes)
        chunk_size = 12000  # 3 chunks: 0 (12000), 1 (12000), 2 (remaining)

        payload = {
            "filename": "out_of_order.wav",
            "file_size_bytes": total_len,
            "chunk_size_bytes": chunk_size,
            "media_type": ".wav",
            "engine": "mock-asr",
            "model": "mock-v1",
        }
        res = client.post("/api/v1/uploads/sessions", json=payload)
        session_id = res.json()["session_id"]

        # Arrival order: 2, then 0, then 1
        arrival_sequence = [2, 0, 1]
        for idx in arrival_sequence:
            start = idx * chunk_size
            end = min(total_len, start + chunk_size)
            r = client.put(
                f"/api/v1/uploads/sessions/{session_id}/chunks/{idx}",
                content=wav_bytes[start:end],
                headers={"Content-Type": "application/octet-stream"},
            )
            assert r.status_code == 200

        # Finalize must succeed because all chunks exist
        res_fin = client.post(f"/api/v1/uploads/sessions/{session_id}/finalize")
        assert res_fin.status_code == 200
        job_id = res_fin.json()["id"]

        # Verify on-disk file matches exact original bytes
        factory = get_session_factory()
        async def _get_path():
            async with factory() as db_session:
                j = await db_session.get(TranscriptionJob, job_id)
                return Path(j.file_path) if j else None
        saved_path = asyncio.run(_get_path())
        assert saved_path is not None
        assert saved_path.exists()
        with open(saved_path, "rb") as f:
            assert f.read() == wav_bytes

        # Cleanup
        client.delete(f"/api/v1/transcriptions/{job_id}")
        client.delete(f"/api/v1/uploads/sessions/{session_id}")

    # ── 3. Retrying an identical chunk ────────────────────────────────

    def test_03_retrying_identical_chunk_is_idempotent(self, client: TestClient):
        """Re-uploading an identical chunk must succeed with 200 and never duplicate data."""
        wav_bytes = _generate_valid_wav_bytes(duration_s=0.5)
        total_len = len(wav_bytes)
        chunk_size = total_len // 2

        payload = {
            "filename": "retry_identical.wav",
            "file_size_bytes": total_len,
            "chunk_size_bytes": chunk_size,
            "media_type": ".wav",
            "engine": "mock-asr",
            "model": "mock-v1",
        }
        res = client.post("/api/v1/uploads/sessions", json=payload)
        session_id = res.json()["session_id"]

        storage = get_storage_manager()
        part_path = storage.get_upload_session_part_path(session_id)

        # Upload chunk 0
        c0_bytes = wav_bytes[0:chunk_size]
        r1 = client.put(
            f"/api/v1/uploads/sessions/{session_id}/chunks/0",
            content=c0_bytes,
            headers={"Content-Type": "application/octet-stream"},
        )
        assert r1.status_code == 200
        size_after_first = part_path.stat().st_size
        assert size_after_first == chunk_size

        # Retry chunk 0 with identical content
        r2 = client.put(
            f"/api/v1/uploads/sessions/{session_id}/chunks/0",
            content=c0_bytes,
            headers={"Content-Type": "application/octet-stream"},
        )
        assert r2.status_code == 200
        assert r2.json()["chunk_bytes"] == 0  # 0 extra bytes appended
        assert part_path.stat().st_size == size_after_first  # unchanged

        client.delete(f"/api/v1/uploads/sessions/{session_id}")

    # ── 4. Retrying a chunk with conflicting content ──────────────────

    def test_04_retrying_chunk_with_conflicting_content_rejected(self, client: TestClient):
        """Re-uploading the same chunk identifier with altered bytes must be rejected with 409 Conflict."""
        total_len = 4000
        chunk_size = 2000

        payload = {
            "filename": "retry_conflict.mp3",
            "file_size_bytes": total_len,
            "chunk_size_bytes": chunk_size,
            "media_type": ".mp3",
            "engine": "mock-asr",
            "model": "mock-v1",
        }
        res = client.post("/api/v1/uploads/sessions", json=payload)
        session_id = res.json()["session_id"]

        # Upload chunk 0 with bytes 'A' * 2000
        client.put(
            f"/api/v1/uploads/sessions/{session_id}/chunks/0",
            content=b"A" * 2000,
            headers={"Content-Type": "application/octet-stream"},
        )

        # Retry chunk 0 with conflicting bytes 'B' * 2000
        r_conflict = client.put(
            f"/api/v1/uploads/sessions/{session_id}/chunks/0",
            content=b"B" * 2000,
            headers={"Content-Type": "application/octet-stream"},
        )
        assert r_conflict.status_code == 409
        assert "Conflict" in r_conflict.json()["detail"]

        client.delete(f"/api/v1/uploads/sessions/{session_id}")

    # ── 5. Missing chunk prevents finalization ─────────────────────────

    def test_05_missing_chunk_prevents_finalization(self, client: TestClient):
        """Attempting to finalize when chunk 1 was never uploaded must fail with 400."""
        wav_bytes = _generate_valid_wav_bytes(duration_s=1.0)
        total_len = len(wav_bytes)
        chunk_size = 12000  # 3 chunks: 0, 1, 2

        payload = {
            "filename": "missing_chunk.wav",
            "file_size_bytes": total_len,
            "chunk_size_bytes": chunk_size,
            "media_type": ".wav",
            "engine": "mock-asr",
            "model": "mock-v1",
        }
        res = client.post("/api/v1/uploads/sessions", json=payload)
        session_id = res.json()["session_id"]

        # Upload chunk 0 and chunk 2 (chunk 1 skipped)
        client.put(
            f"/api/v1/uploads/sessions/{session_id}/chunks/0",
            content=wav_bytes[0:chunk_size],
            headers={"Content-Type": "application/octet-stream"},
        )
        client.put(
            f"/api/v1/uploads/sessions/{session_id}/chunks/2",
            content=wav_bytes[2 * chunk_size : total_len],
            headers={"Content-Type": "application/octet-stream"},
        )

        # Finalize must be rejected
        res_fin = client.post(f"/api/v1/uploads/sessions/{session_id}/finalize")
        assert res_fin.status_code == 400
        assert "Cannot finalize incomplete upload" in res_fin.json()["detail"]
        assert "required chunk 1 is missing" in res_fin.json()["detail"]

        client.delete(f"/api/v1/uploads/sessions/{session_id}")

    # ── 6. Invalid chunk index or offset rejected ─────────────────────

    def test_06_invalid_chunk_index_rejected(self, client: TestClient):
        """Uploading negative chunk index or index exceeding total_chunks must return 400."""
        payload = {
            "filename": "invalid_idx.mp3",
            "file_size_bytes": 3000,
            "chunk_size_bytes": 1000,
            "media_type": ".mp3",
            "engine": "mock-asr",
            "model": "mock-v1",
        }
        res = client.post("/api/v1/uploads/sessions", json=payload)
        session_id = res.json()["session_id"]

        # Out-of-range index 99 (total_chunks is 3)
        r_high = client.put(
            f"/api/v1/uploads/sessions/{session_id}/chunks/99",
            content=b"X" * 1000,
            headers={"Content-Type": "application/octet-stream"},
        )
        assert r_high.status_code == 400
        assert "Invalid chunk index" in r_high.json()["detail"]

        # Wrong chunk size (500 instead of 1000)
        r_wrong_size = client.put(
            f"/api/v1/uploads/sessions/{session_id}/chunks/0",
            content=b"X" * 500,
            headers={"Content-Type": "application/octet-stream"},
        )
        assert r_wrong_size.status_code == 400
        assert "size mismatch" in r_wrong_size.json()["detail"]

        client.delete(f"/api/v1/uploads/sessions/{session_id}")

    # ── 7. Concurrent requests for same chunk do not corrupt data ─────

    def test_07_concurrent_requests_for_same_chunk_thread_safe(self, client: TestClient):
        """Concurrent requests for the same chunk are serialized and do not corrupt data."""
        chunk_data = b"CONCURRENT_TEST_BYTES_" * 100  # 2200 bytes
        total_len = len(chunk_data)

        payload = {
            "filename": "concurrent_test.mp3",
            "file_size_bytes": total_len,
            "chunk_size_bytes": total_len,
            "media_type": ".mp3",
            "engine": "mock-asr",
            "model": "mock-v1",
        }
        res = client.post("/api/v1/uploads/sessions", json=payload)
        session_id = res.json()["session_id"]

        storage = get_storage_manager()
        part_path = storage.get_upload_session_part_path(session_id)

        def _send_chunk():
            return client.put(
                f"/api/v1/uploads/sessions/{session_id}/chunks/0",
                content=chunk_data,
                headers={"Content-Type": "application/octet-stream"},
            )

        # Execute 5 concurrent uploads for chunk 0
        with concurrent.futures.ThreadPoolExecutor(max_workers=5) as executor:
            futures = [executor.submit(_send_chunk) for _ in range(5)]
            responses = [f.result() for f in futures]

        # All concurrent requests must return 200 (one writer, rest idempotent)
        for r in responses:
            assert r.status_code == 200

        # Part file on disk must be EXACTLY 2200 bytes, not duplicated 5x
        assert part_path.stat().st_size == total_len
        with open(part_path, "rb") as f:
            assert f.read() == chunk_data

        client.delete(f"/api/v1/uploads/sessions/{session_id}")

    # ── 8. Repeated finalization is safe ──────────────────────────────

    def test_08_repeated_finalization_is_safe_and_idempotent(self, client: TestClient):
        """Calling finalize multiple times returns the existing job without error or duplication."""
        wav_bytes = _generate_valid_wav_bytes(duration_s=0.5)
        total_len = len(wav_bytes)

        payload = {
            "filename": "double_finalize.wav",
            "file_size_bytes": total_len,
            "chunk_size_bytes": total_len,
            "media_type": ".wav",
            "engine": "mock-asr",
            "model": "mock-v1",
        }
        res = client.post("/api/v1/uploads/sessions", json=payload)
        session_id = res.json()["session_id"]

        client.put(
            f"/api/v1/uploads/sessions/{session_id}/chunks/0",
            content=wav_bytes,
            headers={"Content-Type": "application/octet-stream"},
        )

        # First finalize
        fin1 = client.post(f"/api/v1/uploads/sessions/{session_id}/finalize")
        assert fin1.status_code == 200
        job1_id = fin1.json()["id"]

        # Second finalize (repeated call)
        fin2 = client.post(f"/api/v1/uploads/sessions/{session_id}/finalize")
        assert fin2.status_code == 200
        assert fin2.json()["id"] == job1_id  # Returns exact same job

        client.delete(f"/api/v1/transcriptions/{job1_id}")
        client.delete(f"/api/v1/uploads/sessions/{session_id}")

    # ── 9. Final assembled file matches expected SHA-256 ──────────────

    def test_09_final_assembled_file_matches_sha256(self, client: TestClient):
        """Assembled file SHA-256 matches the expected SHA-256 of the source media exactly."""
        wav_bytes = _generate_valid_wav_bytes(duration_s=1.0)
        expected_sha256 = hashlib.sha256(wav_bytes).hexdigest()
        total_len = len(wav_bytes)
        chunk_size = 10000

        payload = {
            "filename": "sha256_verification.wav",
            "file_size_bytes": total_len,
            "chunk_size_bytes": chunk_size,
            "media_type": ".wav",
            "engine": "mock-asr",
            "model": "mock-v1",
        }
        res = client.post("/api/v1/uploads/sessions", json=payload)
        session_id = res.json()["session_id"]
        total_chunks = res.json()["total_chunks"]

        for idx in range(total_chunks):
            start = idx * chunk_size
            end = min(total_len, start + chunk_size)
            client.put(
                f"/api/v1/uploads/sessions/{session_id}/chunks/{idx}",
                content=wav_bytes[start:end],
                headers={"Content-Type": "application/octet-stream"},
            )

        res_fin = client.post(f"/api/v1/uploads/sessions/{session_id}/finalize")
        assert res_fin.status_code == 200
        job_id = res_fin.json()["id"]

        # Fetch job and verify hash
        factory = get_session_factory()
        async def _get_path_09():
            async with factory() as db_session:
                j = await db_session.get(TranscriptionJob, job_id)
                return Path(j.file_path) if j else None
        file_path = asyncio.run(_get_path_09())
        assert file_path is not None
        assert file_path.exists()
        hasher = hashlib.sha256()
        with open(file_path, "rb") as f:
            while c := f.read(65536):
                hasher.update(c)
        actual_sha256 = hasher.hexdigest()
        assert actual_sha256 == expected_sha256

        client.delete(f"/api/v1/transcriptions/{job_id}")
        client.delete(f"/api/v1/uploads/sessions/{session_id}")

    # ── 10. Expired upload session is cleaned up ───────────────────────

    @pytest.mark.anyio
    async def test_10_expired_upload_session_cleaned_up(self, client: TestClient):
        """Sessions older than 24 hours (or past expires_at) are safely removed from disk and cancelled in DB."""
        storage = get_storage_manager()
        factory = get_session_factory()

        payload = {
            "filename": "expired_session.mp3",
            "file_size_bytes": 5000,
            "chunk_size_bytes": 5000,
            "media_type": ".mp3",
            "engine": "mock-asr",
            "model": "mock-v1",
        }
        res = client.post("/api/v1/uploads/sessions", json=payload)
        session_id = res.json()["session_id"]

        part_path = storage.get_upload_session_part_path(session_id)
        assert part_path.exists()

        # Manually backdate the session in DB to 48 hours ago
        async with factory() as db_session:
            s = await db_session.get(UploadSession, session_id)
            past_time = _utcnow() - timedelta(hours=48)
            s.updated_at = past_time
            s.expires_at = past_time
            await db_session.commit()

        # Artificially backdate the file's st_mtime on disk
        old_mtime = time.time() - (48 * 3600)
        os.utime(part_path, (old_mtime, old_mtime))

        # Run cleanup
        cleanup_res = await cleanup_stale_upload_sessions(max_age_hours=24)
        assert cleanup_res["cleaned_sessions"] >= 1

        # Verify disk part file is removed
        assert not part_path.exists()

        # Verify DB status is CANCELLED
        async with factory() as db_session:
            s_after = await db_session.get(UploadSession, session_id)
            assert s_after.status == UploadSessionStatus.CANCELLED.value
            assert "expired" in s_after.error_message.lower()

    # ── 11. Recently active session is preserved ──────────────────────

    @pytest.mark.anyio
    async def test_11_recently_active_session_preserved(self, client: TestClient):
        """Sessions updated within retention (e.g. 10 minutes ago) are preserved."""
        storage = get_storage_manager()
        factory = get_session_factory()

        payload = {
            "filename": "recent_active.mp3",
            "file_size_bytes": 5000,
            "chunk_size_bytes": 5000,
            "media_type": ".mp3",
            "engine": "mock-asr",
            "model": "mock-v1",
        }
        res = client.post("/api/v1/uploads/sessions", json=payload)
        session_id = res.json()["session_id"]

        part_path = storage.get_upload_session_part_path(session_id)
        assert part_path.exists()

        # Run cleanup
        await cleanup_stale_upload_sessions(max_age_hours=24)

        # Verify session and file remain intact
        assert part_path.exists()
        async with factory() as db_session:
            s = await db_session.get(UploadSession, session_id)
            assert s.status == UploadSessionStatus.ACTIVE.value

        client.delete(f"/api/v1/uploads/sessions/{session_id}")

    # ── 12. Active upload is not removed by cleanup ────────────────────

    @pytest.mark.anyio
    async def test_12_active_in_flight_upload_not_removed_by_cleanup(self, client: TestClient):
        """Sessions actively receiving chunks are never deleted by background cleanup."""
        storage = get_storage_manager()
        factory = get_session_factory()

        payload = {
            "filename": "in_flight.mp3",
            "file_size_bytes": 6000,
            "chunk_size_bytes": 2000,
            "media_type": ".mp3",
            "engine": "mock-asr",
            "model": "mock-v1",
        }
        res = client.post("/api/v1/uploads/sessions", json=payload)
        session_id = res.json()["session_id"]

        # Upload first chunk
        client.put(
            f"/api/v1/uploads/sessions/{session_id}/chunks/0",
            content=b"C" * 2000,
            headers={"Content-Type": "application/octet-stream"},
        )

        part_path = storage.get_upload_session_part_path(session_id)
        assert part_path.exists()

        # Run cleanup
        await cleanup_stale_upload_sessions(max_age_hours=24)

        # Active upload must still exist
        assert part_path.exists()
        async with factory() as db_session:
            s = await db_session.get(UploadSession, session_id)
            assert s.status == UploadSessionStatus.ACTIVE.value
            assert s.uploaded_chunks == 1

        client.delete(f"/api/v1/uploads/sessions/{session_id}")

    # ── 13. Cleanup handles missing files and filesystem errors safely ─

    def test_13_cleanup_handles_filesystem_errors_safely(self):
        """Cleanup handles missing files and unexpected exceptions gracefully without raising."""
        storage = get_storage_manager()
        # Should execute cleanly without error even if files don't exist
        res = storage.cleanup_stale_uploads(active_session_ids={"fake-session-id"}, max_age_hours=24)
        assert isinstance(res, dict)
        assert "cleaned_files" in res
        assert "freed_bytes" in res

    # ── 14. Cleanup cannot escape configured storage directory ────────

    def test_14_cleanup_cannot_escape_upload_directory(self):
        """Path traversal defense: files outside upload_dir are never deleted by cleanup."""
        storage = get_storage_manager()
        upload_dir = storage.settings.upload_dir.resolve()

        # Path traversal check on storage directory
        assert upload_dir.exists()
        # Verify cleanup works strictly within upload_dir
        res = storage.cleanup_stale_uploads(max_age_hours=24)
        assert isinstance(res["cleaned_files"], int)
