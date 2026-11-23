"""
Resumable chunked upload API endpoints for large media files (up to 20 GB).
Supports 64 MB client chunk slicing via File.slice(), persistent session state,
resume after network disconnection or browser refresh, dynamic disk space checks,
and zero-copy atomic finalization.
"""

from __future__ import annotations

import logging
import math
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import (
    APIRouter,
    Depends,
    File,
    HTTPException,
    Request,
    UploadFile,
    status,
)
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.database import get_db_session
from app.engines.registry import get_engine_registry
from app.models.db_models import (
    JobStatus,
    TranscriptionJob,
    UploadSession,
    UploadSessionStatus,
)
from app.models.schemas import (
    VALID_COMPUTE_DEVICES,
    MediaProbeResponse,
    TranscriptionJobSummary,
    UploadChunkResponse,
    UploadSessionCreate,
    UploadSessionResponse,
)
from app.services.storage_manager import get_storage_manager
from app.utils.ffmpeg_utils import probe_media_deep
from app.utils.file_utils import sanitize_filename, validate_upload_extension
from app.workers.task_worker import get_transcription_worker

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/uploads", tags=["uploads"])


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


@router.post("/sessions", response_model=UploadSessionResponse, status_code=status.HTTP_201_CREATED)
async def create_upload_session(
    payload: UploadSessionCreate,
    session: AsyncSession = Depends(get_db_session),
) -> UploadSessionResponse:
    """
    Initiate a new resumable chunked upload session for large media files up to 20 GB.
    Validates file extension, upload size limits, engine parameters, and destination volume free disk space.
    """
    settings = get_settings()
    storage = get_storage_manager()
    registry = get_engine_registry()

    proc_mode = getattr(payload, "processing_mode", "transcript_only") or "transcript_only"
    if proc_mode not in {"transcript_only", "audio_only", "audio_and_transcript"}:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Invalid processing mode '{proc_mode}'. Supported: ['transcript_only', 'audio_only', 'audio_and_transcript']",
        )

    # 1. Validate ASR parameters upfront before accepting session (only required when transcription is requested)
    if proc_mode != "audio_only":
        if not registry.is_valid_engine(payload.engine) or payload.engine == "string":
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Invalid ASR engine '{payload.engine}'. Supported: {sorted(registry.list_engine_ids())}",
            )

        if payload.device not in VALID_COMPUTE_DEVICES or payload.device == "string":
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Invalid compute device '{payload.device}'. Supported: {sorted(VALID_COMPUTE_DEVICES)}",
            )

        if payload.mode not in {"clean", "verbatim"}:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Invalid transcription mode '{payload.mode}'. Supported: ['clean', 'verbatim']",
            )

        if not payload.model or payload.model == "string":
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Model parameter cannot be empty or 'string'.",
            )

        if not registry.is_valid_model_for_engine(payload.engine, payload.model):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Model '{payload.model}' is not compatible with engine '{payload.engine}'.",
            )

    # 2. Validate file extension and format
    clean_name = sanitize_filename(payload.filename)
    try:
        validate_upload_extension(clean_name)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=str(exc),
        )

    # 3. Validate file size against configured limit (default: 20480 MB = 20 GiB = 21,474,836,480 bytes)
    max_bytes = settings.max_upload_size_bytes
    if payload.file_size_bytes > max_bytes:
        max_gb = settings.max_upload_size_mb / 1024
        file_gb = payload.file_size_bytes / (1024**3)
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=(
                f"File size ({file_gb:.2f} GiB) exceeds maximum allowed upload size of "
                f"{settings.max_upload_size_mb} MiB ({max_gb:.1f} GiB)."
            ),
        )

    # 4. Check destination volume disk space dynamically with safety buffer
    storage.check_disk_space(
        required_bytes=payload.file_size_bytes,
        safety_margin_bytes=settings.upload_safety_margin_bytes,
    )

    # 5. Compute chunk metadata
    chunk_size = payload.chunk_size_bytes or settings.upload_chunk_size_bytes
    total_chunks = max(1, math.ceil(payload.file_size_bytes / chunk_size))
    expires_at = _utcnow() + timedelta(hours=settings.upload_session_expiry_hours)

    # 6. Create database record
    upload_session = UploadSession(
        original_filename=clean_name,
        file_size_bytes=payload.file_size_bytes,
        chunk_size_bytes=chunk_size,
        total_chunks=total_chunks,
        uploaded_chunks=0,
        uploaded_bytes=0,
        part_file_path="",  # will be assigned below
        selected_engine=payload.engine,
        selected_model=payload.model,
        selected_device=payload.device,
        selected_mode=payload.mode,
        processing_mode=proc_mode,
        output_audio_format=payload.output_audio_format or "mp3",
        selected_audio_stream_index=payload.selected_audio_stream_index or 0,
        resource_profile=payload.resource_profile or "balanced",
        status=UploadSessionStatus.ACTIVE.value,
        expires_at=expires_at,
    )
    session.add(upload_session)
    await session.commit()
    await session.refresh(upload_session)

    # 7. Initialize temporary .part file on disk
    part_path = storage.init_upload_part_file(upload_session.id)
    upload_session.part_file_path = str(part_path)
    await session.commit()
    await session.refresh(upload_session)

    logger.info(
        "Created upload session %s: file='%s', size=%d bytes (%.2f GB), chunks=%d (chunk_size=%d bytes)",
        upload_session.id,
        clean_name,
        payload.file_size_bytes,
        payload.file_size_bytes / (1024**3),
        total_chunks,
        chunk_size,
    )

    pct = 0.0
    return UploadSessionResponse(
        session_id=upload_session.id,
        original_filename=upload_session.original_filename,
        file_size_bytes=upload_session.file_size_bytes,
        chunk_size_bytes=upload_session.chunk_size_bytes,
        total_chunks=upload_session.total_chunks,
        uploaded_chunks=upload_session.uploaded_chunks,
        uploaded_bytes=upload_session.uploaded_bytes,
        next_chunk_index=upload_session.uploaded_chunks,
        progress_percentage=pct,
        status=upload_session.status,
        processing_mode=upload_session.processing_mode or "transcript_only",
        output_audio_format=upload_session.output_audio_format,
        selected_audio_stream_index=upload_session.selected_audio_stream_index or 0,
        resource_profile=upload_session.resource_profile or "balanced",
        error_message=upload_session.error_message,
        created_job_id=upload_session.created_job_id,
        created_at=upload_session.created_at,
        updated_at=upload_session.updated_at,
        expires_at=upload_session.expires_at,
    )


@router.get("/sessions/{session_id}", response_model=UploadSessionResponse)
async def get_upload_session(
    session_id: str,
    session: AsyncSession = Depends(get_db_session),
) -> UploadSessionResponse:
    """
    Query active upload session state and resume offset.
    Verifies actual on-disk .part file size to facilitate seamless recovery after browser refresh or network drops.
    """
    storage = get_storage_manager()
    upload_session = await session.get(UploadSession, session_id)
    if not upload_session:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Upload session '{session_id}' not found.",
        )

    # Synchronize with actual .part file on disk
    part_path = storage.get_upload_session_part_path(session_id)
    if part_path.exists():
        actual_disk_bytes = part_path.stat().st_size
        if upload_session.status in {UploadSessionStatus.ACTIVE.value, UploadSessionStatus.PAUSED.value, UploadSessionStatus.INTERRUPTED.value}:
            valid_chunks = min(upload_session.total_chunks, actual_disk_bytes // upload_session.chunk_size_bytes)
            if actual_disk_bytes == upload_session.file_size_bytes:
                valid_chunks = upload_session.total_chunks
            upload_session.uploaded_bytes = actual_disk_bytes
            upload_session.uploaded_chunks = valid_chunks
            await session.commit()
            await session.refresh(upload_session)

    pct = 0.0
    if upload_session.file_size_bytes > 0:
        pct = round((upload_session.uploaded_bytes / upload_session.file_size_bytes) * 100.0, 1)

    return UploadSessionResponse(
        session_id=upload_session.id,
        original_filename=upload_session.original_filename,
        file_size_bytes=upload_session.file_size_bytes,
        chunk_size_bytes=upload_session.chunk_size_bytes,
        total_chunks=upload_session.total_chunks,
        uploaded_chunks=upload_session.uploaded_chunks,
        uploaded_bytes=upload_session.uploaded_bytes,
        next_chunk_index=upload_session.uploaded_chunks,
        progress_percentage=min(pct, 100.0),
        status=upload_session.status,
        processing_mode=upload_session.processing_mode or "transcript_only",
        output_audio_format=upload_session.output_audio_format,
        selected_audio_stream_index=upload_session.selected_audio_stream_index or 0,
        resource_profile=upload_session.resource_profile or "balanced",
        error_message=upload_session.error_message,
        created_job_id=upload_session.created_job_id,
        created_at=upload_session.created_at,
        updated_at=upload_session.updated_at,
        expires_at=upload_session.expires_at,
    )


@router.put("/sessions/{session_id}/chunks/{chunk_index}", response_model=UploadChunkResponse)
async def upload_chunk(
    session_id: str,
    chunk_index: int,
    request: Request,
    chunk: UploadFile | None = File(None),
    session: AsyncSession = Depends(get_db_session),
) -> UploadChunkResponse:
    """
    Receive and incrementally append an individual upload chunk directly to the on-disk .part file.
    Supports both raw binary streaming and multipart form data chunks.
    Ensures sequential chunk ordering, size verification, and idempotent retry.
    """
    storage = get_storage_manager()
    upload_session = await session.get(UploadSession, session_id)
    if not upload_session:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Upload session '{session_id}' not found.",
        )

    if upload_session.status in {UploadSessionStatus.CANCELLED.value, UploadSessionStatus.COMPLETED.value}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot upload chunk to session with status '{upload_session.status}'.",
        )

    # Check chunk ordering
    if chunk_index < upload_session.uploaded_chunks:
        # Idempotent response for already-uploaded chunk (e.g. client retried after network glitch)
        pct = round((upload_session.uploaded_bytes / upload_session.file_size_bytes) * 100.0, 1)
        return UploadChunkResponse(
            session_id=session_id,
            chunk_index=chunk_index,
            chunk_bytes=0,
            uploaded_bytes=upload_session.uploaded_bytes,
            total_bytes=upload_session.file_size_bytes,
            uploaded_chunks=upload_session.uploaded_chunks,
            total_chunks=upload_session.total_chunks,
            next_chunk_index=upload_session.uploaded_chunks,
            progress_percentage=min(pct, 100.0),
            is_complete=(upload_session.uploaded_bytes == upload_session.file_size_bytes),
            status=upload_session.status,
        )

    if chunk_index > upload_session.uploaded_chunks:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Invalid chunk ordering: received chunk {chunk_index}, "
                f"expected chunk {upload_session.uploaded_chunks}."
            ),
        )

    # Read binary payload
    if chunk is not None:
        chunk_bytes = await chunk.read()
    else:
        chunk_bytes = await request.body()

    if not chunk_bytes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Chunk {chunk_index} is empty (0 bytes).",
        )

    # Validate chunk length
    start_byte = chunk_index * upload_session.chunk_size_bytes
    expected_chunk_size = min(
        upload_session.chunk_size_bytes,
        upload_session.file_size_bytes - start_byte,
    )
    if len(chunk_bytes) != expected_chunk_size:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Chunk {chunk_index} size mismatch: received {len(chunk_bytes)} bytes, "
                f"expected {expected_chunk_size} bytes."
            ),
        )

    # Append to disk directly without memory duplication
    new_total_bytes = storage.append_chunk_data(session_id, chunk_index, chunk_bytes)

    # Update session progress
    upload_session.uploaded_bytes = new_total_bytes
    upload_session.uploaded_chunks = chunk_index + 1
    upload_session.updated_at = _utcnow()
    upload_session.status = UploadSessionStatus.ACTIVE.value

    is_complete = (new_total_bytes == upload_session.file_size_bytes)
    await session.commit()
    await session.refresh(upload_session)

    pct = round((new_total_bytes / upload_session.file_size_bytes) * 100.0, 1)

    return UploadChunkResponse(
        session_id=session_id,
        chunk_index=chunk_index,
        chunk_bytes=len(chunk_bytes),
        uploaded_bytes=new_total_bytes,
        total_bytes=upload_session.file_size_bytes,
        uploaded_chunks=upload_session.uploaded_chunks,
        total_chunks=upload_session.total_chunks,
        next_chunk_index=upload_session.uploaded_chunks,
        progress_percentage=min(pct, 100.0),
        is_complete=is_complete,
        status=upload_session.status,
    )


@router.post("/sessions/{session_id}/finalize", response_model=TranscriptionJobSummary)
async def finalize_upload_session(
    session_id: str,
    session: AsyncSession = Depends(get_db_session),
) -> TranscriptionJobSummary:
    """
    Finalize a completed multi-chunk upload session:
    1. Verifies that all expected chunks and bytes were received.
    2. Probes media container and ensures an audio stream exists using FFprobe.
    3. Atomically promotes the .part file into the final upload path with zero storage copying.
    4. Creates the TranscriptionJob record and queues it to the background worker.
    """
    storage = get_storage_manager()
    upload_session = await session.get(UploadSession, session_id)
    if not upload_session:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Upload session '{session_id}' not found.",
        )

    if upload_session.status == UploadSessionStatus.COMPLETED.value and upload_session.created_job_id:
        job = await session.get(TranscriptionJob, upload_session.created_job_id)
        if job:
            return TranscriptionJobSummary.model_validate(job)

    if upload_session.uploaded_bytes != upload_session.file_size_bytes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Cannot finalize incomplete upload: received {upload_session.uploaded_bytes} of "
                f"{upload_session.file_size_bytes} bytes ({upload_session.uploaded_chunks}/"
                f"{upload_session.total_chunks} chunks)."
            ),
        )

    upload_session.status = UploadSessionStatus.VERIFYING.value
    await session.commit()

    # Finalize, validate media, and atomically rename file
    try:
        final_path, clean_orig_name, internal_name, actual_size = storage.finalize_part_file(
            session_id=session_id,
            original_filename=upload_session.original_filename,
            expected_size=upload_session.file_size_bytes,
        )
    except HTTPException as exc:
        upload_session.status = UploadSessionStatus.FAILED.value
        upload_session.error_message = exc.detail
        await session.commit()
        raise

    # Create the TranscriptionJob record
    job = TranscriptionJob(
        original_filename=clean_orig_name,
        internal_filename=internal_name,
        file_path=str(final_path),
        file_size=actual_size,
        media_type=Path(clean_orig_name).suffix.lower(),
        selected_engine=upload_session.selected_engine,
        selected_model=upload_session.selected_model,
        selected_device=upload_session.selected_device,
        selected_mode=upload_session.selected_mode,
        processing_mode=upload_session.processing_mode or "transcript_only",
        output_audio_format=upload_session.output_audio_format or "mp3",
        selected_audio_stream_index=upload_session.selected_audio_stream_index or 0,
        resource_profile=upload_session.resource_profile or "balanced",
        status=JobStatus.QUEUED.value,
        current_stage="queued",
        progress_percentage=0.0,
    )
    session.add(job)
    await session.commit()
    await session.refresh(job)

    # Link session to job and mark completed
    upload_session.created_job_id = job.id
    upload_session.status = UploadSessionStatus.COMPLETED.value
    await session.commit()

    # Enqueue job to background worker
    worker = get_transcription_worker()
    worker.enqueue_job(job.id)

    logger.info("Successfully finalized upload session %s -> Created TranscriptionJob %s", session_id, job.id)
    return TranscriptionJobSummary.model_validate(job)


@router.delete("/sessions/{session_id}")
async def cancel_upload_session(
    session_id: str,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """
    Cancel an in-progress upload session and safely delete its temporary .part file.
    """
    storage = get_storage_manager()
    upload_session = await session.get(UploadSession, session_id)
    if not upload_session:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Upload session '{session_id}' not found.",
        )

    storage.cancel_upload_part(session_id)
    upload_session.status = UploadSessionStatus.CANCELLED.value
    upload_session.updated_at = _utcnow()
    await session.commit()

    logger.info("Cancelled upload session %s", session_id)
    return {
        "session_id": session_id,
        "status": "cancelled",
        "message": "Upload session cancelled and temporary storage cleaned up.",
    }


@router.post("/sessions/{session_id}/pause")
async def pause_upload_session(
    session_id: str,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Pause an active upload session."""
    upload_session = await session.get(UploadSession, session_id)
    if not upload_session:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found.")
    upload_session.status = UploadSessionStatus.PAUSED.value
    upload_session.updated_at = _utcnow()
    await session.commit()
    return {"session_id": session_id, "status": "paused"}


@router.post("/sessions/{session_id}/resume")
async def resume_upload_session(
    session_id: str,
    session: AsyncSession = Depends(get_db_session),
) -> UploadSessionResponse:
    """Resume a paused or interrupted upload session."""
    upload_session = await session.get(UploadSession, session_id)
    if not upload_session:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found.")
    upload_session.status = UploadSessionStatus.ACTIVE.value
    upload_session.updated_at = _utcnow()
    await session.commit()
    return await get_upload_session(session_id=session_id, session=session)


@router.get("/sessions/{session_id}/probe", response_model=MediaProbeResponse)
async def probe_session_media(
    session_id: str,
    session: AsyncSession = Depends(get_db_session),
) -> MediaProbeResponse:
    """
    Perform deep FFprobe inspection on the media uploaded in this session.
    Detects container format, video stream presence, duration, and all audio streams.
    """
    storage = get_storage_manager()
    upload_session = await session.get(UploadSession, session_id)
    if not upload_session:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Upload session '{session_id}' not found.",
        )

    part_path = storage.get_upload_session_part_path(session_id)
    target_path = None
    if part_path.exists() and part_path.stat().st_size > 0:
        target_path = part_path
    elif upload_session.created_job_id:
        job = await session.get(TranscriptionJob, upload_session.created_job_id)
        if job and Path(job.file_path).exists():
            target_path = Path(job.file_path)

    if not target_path or not target_path.exists():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Media file is not yet available for probing.",
        )

    try:
        probe_res = probe_media_deep(target_path)
        return MediaProbeResponse(**probe_res)
    except Exception as exc:
        logger.warning("Media probe failed for session %s: %s", session_id, exc)
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Media probe failed: {exc}",
        )

