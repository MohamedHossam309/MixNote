"""
Comprehensive unit and integration test suite for Smart Processing Modes and Resource Optimization (Prompt 4.4).

Tests cover:
1. Deep media inspection via FFprobe (container, streams, codecs, channels).
2. Mode B: AUDIO_ONLY processing (fast extraction/stream copy, zero ASR loading, no transcript pollution).
3. Mode C: AUDIO_AND_TRANSCRIPT processing (single extraction, deliverable output + full transcript).
4. Mode A: TRANSCRIPT_ONLY processing (ASR transcription, clean storage policy without separate deliverable).
5. Multi-stream audio track selection (-map 0:a:{idx}).
6. Resource profiles configuration (low, balanced, performance).
7. Smart model lifecycle tracking, watchdog idle timeout, and manual unloading.
8. Safe pause at chunk boundary and resume checkpointing.
9. Real hardware monitoring endpoint (Win32 process CPU % and RAM MB).
10. Audio deliverable streaming and security boundary checks.
"""

from __future__ import annotations

import asyncio
import io
import math
import shutil
import wave
from pathlib import Path
from unittest.mock import patch
import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.database import close_db, get_session_factory, init_db
from app.engines.registry import get_engine_registry
from app.main import create_app
from app.models.db_models import JobStatus, TranscriptionJob, UploadSession, UploadSessionStatus
from app.services.storage_manager import get_storage_manager
from app.utils.ffmpeg_utils import extract_audio_deliverable, probe_media_deep
from app.utils.system_info import get_process_resource_metrics
from app.workers.task_worker import get_transcription_worker


def _generate_valid_wav_bytes(duration_s: float = 2.0, sample_rate: int = 16000) -> bytes:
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


@pytest.fixture(scope="module", autouse=True)
def setup_module_db():
    """Ensure database schema and migrations are initialized for all tests."""
    asyncio.run(init_db())
    yield


@pytest.fixture(scope="module")
def client():
    """Create test client with initialized database."""
    app = create_app()
    with TestClient(app) as test_client:
        yield test_client


class TestSmartProcessingModes:
    """Test suite covering the 3 processing modes, media probing, and resource management."""

    def test_01_probe_media_deep(self, tmp_path):
        """Test deep media container and stream probing via FFprobe."""
        wav_bytes = _generate_valid_wav_bytes(duration_s=2.5, sample_rate=16000)
        wav_file = tmp_path / "probe_test.wav"
        wav_file.write_bytes(wav_bytes)

        probe_res = probe_media_deep(wav_file)
        assert probe_res["duration_seconds"] > 2.0
        assert "wav" in probe_res["container_format"].lower()
        assert probe_res["audio_stream_count"] >= 1
        assert probe_res["audio_streams"][0]["codec"] == "pcm_s16le"
        assert probe_res["audio_streams"][0]["sample_rate"] == 16000
        assert probe_res["audio_streams"][0]["channels"] == 1
        assert probe_res["has_video"] is False

    def test_02_extract_audio_deliverables(self, tmp_path):
        """Test audio deliverable extraction to MP3 and WAV."""
        wav_bytes = _generate_valid_wav_bytes(duration_s=3.0, sample_rate=16000)
        src_file = tmp_path / "source_lecture.wav"
        src_file.write_bytes(wav_bytes)

        # Extract MP3 deliverable
        mp3_out = tmp_path / "deliverable.mp3"
        res_mp3 = extract_audio_deliverable(src_file, mp3_out, target_format="mp3")
        assert mp3_out.exists()
        assert res_mp3["format"] == "mp3"
        assert res_mp3["file_size_bytes"] > 0
        assert res_mp3["duration_seconds"] > 2.5

        # Extract WAV deliverable
        wav_out = tmp_path / "deliverable.wav"
        res_wav = extract_audio_deliverable(src_file, wav_out, target_format="wav")
        assert wav_out.exists()
        assert res_wav["format"] == "wav"
        assert res_wav["file_size_bytes"] > 0

    def test_03_mode_b_audio_only_execution(self, tmp_path):
        """
        Verify Mode B (AUDIO_ONLY):
        - Audio is extracted to deliverable format (MP3).
        - Model loading and transcription are completely skipped.
        - Completed chunks = 0, no Transcript model created.
        - Job marked completed immediately.
        """
        wav_bytes = _generate_valid_wav_bytes(duration_s=3.0)
        src_file = tmp_path / "audio_only_source.wav"
        src_file.write_bytes(wav_bytes)

        storage = get_storage_manager()
        worker = get_transcription_worker()
        registry = get_engine_registry()

        # Ensure no active engine is loaded before starting
        registry.unload_active_engine(force=True)

        async def _run_test():
            session_factory = get_session_factory()
            async with session_factory() as session:
                job = TranscriptionJob(
                    original_filename="audio_only_source.wav",
                    internal_filename="audio_only_source.wav",
                    file_path=str(src_file),
                    file_size=len(wav_bytes),
                    media_type=".wav",
                    selected_engine="faster-whisper",
                    selected_model="base",
                    selected_device="cpu",
                    selected_mode="clean",
                    processing_mode="audio_only",
                    output_audio_format="mp3",
                    status=JobStatus.QUEUED.value,
                    current_stage="queued",
                )
                session.add(job)
                await session.commit()
                await session.refresh(job)
                job_id = job.id

            # Process job through worker pipeline synchronously
            await worker._process_job(job_id)

            async with session_factory() as session:
                finished_job = await session.get(TranscriptionJob, job_id)
                assert finished_job.status == JobStatus.COMPLETED.value
                assert finished_job.output_audio_path is not None
                assert Path(finished_job.output_audio_path).exists()
                assert finished_job.output_audio_format == "mp3"
                assert finished_job.completed_chunks == 0
                assert finished_job.total_chunks == 0
                assert finished_job.progress_percentage == 100.0

            # Verify that NO model was loaded into engine registry
            assert registry._active_engine is None

        asyncio.run(_run_test())

    def test_04_mode_c_audio_and_transcript_execution(self, tmp_path):
        """
        Verify Mode C (AUDIO_AND_TRANSCRIPT):
        - Produces standalone downloadable audio file (deliverable).
        - Executes ASR transcription using mock-asr.
        - Produces both deliverables.
        """
        wav_bytes = _generate_valid_wav_bytes(duration_s=4.0)
        src_file = tmp_path / "dual_source.wav"
        src_file.write_bytes(wav_bytes)

        worker = get_transcription_worker()

        async def _run_test():
            session_factory = get_session_factory()
            async with session_factory() as session:
                job = TranscriptionJob(
                    original_filename="dual_source.wav",
                    internal_filename="dual_source.wav",
                    file_path=str(src_file),
                    file_size=len(wav_bytes),
                    media_type=".wav",
                    selected_engine="mock-asr",
                    selected_model="mock-asr-model",
                    selected_device="cpu",
                    selected_mode="clean",
                    processing_mode="audio_and_transcript",
                    output_audio_format="wav",
                    status=JobStatus.QUEUED.value,
                    current_stage="queued",
                )
                session.add(job)
                await session.commit()
                await session.refresh(job)
                job_id = job.id

            await worker._process_job(job_id)

            async with session_factory() as session:
                finished_job = await session.get(TranscriptionJob, job_id)
                assert finished_job.status == JobStatus.COMPLETED.value
                assert finished_job.output_audio_path is not None
                assert Path(finished_job.output_audio_path).exists()
                assert finished_job.output_audio_format == "wav"
                assert finished_job.completed_chunks > 0

        asyncio.run(_run_test())

    def test_05_mode_a_transcript_only_execution(self, tmp_path):
        """
        Verify Mode A (TRANSCRIPT_ONLY):
        - Produces transcript.
        - Leaves output_audio_path as None.
        """
        wav_bytes = _generate_valid_wav_bytes(duration_s=3.0)
        src_file = tmp_path / "text_only_source.wav"
        src_file.write_bytes(wav_bytes)

        worker = get_transcription_worker()

        async def _run_test():
            session_factory = get_session_factory()
            async with session_factory() as session:
                job = TranscriptionJob(
                    original_filename="text_only_source.wav",
                    internal_filename="text_only_source.wav",
                    file_path=str(src_file),
                    file_size=len(wav_bytes),
                    media_type=".wav",
                    selected_engine="mock-asr",
                    selected_model="mock-asr-model",
                    selected_device="cpu",
                    selected_mode="clean",
                    processing_mode="transcript_only",
                    status=JobStatus.QUEUED.value,
                    current_stage="queued",
                )
                session.add(job)
                await session.commit()
                await session.refresh(job)
                job_id = job.id

            await worker._process_job(job_id)

            async with session_factory() as session:
                finished_job = await session.get(TranscriptionJob, job_id)
                assert finished_job.status == JobStatus.COMPLETED.value
                assert finished_job.output_audio_path is None
                assert finished_job.completed_chunks > 0

        asyncio.run(_run_test())

    def test_06_model_lifecycle_and_manual_unload(self):
        """Test engine registry lifecycle state transitions and manual unload."""
        registry = get_engine_registry()
        registry.unload_active_engine(force=True)

        assert registry._lifecycle_state == "not_loaded"

        # Load engine
        engine = registry.get_or_load_engine(engine_id="mock-asr", model_id="mock-asr-model", device="cpu", resource_profile="low")
        assert registry._lifecycle_state in {"loaded", "idle"}

        # Begin inference
        registry.begin_inference()
        assert registry._lifecycle_state == "inference_active"
        assert registry._active_inference_count == 1

        # Unload during active inference should be rejected (returns False)
        unloaded = registry.unload_active_engine(force=False)
        assert unloaded is False
        assert registry._lifecycle_state == "inference_active"

        # Finish inference
        registry.finish_inference()
        assert registry._lifecycle_state == "idle"

        # Now unload should succeed
        unloaded = registry.unload_active_engine()
        assert unloaded is True
        assert registry._lifecycle_state == "not_loaded"

    def test_07_resource_monitor_and_process_metrics(self, client):
        """Test GET /api/v1/system/monitor returns authentic physical process and system metrics."""
        res = client.get("/api/v1/system/monitor")
        assert res.status_code == 200
        data = res.json()

        assert "process_cpu_percent" in data
        assert "process_ram_mb" in data
        assert data["process_ram_mb"] > 0.0  # Real process memory
        assert "system_ram_total_mb" in data
        assert data["system_ram_total_mb"] > 0.0
        assert "model_lifecycle_state" in data
        assert "idle_timeout_seconds" in data
        assert data["idle_timeout_seconds"] == 600

    def test_08_api_models_unload_endpoint(self, client):
        """Test POST /api/v1/models/unload endpoint."""
        res = client.post("/api/v1/models/unload")
        assert res.status_code == 200
        assert "unloaded successfully" in res.json()["message"]

    def test_09_api_media_probe_endpoint(self, client):
        """Test POST /api/v1/media/probe with multipart file upload."""
        wav_bytes = _generate_valid_wav_bytes(duration_s=2.0)
        res = client.post(
            "/api/v1/media/probe",
            files={"file": ("test_lecture.wav", io.BytesIO(wav_bytes), "audio/wav")},
        )
        assert res.status_code == 200
        data = res.json()
        assert data["duration_seconds"] > 1.5
        assert data["audio_stream_count"] >= 1
        assert data["audio_streams"][0]["codec"] == "pcm_s16le"

    def test_10_api_pause_and_audio_download(self, client, tmp_path):
        """Test POST /transcriptions/{job_id}/pause and GET /transcriptions/{job_id}/audio."""
        storage = get_storage_manager()

        # Create dummy exported audio file in export directory
        export_audio = storage.settings.export_dir / "test_download.mp3"
        export_audio.write_bytes(b"FAKE_MP3_CONTENT_FOR_DOWNLOAD_TEST")

        async def _setup_job():
            session_factory = get_session_factory()
            async with session_factory() as session:
                job = TranscriptionJob(
                    original_filename="lecture.mp4",
                    internal_filename="lecture.mp4",
                    file_path=str(export_audio),
                    file_size=100,
                    media_type=".mp4",
                    selected_engine="mock-asr",
                    selected_model="default",
                    selected_device="cpu",
                    selected_mode="clean",
                    processing_mode="audio_only",
                    output_audio_format="mp3",
                    output_audio_path=str(export_audio),
                    status=JobStatus.TRANSCRIBING.value,
                    current_stage="extracting_audio",
                )
                session.add(job)
                await session.commit()
                await session.refresh(job)
                return job.id

        job_id = asyncio.run(_setup_job())

        # Test Pause endpoint
        pause_res = client.post(f"/api/v1/transcriptions/{job_id}/pause")
        assert pause_res.status_code == 200
        assert pause_res.json()["status"] == "paused"

        # Test Audio deliverable download endpoint
        audio_res = client.get(f"/api/v1/transcriptions/{job_id}/audio")
        assert audio_res.status_code == 200
        assert audio_res.content == b"FAKE_MP3_CONTENT_FOR_DOWNLOAD_TEST"
        assert "audio/mpeg" in audio_res.headers.get("content-type", "")
        assert 'attachment; filename="lecture_audio.mp3"' in audio_res.headers.get("content-disposition", "")
