"""
Transcription jobs and transcript management API endpoints.

Handles:
- Chunked audio/video streaming upload
- Job queue management (list, retrieve, cancel, resume, delete)
- Transcript retrieval and manual editing
- Multi-format document export (DOCX, TXT, JSON, SRT, VTT)
- Real-time WebSocket progress updates
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from pathlib import Path
import subprocess
from typing import Any
import uuid

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
    status,
)
from fastapi.responses import FileResponse
from sqlalchemy import delete, desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.config import get_settings
from app.database import get_db_session
from app.export.docx_exporter import export_to_docx
from app.export.json_exporter import export_to_json
from app.export.srt_exporter import export_to_srt
from app.export.txt_exporter import export_to_txt
from app.export.vtt_exporter import export_to_vtt
from app.models.db_models import (
    AudioChunk,
    ChunkStatus,
    CorrectionRun,
    CorrectionSuggestion,
    JobStatus,
    Transcript,
    TranscriptionJob,
    TranscriptionMode,
    TranscriptRevision,
)
from app.engines.registry import get_engine_registry
from app.models.schemas import (
    VALID_AUDIO_DELIVERABLE_FORMATS,
    VALID_COMPUTE_DEVICES,
    VALID_PROCESSING_MODES,
    VALID_RESOURCE_PROFILES,
    AudioChunkResponse,
    CorrectionRunDetailResponse,
    CorrectionRunResponse,
    CorrectionStartRequest,
    CorrectionStatusResponse,
    CorrectionSuggestionResponse,
    MediaProbeResponse,
    TranscriptResponse,
    TranscriptRevisionResponse,
    TranscriptUpdate,
    TranscriptionJobDetail,
    TranscriptionJobList,
    TranscriptionJobSummary,
)
from app.services.ai_correction import AITranscriptCorrectionService
from app.services.storage_manager import get_storage_manager
from app.utils.ffmpeg_utils import probe_media_deep
from app.utils.file_utils import sanitize_filename, validate_upload_extension
from app.workers.task_worker import get_transcription_worker

logger = logging.getLogger(__name__)

router = APIRouter(prefix="", tags=["transcriptions"])


# ── WebSocket Connection Manager ─────────────────────────────────────


class ConnectionManager:
    """Manages active WebSocket connections per job."""

    def __init__(self) -> None:
        self.active_connections: dict[str, set[WebSocket]] = {}

    async def connect(self, job_id: str, websocket: WebSocket) -> None:
        await websocket.accept()
        if job_id not in self.active_connections:
            self.active_connections[job_id] = set()
        self.active_connections[job_id].add(websocket)
        logger.debug("Client connected to WS for job %s", job_id)

    def disconnect(self, job_id: str, websocket: WebSocket) -> None:
        if job_id in self.active_connections:
            self.active_connections[job_id].discard(websocket)
            if not self.active_connections[job_id]:
                del self.active_connections[job_id]
        logger.debug("Client disconnected from WS for job %s", job_id)

    async def broadcast(self, job_id: str, data: dict) -> None:
        if job_id not in self.active_connections:
            return
        dead_connections = set()
        for connection in self.active_connections[job_id]:
            try:
                await connection.send_json(data)
            except Exception:
                dead_connections.add(connection)
        for dead in dead_connections:
            self.disconnect(job_id, dead)


ws_manager = ConnectionManager()


# Register worker progress callback to pipe events to WebSocket clients
def _on_worker_progress(event: dict) -> None:
    job_id = event.get("job_id")
    if job_id:
        try:
            # Use main asyncio event loop to broadcast
            loop = asyncio.get_event_loop()
            if loop.is_running():
                asyncio.run_coroutine_threadsafe(ws_manager.broadcast(job_id, event), loop)
        except RuntimeError:
            pass


get_transcription_worker().register_progress_callback(_on_worker_progress)


# ── Transcription Job Endpoints ──────────────────────────────────────


@router.post("/transcriptions", response_model=TranscriptionJobSummary, status_code=status.HTTP_201_CREATED)
async def create_transcription_job(
    file: UploadFile = File(..., description="Audio or video media recording"),
    engine: str = Form("qwen-cleo", description="ASR engine: qwen-cleo, qwen3-asr, faster-whisper, mock-asr"),
    model: str = Form("mohammedaly22/QwenCleo-ASR", description="Model name or repository ID"),
    device: str = Form("auto", description="Compute device: auto, cuda, or cpu"),
    mode: str = Form("clean", description="Presentation mode: clean or verbatim"),
    processing_mode: str = Form("transcript_only", description="Smart processing mode: transcript_only, audio_only, audio_and_transcript"),
    output_audio_format: str | None = Form(None, description="Output audio format for deliverables: mp3, wav, m4a"),
    selected_audio_stream_index: int = Form(0, description="Audio stream index to process"),
    resource_profile: str = Form("balanced", description="Resource profile: low, balanced, performance"),
    session: AsyncSession = Depends(get_db_session),
) -> TranscriptionJobSummary:
    """
    Upload a media recording and enqueue it for processing.
    Saves file incrementally to disk without loading into RAM.
    """
    if processing_mode not in VALID_PROCESSING_MODES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Invalid processing mode '{processing_mode}'. Supported: {sorted(VALID_PROCESSING_MODES)}",
        )

    if resource_profile not in VALID_RESOURCE_PROFILES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Invalid resource profile '{resource_profile}'. Supported: {sorted(VALID_RESOURCE_PROFILES)}",
        )

    if output_audio_format and output_audio_format.lower() not in VALID_AUDIO_DELIVERABLE_FORMATS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Invalid output audio format '{output_audio_format}'. Supported: {sorted(VALID_AUDIO_DELIVERABLE_FORMATS)}",
        )

    # 0. ASR parameters validation (only required when transcription is performed)
    if processing_mode != "audio_only":
        registry = get_engine_registry()
        if not registry.is_valid_engine(engine) or engine == "string":
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Invalid ASR engine '{engine}'. Supported engines: {sorted(registry.list_engine_ids())}",
            )

        if device not in VALID_COMPUTE_DEVICES or device == "string":
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Invalid compute device '{device}'. Supported devices: {sorted(VALID_COMPUTE_DEVICES)}",
            )

        if mode not in {"clean", "verbatim"}:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Invalid transcription mode '{mode}'. Supported modes: ['clean', 'verbatim']",
            )

        if not model or model == "string":
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Model parameter cannot be empty or 'string'.",
            )

        if not registry.is_valid_model_for_engine(engine, model):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Model '{model}' is not compatible with engine '{engine}'.",
            )

    storage = get_storage_manager()

    # 1. Stream file to disk incrementally
    file_path, original_filename, internal_filename, file_size = await storage.save_upload_stream(file)

    # 2. Create database job record
    job = TranscriptionJob(
        original_filename=original_filename,
        internal_filename=internal_filename,
        file_path=str(file_path),
        file_size=file_size,
        media_type=Path(original_filename).suffix.lower(),
        selected_engine=engine,
        selected_model=model,
        selected_device=device,
        selected_mode=mode,
        processing_mode=processing_mode,
        output_audio_format=output_audio_format.lower() if output_audio_format else "mp3",
        selected_audio_stream_index=selected_audio_stream_index,
        resource_profile=resource_profile,
        status=JobStatus.QUEUED.value,
        current_stage="queued",
        progress_percentage=0.0,
    )
    session.add(job)
    await session.commit()
    await session.refresh(job)

    # 3. Enqueue to background worker
    worker = get_transcription_worker()
    worker.enqueue_job(job.id)

    return TranscriptionJobSummary.model_validate(job)


@router.get("/transcriptions", response_model=TranscriptionJobList)
async def list_transcriptions(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    status_filter: str | None = Query(None, alias="status"),
    session: AsyncSession = Depends(get_db_session),
) -> TranscriptionJobList:
    """List all transcription jobs with pagination and optional status filter."""
    stmt = select(TranscriptionJob)
    if status_filter:
        stmt = stmt.where(TranscriptionJob.status == status_filter)

    count_stmt = select(func.count(TranscriptionJob.id))
    if status_filter:
        count_stmt = count_stmt.where(TranscriptionJob.status == status_filter)

    total_count = (await session.execute(count_stmt)).scalar() or 0

    offset = (page - 1) * page_size
    stmt = stmt.order_by(desc(TranscriptionJob.created_at)).offset(offset).limit(page_size)

    result = await session.execute(stmt)
    items = list(result.scalars().all())

    return TranscriptionJobList(
        items=[TranscriptionJobSummary.model_validate(item) for item in items],
        total=total_count,
        page=page,
        page_size=page_size,
    )


@router.get("/transcriptions/{job_id}", response_model=TranscriptionJobDetail)
async def get_transcription_job(
    job_id: str,
    session: AsyncSession = Depends(get_db_session),
) -> TranscriptionJobDetail:
    """Retrieve full details of a transcription job, including chunks and transcript."""
    stmt = (
        select(TranscriptionJob)
        .where(TranscriptionJob.id == job_id)
        .options(
            selectinload(TranscriptionJob.chunks),
            selectinload(TranscriptionJob.transcript),
        )
    )
    result = await session.execute(stmt)
    job = result.scalar_one_or_none()

    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Transcription job '{job_id}' not found",
        )

    return TranscriptionJobDetail.model_validate(job)


@router.post("/transcriptions/{job_id}/cancel")
async def cancel_transcription_job(
    job_id: str,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, str]:
    """Request immediate cancellation of a running or queued job."""
    job = await session.get(TranscriptionJob, job_id)
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job '{job_id}' not found",
        )

    if job.status in [JobStatus.COMPLETED.value, JobStatus.FAILED.value, JobStatus.CANCELLED.value]:
        return {"status": job.status, "message": "Job already concluded"}

    worker = get_transcription_worker()
    worker.cancel_job(job_id)

    job.status = JobStatus.CANCELLED.value
    job.current_stage = "cancelled"
    await session.commit()

    return {"status": "cancelled", "message": "Job cancellation requested"}


@router.post("/transcriptions/{job_id}/resume")
async def resume_transcription_job(
    job_id: str,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, str]:
    """Resume an interrupted, cancelled, or failed transcription job."""
    job = await session.get(TranscriptionJob, job_id)
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job '{job_id}' not found",
        )

    job.status = JobStatus.QUEUED.value
    job.current_stage = "queued_for_resume"
    job.error_message = None
    job.failed_chunks = 0

    # Reset any previously failed chunks to pending so they can be re-transcribed
    from sqlalchemy import update
    await session.execute(
        update(AudioChunk)
        .where(AudioChunk.job_id == job_id, AudioChunk.status == ChunkStatus.FAILED.value)
        .values(status=ChunkStatus.PENDING.value, error_message=None)
    )
    await session.commit()

    worker = get_transcription_worker()
    worker.enqueue_job(job_id)

    return {"status": "queued", "message": f"Job '{job_id}' enqueued for resumed processing"}


@router.post("/transcriptions/{job_id}/pause")
async def pause_transcription_job(
    job_id: str,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, str]:
    """Request a safe pause at chunk boundary for a running or queued job."""
    job = await session.get(TranscriptionJob, job_id)
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job '{job_id}' not found",
        )

    if job.status in [JobStatus.COMPLETED.value, JobStatus.FAILED.value, JobStatus.CANCELLED.value]:
        return {"status": job.status, "message": "Job already concluded"}

    worker = get_transcription_worker()
    worker.pause_job(job_id)

    job.status = JobStatus.PAUSED.value
    job.current_stage = "paused"
    await session.commit()

    return {"status": "paused", "message": f"Job '{job_id}' flagged for pause at safe chunk boundary"}


@router.delete("/transcriptions/{job_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_transcription_job(
    job_id: str,
    session: AsyncSession = Depends(get_db_session),
) -> None:
    """Delete a transcription job, its transcript, chunks, and uploaded file."""
    job = await session.get(TranscriptionJob, job_id)
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job '{job_id}' not found",
        )

    # Cancel if running
    worker = get_transcription_worker()
    worker.cancel_job(job_id)

    # Delete original upload file safely
    try:
        p = Path(job.file_path)
        if p.exists() and p.is_file():
            p.unlink(missing_ok=True)
    except Exception as exc:
        logger.warning("Could not delete file %s: %s", job.file_path, exc)

    # Delete processing dir
    storage = get_storage_manager()
    storage.cleanup_processing_dir(job_id)

    # Cascade delete in DB
    await session.delete(job)
    await session.commit()


# ── Media Playback Streaming Endpoint ────────────────────────────────


@router.get("/transcriptions/{job_id}/media")
async def get_transcription_media_endpoint(
    job_id: str,
    session: AsyncSession = Depends(get_db_session),
) -> FileResponse:
    """
    Safely stream the media recording for playback without exposing arbitrary filesystem paths.
    Enforces upload directory boundary validation.
    """
    job = await session.get(TranscriptionJob, job_id)
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job '{job_id}' not found",
        )

    storage = get_storage_manager()
    p = Path(job.file_path)

    # Protect against path traversal: ensure file is inside upload_dir
    try:
        p.resolve().relative_to(storage.settings.upload_dir.resolve())
    except ValueError:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    if not p.exists() or not p.is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Media file not found on disk")

    mime_map = {
        ".mp3": "audio/mpeg",
        ".wav": "audio/wav",
        ".m4a": "audio/mp4",
        ".aac": "audio/aac",
        ".flac": "audio/flac",
        ".ogg": "audio/ogg",
        ".opus": "audio/ogg",
        ".mp4": "video/mp4",
        ".webm": "video/webm",
        ".mkv": "video/x-matroska",
        ".mov": "video/quicktime",
        ".avi": "video/x-msvideo",
    }
    media_type = mime_map.get(p.suffix.lower(), "application/octet-stream")

    return FileResponse(
        path=p,
        media_type=media_type,
        filename=job.original_filename,
    )


@router.get("/transcriptions/{job_id}/audio")
async def get_transcription_audio_endpoint(
    job_id: str,
    session: AsyncSession = Depends(get_db_session),
) -> FileResponse:
    """
    Download the exported audio deliverable file for AUDIO_ONLY and AUDIO_AND_TRANSCRIPT jobs.
    """
    job = await session.get(TranscriptionJob, job_id)
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job '{job_id}' not found",
        )

    if not job.output_audio_path:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No audio deliverable exists for job '{job_id}'. Processing mode was '{job.processing_mode}'.",
        )

    p = Path(job.output_audio_path)
    if not p.exists() or not p.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Audio deliverable file not found on disk.",
        )

    storage = get_storage_manager()
    # Validate path security: ensure inside exports or uploads directory
    try:
        resolved = p.resolve()
        export_dir = storage.settings.export_dir.resolve()
        upload_dir = storage.settings.upload_dir.resolve()
        is_safe = False
        try:
            resolved.relative_to(export_dir)
            is_safe = True
        except ValueError:
            pass
        if not is_safe:
            try:
                resolved.relative_to(upload_dir)
                is_safe = True
            except ValueError:
                pass
        if not is_safe:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")
    except Exception as exc:
        if isinstance(exc, HTTPException):
            raise
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    ext = p.suffix.lower()
    mime_map = {
        ".mp3": "audio/mpeg",
        ".wav": "audio/wav",
        ".m4a": "audio/mp4",
        ".aac": "audio/aac",
    }
    media_type = mime_map.get(ext, "application/octet-stream")
    clean_base = Path(job.original_filename).stem
    dl_filename = f"{clean_base}_audio{ext}"

    return FileResponse(
        path=p,
        media_type=media_type,
        filename=dl_filename,
    )


PROBE_CHUNK_SIZE = 1024 * 1024  # 1 MiB chunk buffer for memory-safe streaming


@router.post("/media/probe", response_model=MediaProbeResponse)
async def probe_media_file_endpoint(
    file: UploadFile = File(..., description="Audio or video file to inspect"),
) -> MediaProbeResponse:
    """
    Directly probe an uploaded audio or video file to extract stream metadata,
    duration, container, and audio track details prior to starting processing.

    Memory-safe implementation (Prompt 5.2B):
    - Incrementally streams upload payload to disk in 1 MiB chunks.
    - Python heap memory consumption is strictly O(1) (< 2 MiB peak RAM).
    - Enforces file extension validation, disk space checks, and max size limits.
    - Guarantees immediate cleanup of temporary disk files in finally block.
    - Handles timeouts and cancellations without leaking server paths or resources.
    """
    if not file.filename:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file must have a filename.",
        )

    clean_name = sanitize_filename(file.filename)
    try:
        file_ext = validate_upload_extension(clean_name)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=f"Unsupported media format: {exc}",
        )

    storage = get_storage_manager()
    settings = storage.settings
    max_bytes = settings.max_upload_size_bytes

    # 1. Determine expected file size reliably for early preflight validation
    expected_size: int | None = None
    if file.size is not None and file.size > 0:
        expected_size = file.size
    else:
        try:
            file.file.seek(0, 2)
            pos = file.file.tell()
            file.file.seek(0)
            if pos > 0:
                expected_size = pos
        except Exception:
            pass

    if expected_size is not None:
        if expected_size == 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Uploaded file is empty (0 bytes).",
            )
        if expected_size > max_bytes:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail=(
                    f"File size ({expected_size / (1024 * 1024):.1f} MiB) exceeds "
                    f"maximum allowed upload size of {settings.max_upload_size_mb} MiB."
                ),
            )

    # 2. Dynamic Dual-Volume Disk Preflight Check (Prompt 5.2B.2)
    # Validates required capacity across both Starlette spool volume and upload volume.
    required_disk_bytes = expected_size if expected_size is not None else (50 * 1024 * 1024)
    required_disk_bytes = max(required_disk_bytes, 10 * 1024 * 1024)

    try:
        storage.check_probe_disk_space(
            expected_bytes=required_disk_bytes,
            safety_margin_bytes=settings.upload_safety_margin_bytes,
            current_reservation=required_disk_bytes,
        )
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning("Dual-volume disk check failed during media probe: %s", exc)

    probe_id = uuid.uuid4().hex[:12]
    tmp_path = settings.upload_dir / f"probe_{probe_id}{file_ext}"

    total_bytes = 0

    try:
        try:
            with open(tmp_path, "wb") as dest:
                while True:
                    try:
                        chunk = await file.read(PROBE_CHUNK_SIZE)
                    except Exception as exc:
                        logger.warning("Upload streaming aborted for %s: %s", clean_name, exc)
                        raise HTTPException(
                            status_code=status.HTTP_400_BAD_REQUEST,
                            detail="Upload stream was interrupted or aborted by client.",
                        )
                    if not chunk:
                        break
                    total_bytes += len(chunk)
                    if total_bytes > max_bytes:
                        raise HTTPException(
                            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                            detail=(
                                f"File size exceeds maximum allowed upload size of "
                                f"{settings.max_upload_size_mb} MiB."
                            ),
                        )
                    try:
                        dest.write(chunk)
                    except OSError as exc:
                        logger.error("Disk write failed during probe for %s: %s", clean_name, exc)
                        raise HTTPException(
                            status_code=status.HTTP_507_INSUFFICIENT_STORAGE,
                            detail="Insufficient disk storage on server.",
                        )
        except HTTPException:
            raise
        except Exception as exc:
            logger.warning("File buffering failed for %s: %s", clean_name, exc)
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to buffer media file for inspection.",
            )

        if total_bytes == 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Uploaded file is empty (0 bytes).",
            )

        # Inspect media container & streams with FFprobe
        try:
            probe_res = probe_media_deep(tmp_path)
            return MediaProbeResponse(**probe_res)
        except subprocess.TimeoutExpired:
            logger.warning("FFprobe timed out while analyzing %s", clean_name)
            raise HTTPException(
                status_code=status.HTTP_504_GATEWAY_TIMEOUT,
                detail="Media analysis timed out (FFprobe exceeded time limit).",
            )
        except ValueError as exc:
            logger.warning("Media probe found no audio in %s: %s", clean_name, exc)
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="No audio stream found in media file.",
            )
        except Exception as exc:
            logger.warning("Media probe inspection failed for %s: %s", clean_name, exc)
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="FFprobe inspection failed: Invalid or corrupted media file.",
            )
    finally:
        # Guarantee cleanup of both UploadFile handle and temporary disk file
        try:
            await file.close()
        except Exception:
            pass
        try:
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)
        except Exception:
            pass


@router.get("/transcriptions/{job_id}/probe", response_model=MediaProbeResponse)
async def probe_job_media_endpoint(
    job_id: str,
    session: AsyncSession = Depends(get_db_session),
) -> MediaProbeResponse:
    """Inspect the media streams of an existing transcription job."""
    job = await session.get(TranscriptionJob, job_id)
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job '{job_id}' not found",
        )
    p = Path(job.file_path)
    if not p.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Media file not found on disk",
        )
    try:
        probe_res = probe_media_deep(p)
        return MediaProbeResponse(**probe_res)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"FFprobe failed: {exc}",
        )



# ── Transcript Editing Endpoints ─────────────────────────────────────


@router.get("/transcriptions/{job_id}/transcript", response_model=TranscriptResponse)
async def get_transcript_endpoint(
    job_id: str,
    session: AsyncSession = Depends(get_db_session),
) -> TranscriptResponse:
    """Retrieve raw, clean formatted, and user-edited transcript text."""
    stmt = select(Transcript).where(Transcript.job_id == job_id)
    result = await session.execute(stmt)
    transcript = result.scalar_one_or_none()

    if not transcript:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Transcript for job '{job_id}' not found or processing not complete",
        )

    return TranscriptResponse.model_validate(transcript)


@router.put("/transcriptions/{job_id}/transcript", response_model=TranscriptResponse)
async def update_transcript_endpoint(
    job_id: str,
    payload: TranscriptUpdate,
    session: AsyncSession = Depends(get_db_session),
) -> TranscriptResponse:
    """Update manually edited transcript text, preserving raw verbatim separately."""
    stmt = select(Transcript).where(Transcript.job_id == job_id)
    result = await session.execute(stmt)
    transcript = result.scalar_one_or_none()

    if not transcript:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Transcript for job '{job_id}' not found",
        )

    transcript.edited_text = payload.edited_text
    transcript.version += 1

    # Record historical revision for manual edit (Prompt 5.2A)
    session.add(
        TranscriptRevision(
            job_id=job_id,
            transcript_id=transcript.id,
            revision_type="manual_edit",
            text=payload.edited_text,
            version=transcript.version,
            comment="Manual user edit in editor",
        )
    )

    await session.commit()
    await session.refresh(transcript)

    return TranscriptResponse.model_validate(transcript)


@router.get("/transcriptions/{job_id}/glossary/suggestions")
async def get_glossary_suggestions_endpoint(
    job_id: str,
    session: AsyncSession = Depends(get_db_session),
) -> dict:
    """
    Scan transcript for technical terminology suggestions using conservative boundary matching.
    Preserves raw ASR transcript intact.
    """
    from app.services.technical_glossary import TechnicalGlossaryService

    stmt = select(Transcript).where(Transcript.job_id == job_id)
    result = await session.execute(stmt)
    transcript = result.scalar_one_or_none()
    if not transcript:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Transcript for job '{job_id}' not found",
        )

    active_text = transcript.edited_text or transcript.formatted_text or transcript.raw_text or ""
    service = TechnicalGlossaryService()
    suggestions = service.find_suggestions(active_text)
    return {
        "job_id": job_id,
        "text_length": len(active_text),
        "suggestions_count": len(suggestions),
        "suggestions": [
            {
                "canonical": s.canonical,
                "original": s.original,
                "start": s.start,
                "end": s.end,
                "confidence": s.confidence,
                "category": s.category,
            }
            for s in suggestions
        ],
    }


@router.post("/transcriptions/{job_id}/glossary/apply")
async def apply_glossary_suggestions_endpoint(
    job_id: str,
    payload: dict,
    session: AsyncSession = Depends(get_db_session),
) -> dict:
    """
    Apply user-confirmed technical term suggestions to edited_text, keeping raw_text intact.
    """
    from app.services.technical_glossary import TechnicalGlossaryService

    stmt = select(Transcript).where(Transcript.job_id == job_id)
    result = await session.execute(stmt)
    transcript = result.scalar_one_or_none()
    if not transcript:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Transcript for job '{job_id}' not found",
        )

    confirmed = payload.get("confirmed_suggestions", [])
    active_text = transcript.edited_text or transcript.formatted_text or transcript.raw_text or ""
    service = TechnicalGlossaryService()
    corrected = service.apply_confirmed_corrections(active_text, confirmed)

    transcript.edited_text = corrected
    transcript.version += 1
    await session.commit()
    await session.refresh(transcript)
    return {
        "job_id": job_id,
        "version": transcript.version,
        "corrected_text": corrected,
    }


# ── AI Transcript Correction Endpoints (Prompt 5.0) ──────────────────


@router.get("/transcriptions/correction-engine/status", response_model=CorrectionStatusResponse)
async def get_correction_engine_status_endpoint() -> dict:
    """
    Get the host capability status for AI transcript correction (Ollama / Local Rule Engine).
    """
    service = AITranscriptCorrectionService()
    return await service.get_engine_status()


@router.post("/transcriptions/{job_id}/correct", response_model=CorrectionRunResponse)
async def start_ai_correction_endpoint(
    job_id: str,
    payload: CorrectionStartRequest | None = None,
    session: AsyncSession = Depends(get_db_session),
) -> CorrectionRunResponse:
    """
    Start an independent AI post-ASR review run for a completed transcription.
    Preserves raw_text intact and populates suggestions for user review.
    """
    service = AITranscriptCorrectionService()
    provider = payload.provider if payload else "auto"
    model_name = payload.model_name if payload else None

    try:
        run = await service.start_correction_run(
            job_id=job_id,
            session=session,
            provider_name=provider,
            model_name=model_name,
        )
        return CorrectionRunResponse.model_validate(run)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Correction failed: {e}")


@router.get("/transcriptions/{job_id}/corrections", response_model=list[CorrectionRunResponse])
async def list_correction_runs_endpoint(
    job_id: str,
    session: AsyncSession = Depends(get_db_session),
) -> list[CorrectionRunResponse]:
    """
    List all historical AI correction runs for a transcription job.
    """
    stmt = (
        select(CorrectionRun)
        .where(CorrectionRun.job_id == job_id)
        .order_by(CorrectionRun.created_at.desc())
    )
    res = await session.execute(stmt)
    runs = res.scalars().all()
    return [CorrectionRunResponse.model_validate(r) for r in runs]


@router.get("/transcriptions/{job_id}/corrections/{run_id}", response_model=CorrectionRunDetailResponse)
async def get_correction_run_detail_endpoint(
    job_id: str,
    run_id: str,
    session: AsyncSession = Depends(get_db_session),
) -> CorrectionRunDetailResponse:
    """
    Get detailed correction suggestions and status for a specific correction run.
    """
    stmt = (
        select(CorrectionRun)
        .where(CorrectionRun.id == run_id, CorrectionRun.job_id == job_id)
        .options(selectinload(CorrectionRun.suggestions))
    )
    res = await session.execute(stmt)
    run = res.scalar_one_or_none()
    if not run:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Correction run '{run_id}' for job '{job_id}' not found.",
        )
    return CorrectionRunDetailResponse.model_validate(run)


@router.post(
    "/transcriptions/{job_id}/corrections/{run_id}/suggestions/{suggestion_id}/accept",
    response_model=CorrectionSuggestionResponse,
)
async def accept_correction_suggestion_endpoint(
    job_id: str,
    run_id: str,
    suggestion_id: str,
    session: AsyncSession = Depends(get_db_session),
) -> CorrectionSuggestionResponse:
    """
    Accept an individual AI suggestion, updating edited_text while keeping raw_text immutable.
    """
    service = AITranscriptCorrectionService()
    try:
        sug = await service.accept_suggestion(job_id, run_id, suggestion_id, session)
        return CorrectionSuggestionResponse.model_validate(sug)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


@router.post(
    "/transcriptions/{job_id}/corrections/{run_id}/suggestions/{suggestion_id}/reject",
    response_model=CorrectionSuggestionResponse,
)
async def reject_correction_suggestion_endpoint(
    job_id: str,
    run_id: str,
    suggestion_id: str,
    session: AsyncSession = Depends(get_db_session),
) -> CorrectionSuggestionResponse:
    """
    Reject an individual AI suggestion.
    """
    service = AITranscriptCorrectionService()
    try:
        sug = await service.reject_suggestion(job_id, run_id, suggestion_id, session)
        return CorrectionSuggestionResponse.model_validate(sug)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


@router.post("/transcriptions/{job_id}/corrections/{run_id}/accept-all")
async def accept_all_corrections_endpoint(
    job_id: str,
    run_id: str,
    exclude_suspicious: bool = Query(False),
    session: AsyncSession = Depends(get_db_session),
) -> dict:
    """
    Accept all pending suggestions for the specified run and apply to edited_text.
    """
    service = AITranscriptCorrectionService()
    try:
        count = await service.accept_all_suggestions(job_id, run_id, session, exclude_suspicious=exclude_suspicious)
        return {"job_id": job_id, "run_id": run_id, "accepted_count": count}
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))


@router.post("/transcriptions/{job_id}/corrections/{run_id}/revert")
async def revert_correction_run_endpoint(
    job_id: str,
    run_id: str,
    session: AsyncSession = Depends(get_db_session),
) -> dict:
    """
    Revert the transcript edited_text back to original raw_text.
    """
    service = AITranscriptCorrectionService()
    try:
        success = await service.revert_correction_run(job_id, run_id, session)
        return {"job_id": job_id, "run_id": run_id, "reverted": success}
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


@router.post("/transcriptions/{job_id}/corrections/{run_id}/accept-safe-only")
async def accept_safe_only_corrections_endpoint(
    job_id: str,
    run_id: str,
    session: AsyncSession = Depends(get_db_session),
) -> dict:
    """
    Accept only high-confidence, non-conflicting, non-overlapping suggestions without audio review flags.
    """
    service = AITranscriptCorrectionService()
    try:
        count = await service.accept_safe_only_suggestions(job_id, run_id, session)
        return {"job_id": job_id, "run_id": run_id, "accepted_count": count}
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))


@router.get("/transcriptions/{job_id}/revisions", response_model=list[TranscriptRevisionResponse])
async def list_transcript_revisions_endpoint(
    job_id: str,
    session: AsyncSession = Depends(get_db_session),
) -> list[TranscriptRevisionResponse]:
    """
    Retrieve all historical revisions and snapshots for a transcript (Prompt 5.2A).
    """
    stmt = (
        select(TranscriptRevision)
        .where(TranscriptRevision.job_id == job_id)
        .order_by(TranscriptRevision.version.asc())
    )
    res = await session.execute(stmt)
    revisions = res.scalars().all()
    return [TranscriptRevisionResponse.model_validate(r) for r in revisions]


@router.get("/transcriptions/{job_id}/revisions/{revision_id}", response_model=TranscriptRevisionResponse)
async def get_transcript_revision_endpoint(
    job_id: str,
    revision_id: str,
    session: AsyncSession = Depends(get_db_session),
) -> TranscriptRevisionResponse:
    """
    Retrieve a specific historical revision snapshot by ID.
    """
    stmt = select(TranscriptRevision).where(
        TranscriptRevision.id == revision_id,
        TranscriptRevision.job_id == job_id,
    )
    res = await session.execute(stmt)
    rev = res.scalar_one_or_none()
    if not rev:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Revision not found")
    return TranscriptRevisionResponse.model_validate(rev)


# ── Document Export Endpoints ────────────────────────────────────────


@router.get("/transcriptions/{job_id}/export")
async def export_transcription_endpoint(
    job_id: str,
    export_format: str = Query("docx", alias="format", pattern="^(docx|txt|json|srt|vtt)$"),
    text_source: str = Query("edited", pattern="^(edited|reviewed|formatted|raw|suggested)$"),
    session: AsyncSession = Depends(get_db_session),
) -> FileResponse:
    """
    Export transcript to DOCX, TXT, JSON, SRT, or VTT format.
    Supports Arabic RTL and English LTR runs.
    """
    stmt = (
        select(TranscriptionJob)
        .where(TranscriptionJob.id == job_id)
        .options(
            selectinload(TranscriptionJob.chunks),
            selectinload(TranscriptionJob.transcript),
        )
    )
    result = await session.execute(stmt)
    job = result.scalar_one_or_none()

    if not job or not job.transcript:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job '{job_id}' not found or has no completed transcript",
        )

    settings = get_settings()
    settings.export_dir.mkdir(parents=True, exist_ok=True)

    base_name = sanitize_filename(Path(job.original_filename).stem)
    out_file = settings.export_dir / f"{base_name}_{job_id[:8]}.{export_format}"

    # Select text according to Prompt 5.0 explicit sources
    if text_source == "raw":
        text_content = job.transcript.raw_text or ""
    elif text_source == "formatted":
        text_content = job.transcript.formatted_text or ""
    elif text_source == "suggested":
        service = AITranscriptCorrectionService()
        try:
            text_content = await service.compute_suggested_text(job_id, session)
        except ValueError as e:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Cannot export AI suggested transcript: {e}",
            )
    else:  # 'edited' or 'reviewed'
        text_content = job.transcript.edited_text or job.transcript.formatted_text or job.transcript.raw_text or ""

    metadata = {
        "filename": job.original_filename,
        "duration": f"{job.duration_seconds:.1f}s" if job.duration_seconds else "Unknown",
        "engine": job.selected_engine,
    }

    if export_format == "docx":
        export_to_docx(out_file, title=base_name, text_content=text_content, metadata=metadata)
        media_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    elif export_format == "txt":
        export_to_txt(out_file, title=base_name, text_content=text_content, metadata=metadata)
        media_type = "text/plain; charset=utf-8"
    elif export_format == "json":
        job_data = {
            "job_id": job.id,
            "filename": job.original_filename,
            "duration_seconds": job.duration_seconds,
            "engine": job.selected_engine,
            "model": job.selected_model,
            "raw_text": job.transcript.raw_text,
            "formatted_text": job.transcript.formatted_text,
            "edited_text": job.transcript.edited_text,
            "chunks": [
                {
                    "index": c.chunk_index,
                    "start": c.start_time,
                    "end": c.end_time,
                    "text": c.raw_text,
                }
                for c in job.chunks
            ],
        }
        export_to_json(out_file, job_data)
        media_type = "application/json; charset=utf-8"
    elif export_format in ("srt", "vtt"):
        # Select text source for subtitle cues
        # If user selected edited text (default when present), use edited chunk text if split-aligned, or fallback
        use_edited = bool(job.transcript.edited_text and text_source != "raw")
        chunks_data = []
        if use_edited and job.transcript.edited_text:
            edited_lines = [ln.strip() for ln in job.transcript.edited_text.splitlines() if ln.strip()]
            if len(edited_lines) == len(job.chunks):
                for i, c in enumerate(job.chunks):
                    chunks_data.append({"start_time": c.start_time, "end_time": c.end_time, "text": edited_lines[i]})
            else:
                for c in job.chunks:
                    chunks_data.append({"start_time": c.start_time, "end_time": c.end_time, "text": c.raw_text})
        else:
            for c in job.chunks:
                chunks_data.append({"start_time": c.start_time, "end_time": c.end_time, "text": c.raw_text})

        if export_format == "srt":
            export_to_srt(out_file, chunks_data)
            media_type = "application/x-subrip; charset=utf-8"
        else:
            export_to_vtt(out_file, chunks_data)
            media_type = "text/vtt; charset=utf-8"
    else:
        raise HTTPException(status_code=400, detail="Unsupported export format")

    return FileResponse(
        path=out_file,
        filename=f"{base_name}.{export_format}",
        media_type=media_type,
    )


# ── WebSocket Real-time Progress ─────────────────────────────────────


@router.websocket("/ws/transcriptions/{job_id}")
async def websocket_transcription_progress(websocket: WebSocket, job_id: str) -> None:
    """Stream live progress updates for a transcription job."""
    await ws_manager.connect(job_id, websocket)

    # Send current state immediately on connect
    try:
        from app.database import get_session_factory
        session_factory = get_session_factory()
        async with session_factory() as session:
            job = await session.get(TranscriptionJob, job_id)
            if job:
                await websocket.send_json({
                    "job_id": job.id,
                    "status": job.status,
                    "current_stage": job.current_stage,
                    "progress_percentage": job.progress_percentage,
                    "total_chunks": job.total_chunks,
                    "completed_chunks": job.completed_chunks,
                    "error_message": job.error_message,
                })
    except Exception as exc:
        logger.debug("Error sending initial WS state: %s", exc)

    try:
        while True:
            # Keep connection alive; client can send pings
            data = await websocket.receive_text()
            if data == "ping":
                await websocket.send_text("pong")
    except WebSocketDisconnect:
        ws_manager.disconnect(job_id, websocket)
    except Exception as exc:
        logger.debug("WebSocket error for job %s: %s", job_id, exc)
        ws_manager.disconnect(job_id, websocket)
