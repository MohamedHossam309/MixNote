"""
Persistent background worker for transcription jobs.

Features:
- Executes heavy audio processing and ASR inference in a dedicated background thread
- SQLite-backed state persistence
- Immediate persistence of completed chunks
- Safe cancellation between chunks
- Startup recovery: discovers interrupted jobs and resumes from the last completed chunk
- Pushes real-time progress updates to connected clients
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_session_factory
from app.engines.registry import get_engine_registry
from app.models.db_models import (
    AudioChunk,
    ChunkStatus,
    JobStatus,
    Transcript,
    TranscriptionJob,
)
from app.services.chunk_dedup import assemble_chunks_text
from app.services.segmenter import AudioSegmenter, get_audio_segmenter
from app.services.storage_manager import get_storage_manager
from app.services.text_formatter import format_clean, format_verbatim
from app.utils.ffmpeg_utils import (
    extract_audio_deliverable,
    extract_audio_segment,
    extract_audio_to_wav,
    probe_audio,
)

logger = logging.getLogger(__name__)

STOP_SENTINEL = "__STOP__"


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class TranscriptionWorker:
    """Dedicated background task worker running an event loop in a daemon thread."""

    def __init__(self) -> None:
        self.settings = get_settings()
        self.storage = get_storage_manager()
        self.segmenter = get_audio_segmenter()
        self.engine_registry = get_engine_registry()

        self._queue: asyncio.Queue[str] | None = None
        self._cancelled_jobs: set[str] = set()
        self._paused_jobs: set[str] = set()
        self._current_active_job_id: str | None = None
        self._running = False
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._progress_callbacks: list[Callable[[dict], None]] = []

    def register_progress_callback(self, cb: Callable[[dict], None]) -> None:
        self._progress_callbacks.append(cb)

    def notify_progress(self, event: dict) -> None:
        for cb in self._progress_callbacks:
            try:
                cb(event)
            except Exception as exc:
                logger.debug("Error in progress callback: %s", exc)

    def start(self) -> None:
        """Start the background worker thread."""
        if self._running:
            return
        self._running = True

        ready_event = threading.Event()

        def _thread_target():
            self._loop = asyncio.new_event_loop()
            asyncio.set_event_loop(self._loop)
            self._queue = asyncio.Queue()
            ready_event.set()
            try:
                self._loop.run_until_complete(self._worker_loop())
            finally:
                self._loop.close()

        self._thread = threading.Thread(target=_thread_target, daemon=True, name="MixNote-Worker")
        self._thread.start()
        ready_event.wait(timeout=5.0)
        logger.info("Transcription worker thread started")

    def stop(self) -> None:
        """Stop the background worker gracefully."""
        if not self._running:
            return
        self._running = False
        if self._loop is not None and self._loop.is_running() and self._queue is not None:
            self._loop.call_soon_threadsafe(self._queue.put_nowait, STOP_SENTINEL)
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        logger.info("Transcription worker stopped")

    def enqueue_job(self, job_id: str) -> None:
        """Enqueue a job ID for background processing."""
        self._paused_jobs.discard(job_id)
        self._cancelled_jobs.discard(job_id)
        if self._loop is not None and self._queue is not None:
            self._loop.call_soon_threadsafe(self._queue.put_nowait, job_id)
            logger.info("Job %s enqueued for processing", job_id)

    def cancel_job(self, job_id: str) -> None:
        """Request immediate cancellation of a job."""
        self._cancelled_jobs.add(job_id)
        self._paused_jobs.discard(job_id)
        logger.info("Job %s flagged for cancellation", job_id)

    def is_cancelled(self, job_id: str) -> bool:
        return job_id in self._cancelled_jobs

    def pause_job(self, job_id: str) -> None:
        """Flag an in-progress job for safe pausing at the next chunk boundary."""
        self._paused_jobs.add(job_id)
        logger.info("Job %s flagged for pause at safe boundary", job_id)

    def is_paused(self, job_id: str) -> bool:
        return job_id in self._paused_jobs

    def resume_job(self, job_id: str) -> None:
        """Resume a paused or interrupted job."""
        self._paused_jobs.discard(job_id)
        self._cancelled_jobs.discard(job_id)
        self.enqueue_job(job_id)

    def get_active_jobs_count(self) -> int:
        """Return the number of currently active or queued jobs."""
        count = 0
        if self._queue is not None:
            count += self._queue.qsize()
        if self._current_active_job_id is not None:
            count += 1
        return count

    async def _worker_loop(self) -> None:
        """Main worker queue consumer loop with periodic idle model unloading watchdog."""
        last_upload_cleanup = time.time()
        while self._running:
            if self._queue is None:
                break

            try:
                # Wait for next job with 15s timeout to allow watchdog to run
                job_id = await asyncio.wait_for(self._queue.get(), timeout=15.0)
            except asyncio.TimeoutError:
                # Watchdog: check if loaded ASR model has exceeded idle inactivity timeout
                try:
                    idle_sec = self.settings.model_idle_unload_minutes * 60
                    self.engine_registry.check_idle_timeout(idle_sec)
                except Exception as watchdog_err:
                    logger.debug("Idle watchdog check: %s", watchdog_err)

                # Periodic stale upload cleanup (every 1 hour) (Prompt 5.2D)
                now_ts = time.time()
                if now_ts - last_upload_cleanup > 3600:
                    last_upload_cleanup = now_ts
                    try:
                        from app.api.uploads import cleanup_stale_upload_sessions
                        await cleanup_stale_upload_sessions(max_age_hours=self.settings.upload_session_expiry_hours)
                    except Exception as upload_cleanup_err:
                        logger.debug("Periodic upload cleanup notice: %s", upload_cleanup_err)
                continue
            except Exception:
                break

            if job_id == STOP_SENTINEL:
                self._queue.task_done()
                break

            self._current_active_job_id = job_id
            try:
                await self._process_job(job_id)
            except Exception as exc:
                logger.error("Unexpected error processing job %s: %s", job_id, exc, exc_info=True)
            finally:
                self._current_active_job_id = None
                self._cancelled_jobs.discard(job_id)
                self._paused_jobs.discard(job_id)
                self._queue.task_done()

    async def _process_job(self, job_id: str) -> None:
        """Execute the full transcription pipeline for a single job."""
        session_factory = get_session_factory()

        async with session_factory() as session:
            # 1. Fetch job record
            job = await session.get(TranscriptionJob, job_id)
            if not job:
                logger.error("Job %s not found in database", job_id)
                return

            if self.is_cancelled(job_id):
                job.status = JobStatus.CANCELLED.value
                job.current_stage = "cancelled"
                await session.commit()
                self._emit_event(job_id, JobStatus.CANCELLED.value, "Job cancelled by user", 0.0)
                return

            logger.info("Starting processing pipeline for job %s ('%s')", job_id, job.original_filename)
            job.status = JobStatus.VALIDATING.value
            job.current_stage = "validating"
            job.started_at = _utcnow()
            await session.commit()
            self._emit_event(job_id, JobStatus.VALIDATING.value, "Validating media file", 5.0)

            job_proc_dir = self.storage.get_job_processing_dir(job_id)
            source_file = Path(job.file_path)
            processing_mode = getattr(job, "processing_mode", "transcript_only") or "transcript_only"
            audio_stream_idx = getattr(job, "selected_audio_stream_index", 0) or 0
            self.settings.export_dir.mkdir(parents=True, exist_ok=True)

            try:
                # ── MODE B: AUDIO_ONLY ───────────────────────────────────────
                if processing_mode == "audio_only":
                    target_fmt = getattr(job, "output_audio_format", "mp3") or "mp3"
                    deliverable_name = f"{Path(job.original_filename).stem}_{job_id[:8]}.{target_fmt}"
                    deliverable_path = self.settings.export_dir / deliverable_name

                    job.status = JobStatus.EXTRACTING_AUDIO.value
                    job.current_stage = "extracting_audio"
                    await session.commit()
                    self._emit_event(job_id, JobStatus.EXTRACTING_AUDIO.value, f"Extracting audio deliverable ({target_fmt.upper()})", 40.0)

                    audio_meta = await asyncio.to_thread(
                        extract_audio_deliverable,
                        input_path=source_file,
                        output_path=deliverable_path,
                        target_format=target_fmt,
                        audio_stream_index=audio_stream_idx,
                    )

                    job.output_audio_path = str(deliverable_path)
                    job.output_audio_format = target_fmt
                    job.output_audio_size = audio_meta["file_size_bytes"]
                    job.duration_seconds = audio_meta["duration_seconds"]
                    job.total_chunks = 0
                    job.completed_chunks = 0
                    job.failed_chunks = 0
                    job.status = JobStatus.COMPLETED.value
                    job.current_stage = "completed"
                    job.progress_percentage = 100.0
                    job.completed_at = _utcnow()
                    await session.commit()

                    self.storage.cleanup_processing_dir(job_id)
                    self._emit_event(
                        job_id,
                        JobStatus.COMPLETED.value,
                        f"Audio extracted successfully ({target_fmt.upper()})",
                        100.0,
                    )
                    logger.info("Audio-only job %s completed: %s (%.2f MB)", job_id, deliverable_name, audio_meta["file_size_bytes"] / 1048576)
                    return

                # ── MODE C: AUDIO_AND_TRANSCRIPT (Single Audio Preparation) ──
                if processing_mode == "audio_and_transcript":
                    target_fmt = getattr(job, "output_audio_format", "mp3") or "mp3"
                    deliverable_name = f"{Path(job.original_filename).stem}_{job_id[:8]}.{target_fmt}"
                    deliverable_path = self.settings.export_dir / deliverable_name

                    job.status = JobStatus.EXTRACTING_AUDIO.value
                    job.current_stage = "extracting_audio"
                    await session.commit()
                    self._emit_event(job_id, JobStatus.EXTRACTING_AUDIO.value, f"Extracting audio deliverable ({target_fmt.upper()})", 10.0)

                    audio_meta = await asyncio.to_thread(
                        extract_audio_deliverable,
                        input_path=source_file,
                        output_path=deliverable_path,
                        target_format=target_fmt,
                        audio_stream_index=audio_stream_idx,
                    )

                    job.output_audio_path = str(deliverable_path)
                    job.output_audio_format = target_fmt
                    job.output_audio_size = audio_meta["file_size_bytes"]
                    job.duration_seconds = audio_meta["duration_seconds"]
                    await session.commit()

                    # Single Audio Preparation: extract 16kHz mono WAV from the audio deliverable directly
                    # avoiding re-decoding video stream
                    extracted_wav_path = job_proc_dir / "audio_16k.wav"
                    if not extracted_wav_path.exists():
                        await asyncio.to_thread(
                            extract_audio_to_wav,
                            input_path=deliverable_path,
                            output_path=extracted_wav_path,
                            sample_rate=16000,
                            mono=True,
                            audio_stream_index=0,
                        )
                else:
                    # ── MODE A: TRANSCRIPT_ONLY ──────────────────────────────
                    job.status = JobStatus.EXTRACTING_AUDIO.value
                    job.current_stage = "extracting_audio"
                    await session.commit()
                    self._emit_event(job_id, JobStatus.EXTRACTING_AUDIO.value, "Extracting audio to 16kHz WAV", 10.0)

                    extracted_wav_path = job_proc_dir / "audio_16k.wav"
                    if not extracted_wav_path.exists():
                        await asyncio.to_thread(
                            extract_audio_to_wav,
                            input_path=source_file,
                            output_path=extracted_wav_path,
                            sample_rate=16000,
                            mono=True,
                            audio_stream_index=audio_stream_idx,
                        )

                probe_info = await asyncio.to_thread(probe_audio, extracted_wav_path)
                job.duration_seconds = probe_info.get("duration", 0.0)
                await session.commit()

                if self.is_cancelled(job_id):
                    job.status = JobStatus.CANCELLED.value
                    await session.commit()
                    return

                # 3. Audio segmentation
                job.status = JobStatus.SEGMENTING.value
                job.current_stage = "segmenting"
                await session.commit()
                self._emit_event(job_id, JobStatus.SEGMENTING.value, "Segmenting audio into speech chunks", 15.0)

                existing_chunks_query = await session.execute(
                    select(AudioChunk).where(AudioChunk.job_id == job_id).order_by(AudioChunk.chunk_index)
                )
                existing_chunks = list(existing_chunks_query.scalars().all())

                if not existing_chunks:
                    segment_boundaries = await asyncio.to_thread(
                        self.segmenter.plan_segments,
                        extracted_wav_path,
                    )
                    job.total_chunks = len(segment_boundaries)

                    for seg in segment_boundaries:
                        chunk_rec = AudioChunk(
                            job_id=job_id,
                            chunk_index=seg.chunk_index,
                            start_time=seg.start_time,
                            end_time=seg.end_time,
                            audio_path="",
                            status=ChunkStatus.PENDING.value,
                        )
                        session.add(chunk_rec)
                    await session.commit()

                    existing_chunks_query = await session.execute(
                        select(AudioChunk).where(AudioChunk.job_id == job_id).order_by(AudioChunk.chunk_index)
                    )
                    existing_chunks = list(existing_chunks_query.scalars().all())

                total_chunks = len(existing_chunks)
                job.total_chunks = total_chunks
                await session.commit()

                # 4. Load ASR Model (only when transcription is requested)
                job.status = JobStatus.LOADING_MODEL.value
                job.current_stage = "loading_model"
                await session.commit()
                self._emit_event(job_id, JobStatus.LOADING_MODEL.value, f"Loading model {job.selected_model}", 20.0)

                engine = await asyncio.to_thread(
                    self.engine_registry.get_or_load_engine,
                    engine_id=job.selected_engine,
                    model_id=job.selected_model,
                    device=job.selected_device,
                    resource_profile=getattr(job, "resource_profile", "balanced") or "balanced",
                )

                # 5. Transcribe chunks sequentially
                job.status = JobStatus.TRANSCRIBING.value
                job.current_stage = "transcribing"
                await session.commit()

                completed_count = 0
                failed_count = 0
                chunk_texts: list[str] = []
                chunks_output_dir = job_proc_dir / "chunks"
                chunks_output_dir.mkdir(parents=True, exist_ok=True)

                start_time_proc = time.time()

                for chunk in existing_chunks:
                    if self.is_cancelled(job_id):
                        job.status = JobStatus.CANCELLED.value
                        job.current_stage = "cancelled"
                        await session.commit()
                        self._emit_event(job_id, JobStatus.CANCELLED.value, "Job cancelled by user", 0.0)
                        return

                    if self.is_paused(job_id):
                        job.status = "paused"
                        job.current_stage = "paused"
                        await session.commit()
                        self._emit_event(
                            job_id=job_id,
                            status="paused",
                            stage=f"Processing paused at chunk {chunk.chunk_index}/{total_chunks}",
                            progress=job.progress_percentage,
                            total_chunks=total_chunks,
                            completed_chunks=completed_count,
                        )
                        logger.info("Job %s safely paused at chunk boundary %d", job_id, chunk.chunk_index)
                        return

                    if chunk.status == ChunkStatus.COMPLETED.value and chunk.raw_text is not None:
                        completed_count += 1
                        chunk_texts.append(chunk.raw_text)
                        continue

                    chunk_wav_path = chunks_output_dir / f"chunk_{chunk.chunk_index:05d}.wav"
                    if not chunk_wav_path.exists():
                        duration = chunk.end_time - chunk.start_time
                        from app.utils.ffmpeg_utils import extract_audio_segment
                        await asyncio.to_thread(
                            extract_audio_segment,
                            input_path=extracted_wav_path,
                            output_path=chunk_wav_path,
                            start_seconds=chunk.start_time,
                            duration_seconds=duration,
                        )

                    chunk.audio_path = str(chunk_wav_path)
                    chunk.status = ChunkStatus.PROCESSING.value
                    await session.commit()

                    try:
                        self.engine_registry.begin_inference()
                        trans_segments = await asyncio.to_thread(
                            engine.transcribe,
                            audio_path=chunk_wav_path,
                            language="ar",
                        )
                        chunk_text = " ".join([s.text for s in trans_segments if s.text]).strip()
                        chunk.raw_text = chunk_text
                        chunk.status = ChunkStatus.COMPLETED.value
                        chunk.processed_at = _utcnow()
                        completed_count += 1
                        chunk_texts.append(chunk_text)
                    except Exception as chunk_exc:
                        logger.warning("Chunk %d failed: %s", chunk.chunk_index, chunk_exc)
                        chunk.status = ChunkStatus.FAILED.value
                        chunk.error_message = str(chunk_exc)
                        chunk.retry_count += 1
                        failed_count += 1
                    finally:
                        self.engine_registry.finish_inference()

                    job.completed_chunks = completed_count
                    job.failed_chunks = failed_count
                    progress_pct = 20.0 + (70.0 * (completed_count / max(total_chunks, 1)))
                    job.progress_percentage = round(progress_pct, 1)
                    await session.commit()

                    elapsed = time.time() - start_time_proc
                    chunks_done = completed_count + failed_count
                    eta = None
                    if chunks_done > 1:
                        sec_per_chunk = elapsed / chunks_done
                        remaining_chunks = total_chunks - chunks_done
                        eta = round(sec_per_chunk * remaining_chunks, 1)

                    self._emit_event(
                        job_id=job_id,
                        status=JobStatus.TRANSCRIBING.value,
                        stage=f"Transcribing chunk {chunk.chunk_index + 1}/{total_chunks}",
                        progress=job.progress_percentage,
                        current_chunk=chunk.chunk_index,
                        total_chunks=total_chunks,
                        completed_chunks=completed_count,
                        eta=eta,
                    )

                # 6. Assemble transcript with boundary deduplication
                job.status = JobStatus.ASSEMBLING.value
                job.current_stage = "assembling"
                await session.commit()
                self._emit_event(job_id, JobStatus.ASSEMBLING.value, "Assembling and deduplicating chunks", 92.0)

                chunk_times = [(c.start_time, c.end_time) for c in existing_chunks if c.raw_text]
                raw_assembled_text = assemble_chunks_text(chunk_texts, chunk_times=chunk_times)

                # 7. Format transcript
                job.status = JobStatus.FORMATTING.value
                job.current_stage = "formatting"
                await session.commit()
                self._emit_event(job_id, JobStatus.FORMATTING.value, "Applying presentation formatting", 95.0)

                clean_text = format_clean(raw_assembled_text)
                verbatim_text = format_verbatim(raw_assembled_text)

                primary_formatted = verbatim_text if job.selected_mode == "verbatim" else clean_text

                # 8. Save transcript record
                existing_transcript = await session.execute(
                    select(Transcript).where(Transcript.job_id == job_id)
                )
                transcript_rec = existing_transcript.scalar_one_or_none()

                if transcript_rec is None:
                    transcript_rec = Transcript(
                        job_id=job_id,
                        raw_text=raw_assembled_text,
                        formatted_text=primary_formatted,
                        edited_text=primary_formatted,
                        version=1,
                    )
                    session.add(transcript_rec)
                else:
                    transcript_rec.raw_text = raw_assembled_text
                    transcript_rec.formatted_text = primary_formatted
                    transcript_rec.version += 1

                # 9. Clean up temporary chunks directory
                self.storage.cleanup_processing_dir(job_id)

                # 10. Mark Job Completed
                job.status = JobStatus.COMPLETED.value
                job.current_stage = "completed"
                job.progress_percentage = 100.0
                job.completed_at = _utcnow()
                await session.commit()

                self._emit_event(
                    job_id=job_id,
                    status=JobStatus.COMPLETED.value,
                    stage="Transcription completed successfully",
                    progress=100.0,
                    total_chunks=total_chunks,
                    completed_chunks=completed_count,
                )
                logger.info("Job %s completed successfully", job_id)

            except Exception as pipeline_exc:
                logger.error("Job %s failed in pipeline: %s", job_id, pipeline_exc, exc_info=True)
                job.status = JobStatus.FAILED.value
                job.current_stage = "failed"
                job.error_message = str(pipeline_exc)
                await session.commit()
                self._emit_event(
                    job_id=job_id,
                    status=JobStatus.FAILED.value,
                    stage="Job failed",
                    progress=job.progress_percentage,
                    error=str(pipeline_exc),
                )

    def _emit_event(
        self,
        job_id: str,
        status: str,
        stage: str,
        progress: float,
        current_chunk: int | None = None,
        total_chunks: int = 0,
        completed_chunks: int = 0,
        eta: float | None = None,
        error: str | None = None,
    ) -> None:
        event = {
            "job_id": job_id,
            "status": status,
            "current_stage": stage,
            "progress_percentage": progress,
            "total_chunks": total_chunks,
            "completed_chunks": completed_chunks,
            "current_chunk_index": current_chunk,
            "estimated_seconds_remaining": eta,
            "error_message": error,
        }
        self.notify_progress(event)

    async def recover_interrupted_jobs(self) -> None:
        """Application restart recovery."""
        session_factory = get_session_factory()
        async with session_factory() as session:
            interrupted_statuses = [
                JobStatus.VALIDATING.value,
                JobStatus.EXTRACTING_AUDIO.value,
                JobStatus.SEGMENTING.value,
                JobStatus.LOADING_MODEL.value,
                JobStatus.TRANSCRIBING.value,
                JobStatus.ASSEMBLING.value,
                JobStatus.FORMATTING.value,
            ]
            query = await session.execute(
                select(TranscriptionJob).where(TranscriptionJob.status.in_(interrupted_statuses))
            )
            interrupted_jobs = list(query.scalars().all())

            for job in interrupted_jobs:
                logger.info(
                    "Recovering interrupted job %s (was in stage '%s')",
                    job.id,
                    job.status,
                )
                await session.execute(
                    update(AudioChunk)
                    .where(AudioChunk.job_id == job.id, AudioChunk.status == ChunkStatus.PROCESSING.value)
                    .values(status=ChunkStatus.PENDING.value)
                )
                job.status = JobStatus.QUEUED.value
                job.current_stage = "queued_for_recovery"
                await session.commit()
                self.enqueue_job(job.id)


_worker: TranscriptionWorker | None = None


def get_transcription_worker() -> TranscriptionWorker:
    global _worker
    if _worker is None:
        _worker = TranscriptionWorker()
    return _worker
