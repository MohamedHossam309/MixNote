"""
Storage and file upload management service.

Handles:
- Incremental file streaming to disk (memory safe for multi-GB files)
- Media validation via magic bytes and FFprobe
- Disk space verification before and during processing
- Path traversal prevention and safe filename generation
- Protection of original recordings (never automatically deleted)
"""

from __future__ import annotations

import logging
import shutil
import time
import uuid
from pathlib import Path
from typing import BinaryIO

from fastapi import HTTPException, UploadFile, status

from app.config import get_settings
from app.utils.ffmpeg_utils import probe_audio
from app.utils.file_utils import (
    SUPPORTED_AUDIO_EXTENSIONS,
    SUPPORTED_VIDEO_EXTENSIONS,
    sanitize_filename,
    validate_upload_extension,
)

logger = logging.getLogger(__name__)

CHUNK_SIZE = 1024 * 1024  # 1 MB stream buffer


class StorageManager:
    """Manages file storage, upload streaming, and path safety."""

    def __init__(self) -> None:
        self.settings = get_settings()
        self.settings.ensure_directories()

    def check_disk_space(
        self,
        required_bytes: int = 100 * 1024 * 1024,
        safety_margin_bytes: int | None = None,
    ) -> None:
        """
        Verify that adequate disk space is available on the destination volume.
        Dynamically measures free disk space and compares it against the required bytes
        plus a configurable safety buffer (reserved for audio extraction and working chunks).
        Raises HTTPException 507 (Insufficient Storage) if space is too low.
        """
        usage = shutil.disk_usage(self.settings.upload_dir)
        safety_buffer = (
            safety_margin_bytes
            if safety_margin_bytes is not None
            else self.settings.upload_safety_margin_bytes
        )
        total_needed = required_bytes + safety_buffer

        if usage.free < total_needed:
            free_mb = usage.free / (1024 * 1024)
            free_gb = usage.free / (1024**3)
            req_mb = required_bytes / (1024 * 1024)
            req_gb = required_bytes / (1024**3)
            safety_mb = safety_buffer / (1024 * 1024)
            safety_gb = safety_buffer / (1024**3)

            logger.error(
                "Insufficient disk space on destination volume: free=%.1f MB (%.2f GB), "
                "required=%.1f MB (%.2f GB), safety_buffer=%.1f MB (%.2f GB)",
                free_mb,
                free_gb,
                req_mb,
                req_gb,
                safety_mb,
                safety_gb,
            )
            raise HTTPException(
                status_code=status.HTTP_507_INSUFFICIENT_STORAGE,
                detail=(
                    f"Insufficient disk space on destination volume. "
                    f"Available: {free_gb:.2f} GiB ({free_mb:.0f} MiB), "
                    f"Required: {req_gb:.2f} GiB ({req_mb:.0f} MiB) plus "
                    f"{safety_gb:.2f} GiB ({safety_mb:.0f} MiB) safety buffer reserved for audio extraction."
                ),
            )

    async def save_upload_stream(
        self, upload_file: UploadFile
    ) -> tuple[Path, str, str, int]:
        """
        Stream an uploaded file to disk in chunks.
        
        Returns:
            (saved_path, original_filename, internal_filename, file_size_bytes)
        """
        if not upload_file.filename:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Uploaded file must have a filename.",
            )

        # 1. Validate file extension
        try:
            file_ext = validate_upload_extension(upload_file.filename)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail=str(exc),
            )

        clean_original_name = sanitize_filename(upload_file.filename)
        unique_id = str(uuid.uuid4())
        internal_filename = f"{unique_id}{file_ext}"
        destination_path = self.settings.upload_dir / internal_filename

        # 2. Check initial disk space
        self.check_disk_space(required_bytes=50 * 1024 * 1024)

        # 3. Stream to disk incrementally
        total_bytes = 0
        max_bytes = self.settings.max_upload_size_bytes

        try:
            with open(destination_path, "wb") as dest:
                while True:
                    chunk = await upload_file.read(CHUNK_SIZE)
                    if not chunk:
                        break
                    total_bytes += len(chunk)
                    if total_bytes > max_bytes:
                        raise HTTPException(
                            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                            detail=(
                                f"File size exceeds maximum allowed upload size of "
                                f"{self.settings.max_upload_size_mb} MiB."
                            ),
                        )
                    dest.write(chunk)
        except Exception:
            if destination_path.exists():
                destination_path.unlink(missing_ok=True)
            raise

        if total_bytes == 0:
            if destination_path.exists():
                destination_path.unlink(missing_ok=True)
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Uploaded file is empty (0 bytes).",
            )

        # 4. Validate media content with FFprobe (do not trust extension alone)
        try:
            probe_info = probe_audio(destination_path)
            if probe_info["duration"] <= 0:
                destination_path.unlink(missing_ok=True)
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Uploaded media file has zero or invalid duration.",
                )
        except HTTPException:
            raise
        except Exception as exc:
            destination_path.unlink(missing_ok=True)
            logger.warning("Corrupted media upload: %s (%s)", clean_original_name, exc)
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Uploaded file is corrupted or not a valid media file: {exc}",
            )

        logger.info(
            "Saved upload: %s -> %s (%d bytes)",
            clean_original_name,
            internal_filename,
            total_bytes,
        )

        return destination_path, clean_original_name, internal_filename, total_bytes

    def get_upload_session_part_path(self, session_id: str) -> Path:
        """Return the temporary .part file path for an active upload session."""
        return self.settings.upload_dir / f"session_{session_id}.part"

    def init_upload_part_file(self, session_id: str) -> Path:
        """Create or reset the temporary .part file for a new upload session."""
        part_path = self.get_upload_session_part_path(session_id)
        if part_path.exists():
            part_path.unlink(missing_ok=True)
        # Touch empty file
        part_path.touch(exist_ok=True)
        return part_path

    def append_chunk_data(
        self, session_id: str, chunk_index: int, chunk_bytes: bytes
    ) -> int:
        """
        Append a binary chunk directly to the session's temporary .part file.
        Memory-efficient: avoids loading any other data into memory.
        Returns the updated total size of the .part file on disk.
        """
        part_path = self.get_upload_session_part_path(session_id)
        if not part_path.exists():
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Upload session part file not found for session '{session_id}'.",
            )

        # Dynamic disk space check before writing chunk
        self.check_disk_space(required_bytes=len(chunk_bytes))

        try:
            with open(part_path, "ab") as f:
                f.write(chunk_bytes)
                f.flush()
        except Exception as exc:
            logger.error("Failed to append chunk %d for session %s: %s", chunk_index, session_id, exc)
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Failed to persist chunk on disk: {exc}",
            )

        return part_path.stat().st_size

    def finalize_part_file(
        self, session_id: str, original_filename: str, expected_size: int
    ) -> tuple[Path, str, str, int]:
        """
        Validate and atomically finalize the completed upload .part file into the permanent upload storage.
        Verifies exact byte count, media container structure, and audio stream existence.
        
        Returns:
            (final_path, clean_original_name, internal_filename, actual_size_bytes)
        """
        part_path = self.get_upload_session_part_path(session_id)
        if not part_path.exists():
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Upload session file not found for session '{session_id}'.",
            )

        actual_size = part_path.stat().st_size
        if actual_size != expected_size:
            logger.error(
                "Upload size mismatch for session %s: actual=%d, expected=%d",
                session_id,
                actual_size,
                expected_size,
            )
            part_path.unlink(missing_ok=True)
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Upload corrupted or incomplete: received {actual_size} bytes, expected {expected_size} bytes.",
            )

        clean_original_name = sanitize_filename(original_filename)
        try:
            file_ext = validate_upload_extension(clean_original_name)
        except ValueError as exc:
            part_path.unlink(missing_ok=True)
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail=str(exc),
            )

        # Validate media content with FFprobe (verifies container and audio stream)
        try:
            probe_info = probe_audio(part_path)
            if probe_info["duration"] <= 0:
                part_path.unlink(missing_ok=True)
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Uploaded media file has zero or invalid duration.",
                )
        except HTTPException:
            raise
        except Exception as exc:
            part_path.unlink(missing_ok=True)
            logger.warning("Corrupted media upload: %s (%s)", clean_original_name, exc)
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Uploaded file is corrupted or not a valid media file with audio: {exc}",
            )

        # Atomic finalization (zero storage duplication)
        internal_filename = f"{uuid.uuid4()}{file_ext}"
        final_path = self.settings.upload_dir / internal_filename

        try:
            part_path.rename(final_path)
        except Exception as exc:
            logger.error("Failed to rename %s to %s: %s", part_path, final_path, exc)
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Failed to atomically finalize uploaded file: {exc}",
            )

        logger.info(
            "Finalized resumable upload: %s -> %s (%d bytes)",
            clean_original_name,
            internal_filename,
            actual_size,
        )
        return final_path, clean_original_name, internal_filename, actual_size

    def cancel_upload_part(self, session_id: str) -> None:
        """Safely clean up temporary .part file when an upload session is cancelled or failed."""
        part_path = self.get_upload_session_part_path(session_id)
        if part_path.exists():
            try:
                part_path.unlink(missing_ok=True)
                logger.info("Removed temporary upload file for session %s", session_id)
            except Exception as exc:
                logger.warning("Error deleting temporary part file for session %s: %s", session_id, exc)

    def cleanup_abandoned_parts(self, active_session_ids: set[str], max_age_hours: int = 24) -> int:
        """Clean up orphaned .part files on disk that are not registered in active sessions."""
        cleaned = 0
        cutoff = time.time() - (max_age_hours * 3600)
        for part_file in self.settings.upload_dir.glob("session_*.part"):
            try:
                session_id = part_file.stem.replace("session_", "")
                if session_id not in active_session_ids:
                    if part_file.stat().st_mtime < cutoff:
                        part_file.unlink(missing_ok=True)
                        cleaned += 1
                        logger.info("Cleaned up abandoned upload part: %s", part_file.name)
            except Exception as exc:
                logger.debug("Error checking part file %s: %s", part_file, exc)
        return cleaned

    def get_job_processing_dir(self, job_id: str) -> Path:
        """Create and return an isolated processing directory for a job."""
        job_dir = self.settings.processing_dir / job_id
        job_dir.mkdir(parents=True, exist_ok=True)
        return job_dir

    def cleanup_processing_dir(self, job_id: str) -> None:
        """Safely remove temporary working chunks for a completed or failed job."""
        job_dir = self.settings.processing_dir / job_id
        if job_dir.exists() and job_dir.is_dir():
            try:
                shutil.rmtree(job_dir, ignore_errors=True)
                logger.debug("Cleaned up processing directory for job %s", job_id)
            except Exception as exc:
                logger.warning("Failed to clean up processing dir for %s: %s", job_id, exc)


_storage_manager: StorageManager | None = None


def get_storage_manager() -> StorageManager:
    global _storage_manager
    if _storage_manager is None:
        _storage_manager = StorageManager()
    return _storage_manager
