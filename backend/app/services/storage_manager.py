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

import hashlib
import json
import logging
import os
import shutil
import tempfile
import threading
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
        self._active_probe_reservations_lock = threading.Lock()
        self._active_probe_reserved_bytes: int = 0
        self._session_locks: dict[str, threading.RLock] = {}
        self._session_locks_guard = threading.Lock()

    def get_session_lock(self, session_id: str) -> threading.RLock:
        """Get or create an re-entrant lock for a specific upload session (concurrency safety)."""
        with self._session_locks_guard:
            if session_id not in self._session_locks:
                self._session_locks[session_id] = threading.RLock()
            return self._session_locks[session_id]

    def reserve_probe_space(self, bytes_to_reserve: int) -> int:
        """
        Atomically register an active in-flight probe reservation (in bytes)
        to prevent race conditions between concurrent probe requests (Prompt 5.2B.3).
        """
        with self._active_probe_reservations_lock:
            self._active_probe_reserved_bytes += max(0, bytes_to_reserve)
            return bytes_to_reserve

    def release_probe_space(self, bytes_to_release: int) -> None:
        """
        Atomically release an active in-flight probe reservation (Prompt 5.2B.3).
        """
        with self._active_probe_reservations_lock:
            self._active_probe_reserved_bytes = max(
                0, self._active_probe_reserved_bytes - max(0, bytes_to_release)
            )

    def get_active_probe_reserved_bytes(self) -> int:
        """Return total bytes currently reserved by active in-flight probe requests."""
        with self._active_probe_reservations_lock:
            return self._active_probe_reserved_bytes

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

    def check_probe_disk_space(
        self,
        expected_bytes: int,
        safety_margin_bytes: int | None = None,
        current_reservation: int = 0,
    ) -> None:
        """
        Verify that adequate disk space is available across both the OS temporary
        spool directory (used by Starlette MultiPartParser) and the upload destination
        directory (used by Media Probe).

        Prompt 5.2B.2 & 5.2B.3 Capacity Model:
        - Incorporates active in-flight reservations from concurrent probe requests.
        - If temp_dir and upload_dir are on the SAME volume:
          Required Free Space = (expected_bytes * 2) + safety_buffer
        - If temp_dir and upload_dir are on DIFFERENT volumes:
          Required on temp volume = expected_bytes + safety_buffer
          Required on upload volume = expected_bytes + safety_buffer

        Raises HTTPException 507 (Insufficient Storage) if either volume is too low.
        """
        temp_dir = Path(tempfile.gettempdir()).resolve()
        upload_dir = self.settings.upload_dir.resolve()

        safety_buffer = (
            safety_margin_bytes
            if safety_margin_bytes is not None
            else self.settings.upload_safety_margin_bytes
        )

        effective_bytes = max(expected_bytes, 10 * 1024 * 1024)

        same_volume = False
        try:
            if os.name == "nt":
                same_volume = (temp_dir.drive.lower() == upload_dir.drive.lower())
            else:
                same_volume = (temp_dir.stat().st_dev == upload_dir.stat().st_dev)
        except Exception:
            same_volume = False

        # In-flight reservation deduction for concurrent request safety
        active_reserved = self.get_active_probe_reserved_bytes()
        other_reserved = max(0, active_reserved - current_reservation)

        if same_volume:
            # Single volume must host BOTH the Starlette spool file AND the probe copy
            total_needed = (effective_bytes * 2) + safety_buffer
            usage = shutil.disk_usage(upload_dir)
            effective_free = max(0, usage.free - other_reserved)
            if effective_free < total_needed:
                free_gb = effective_free / (1024**3)
                free_mb = effective_free / (1024 * 1024)
                needed_gb = total_needed / (1024**3)
                needed_mb = total_needed / (1024 * 1024)
                req_gb = effective_bytes / (1024**3)
                vol_name = upload_dir.drive if os.name == "nt" else str(upload_dir)

                logger.error(
                    "Insufficient disk space on shared volume (%s): effective_free=%.1f MB, needed=%.1f MB (2x %d bytes + safety, other_reserved=%d)",
                    vol_name, free_mb, needed_mb, effective_bytes, other_reserved
                )
                raise HTTPException(
                    status_code=status.HTTP_507_INSUFFICIENT_STORAGE,
                    detail=(
                        f"Insufficient disk space on volume ({vol_name}). "
                        f"Available: {free_gb:.2f} GiB ({free_mb:.0f} MiB), "
                        f"Required for 2 copies ({req_gb * 2:.2f} GiB) plus safety reserve: {needed_gb:.2f} GiB ({needed_mb:.0f} MiB)."
                    ),
                )
        else:
            # Distinct volumes: verify each independently
            temp_needed = effective_bytes + safety_buffer
            temp_usage = shutil.disk_usage(temp_dir)
            temp_effective_free = max(0, temp_usage.free - other_reserved)
            if temp_effective_free < temp_needed:
                free_gb = temp_effective_free / (1024**3)
                free_mb = temp_effective_free / (1024 * 1024)
                needed_gb = temp_needed / (1024**3)
                vol_name = temp_dir.drive if os.name == "nt" else str(temp_dir)

                logger.error(
                    "Insufficient disk space on temporary volume (%s): effective_free=%.1f MB, needed=%.1f MB",
                    vol_name, free_mb, needed_gb * 1024
                )
                raise HTTPException(
                    status_code=status.HTTP_507_INSUFFICIENT_STORAGE,
                    detail=(
                        f"Insufficient disk space on temporary volume ({vol_name}). "
                        f"Available: {free_gb:.2f} GiB ({free_mb:.0f} MiB), "
                        f"Required: {needed_gb:.2f} GiB."
                    ),
                )

            upload_needed = effective_bytes + safety_buffer
            upload_usage = shutil.disk_usage(upload_dir)
            upload_effective_free = max(0, upload_usage.free - other_reserved)
            if upload_effective_free < upload_needed:
                free_gb = upload_effective_free / (1024**3)
                free_mb = upload_effective_free / (1024 * 1024)
                needed_gb = upload_needed / (1024**3)
                vol_name = upload_dir.drive if os.name == "nt" else str(upload_dir)

                logger.error(
                    "Insufficient disk space on upload volume (%s): effective_free=%.1f MB, needed=%.1f MB",
                    vol_name, free_mb, needed_gb * 1024
                )
                raise HTTPException(
                    status_code=status.HTTP_507_INSUFFICIENT_STORAGE,
                    detail=(
                        f"Insufficient disk space on upload destination volume ({vol_name}). "
                        f"Available: {free_gb:.2f} GiB ({free_mb:.0f} MiB), "
                        f"Required: {needed_gb:.2f} GiB."
                    ),
                )

    def check_spool_disk_space(
        self,
        current_streamed_bytes: int,
        safety_margin_bytes: int | None = None,
        current_reservation: int = 0,
    ) -> None:
        """
        Prompt 5.2B.3: Real-time disk capacity verification during unknown-length streaming
        before Starlette MultiPartParser writes the next batch of data to the temporary volume.

        Protects against disk exhaustion by verifying:
        1. On same volume: available space >= (2 * streamed_bytes) + safety_buffer
        2. On distinct volumes: temporary volume free space >= safety_buffer + streamed_bytes
           AND upload volume free space >= streamed_bytes + safety_buffer.
        """
        temp_dir = Path(tempfile.gettempdir()).resolve()
        upload_dir = self.settings.upload_dir.resolve()
        safety_buffer = (
            safety_margin_bytes
            if safety_margin_bytes is not None
            else self.settings.upload_safety_margin_bytes
        )

        same_volume = False
        try:
            if os.name == "nt":
                same_volume = (temp_dir.drive.lower() == upload_dir.drive.lower())
            else:
                same_volume = (temp_dir.stat().st_dev == upload_dir.stat().st_dev)
        except Exception:
            same_volume = False

        usage = shutil.disk_usage(temp_dir)
        active_reserved = self.get_active_probe_reserved_bytes()
        other_reserved = max(0, active_reserved - current_reservation)
        effective_free = max(0, usage.free - other_reserved)

        if same_volume:
            needed = (current_streamed_bytes * 2) + safety_buffer
            if effective_free < needed:
                vol_name = temp_dir.drive if os.name == "nt" else str(temp_dir)
                raise HTTPException(
                    status_code=status.HTTP_507_INSUFFICIENT_STORAGE,
                    detail=(
                        f"Insufficient disk space on shared volume ({vol_name}) during streaming. "
                        f"Available: {effective_free / (1024**3):.2f} GiB, "
                        f"Required for 2 copies ({needed / (1024**3):.2f} GiB) including safety buffer."
                    ),
                )
        else:
            if effective_free < safety_buffer + current_streamed_bytes:
                vol_name = temp_dir.drive if os.name == "nt" else str(temp_dir)
                raise HTTPException(
                    status_code=status.HTTP_507_INSUFFICIENT_STORAGE,
                    detail=(
                        f"Insufficient disk space on temporary volume ({vol_name}) during streaming. "
                        f"Available: {effective_free / (1024**3):.2f} GiB, "
                        f"Safety margin requires at least {safety_buffer / (1024**3):.2f} GiB free."
                    ),
                )

            up_usage = shutil.disk_usage(upload_dir)
            up_effective_free = max(0, up_usage.free - other_reserved)
            if up_effective_free < current_streamed_bytes + safety_buffer:
                vol_name = upload_dir.drive if os.name == "nt" else str(upload_dir)
                raise HTTPException(
                    status_code=status.HTTP_507_INSUFFICIENT_STORAGE,
                    detail=(
                        f"Insufficient disk space on upload volume ({vol_name}) during streaming. "
                        f"Available: {up_effective_free / (1024**3):.2f} GiB, "
                        f"Required: {(current_streamed_bytes + safety_buffer) / (1024**3):.2f} GiB."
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

    def get_upload_session_manifest_path(self, session_id: str) -> Path:
        """Return the manifest file path for an upload session (Prompt 5.2D)."""
        return self.settings.upload_dir / f"session_{session_id}.manifest.json"

    def get_session_manifest(self, session_id: str) -> dict:
        """Load manifest from disk or return empty skeleton."""
        manifest_path = self.get_upload_session_manifest_path(session_id)
        if manifest_path.exists():
            try:
                with open(manifest_path, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception as exc:
                logger.warning("Error reading manifest for session %s: %s", session_id, exc)
        return {"session_id": session_id, "chunks": {}}

    def save_session_manifest(self, session_id: str, manifest: dict) -> None:
        """Atomically persist session manifest to disk."""
        manifest_path = self.get_upload_session_manifest_path(session_id)
        tmp_path = self.settings.upload_dir / f"session_{session_id}.manifest.tmp"
        try:
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(manifest, f, indent=2)
                f.flush()
                os.fsync(f.fileno())
            tmp_path.replace(manifest_path)
        except Exception as exc:
            logger.error("Failed to save manifest for session %s: %s", session_id, exc)
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)

    def init_upload_part_file(self, session_id: str) -> Path:
        """Create or reset the temporary .part file and manifest for a new upload session."""
        lock = self.get_session_lock(session_id)
        with lock:
            part_path = self.get_upload_session_part_path(session_id)
            if part_path.exists():
                part_path.unlink(missing_ok=True)
            # Touch empty file
            part_path.touch(exist_ok=True)

            manifest_path = self.get_upload_session_manifest_path(session_id)
            if manifest_path.exists():
                manifest_path.unlink(missing_ok=True)
            return part_path

    def write_upload_chunk(
        self,
        session_id: str,
        chunk_index: int,
        chunk_bytes: bytes,
        total_chunks: int,
        chunk_size_bytes: int,
        file_size_bytes: int,
    ) -> tuple[int, int, bool, bool]:
        """
        Deterministically write a chunk at its calculated byte offset using seek().
        Thread-safe, idempotent against duplicates, and conflict-detecting against altered retries.
        
        Returns:
            (uploaded_bytes, uploaded_chunks_count, is_complete, is_retry)
        """
        if chunk_index < 0 or chunk_index >= total_chunks:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid chunk index: {chunk_index}. Session expects chunks in range 0..{total_chunks - 1}.",
            )

        start_byte = chunk_index * chunk_size_bytes
        expected_chunk_size = min(
            chunk_size_bytes,
            file_size_bytes - start_byte,
        )
        if len(chunk_bytes) != expected_chunk_size:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Chunk {chunk_index} size mismatch: received {len(chunk_bytes)} bytes, "
                    f"expected {expected_chunk_size} bytes."
                ),
            )

        chunk_hash = hashlib.sha256(chunk_bytes).hexdigest()
        lock = self.get_session_lock(session_id)

        with lock:
            part_path = self.get_upload_session_part_path(session_id)
            manifest = self.get_session_manifest(session_id)
            chunks_dict = manifest.setdefault("chunks", {})
            chunk_key = str(chunk_index)

            # Check for existing chunk in manifest (Idempotency vs Conflict)
            if chunk_key in chunks_dict:
                existing_info = chunks_dict[chunk_key]
                if existing_info.get("sha256") == chunk_hash:
                    # Idempotent retry: chunk already present and identical
                    uploaded_bytes = sum(c["size"] for c in chunks_dict.values())
                    uploaded_chunks = len(chunks_dict)
                    is_complete = (uploaded_bytes == file_size_bytes and uploaded_chunks == total_chunks)
                    return uploaded_bytes, uploaded_chunks, is_complete, True
                else:
                    # Conflict: same chunk index uploaded with conflicting data
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail=(
                            f"Conflict: Chunk {chunk_index} has already been uploaded with different content. "
                            f"Existing SHA-256: {existing_info.get('sha256')}, Received SHA-256: {chunk_hash}."
                        ),
                    )

            # Check disk space before write
            self.check_disk_space(required_bytes=len(chunk_bytes))

            # Write deterministically using seek (r+b mode)
            if not part_path.exists():
                part_path.touch(exist_ok=True)

            try:
                with open(part_path, "r+b") as f:
                    f.seek(start_byte)
                    f.write(chunk_bytes)
                    f.flush()
                    os.fsync(f.fileno())
            except Exception as exc:
                logger.error("Failed to write chunk %d for session %s at offset %d: %s", chunk_index, session_id, start_byte, exc)
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail=f"Failed to persist chunk on disk: {exc}",
                )

            # Update manifest
            chunks_dict[chunk_key] = {
                "size": len(chunk_bytes),
                "sha256": chunk_hash,
                "offset": start_byte,
                "uploaded_at": time.time(),
            }
            manifest["total_chunks"] = total_chunks
            manifest["file_size_bytes"] = file_size_bytes
            manifest["chunk_size_bytes"] = chunk_size_bytes
            self.save_session_manifest(session_id, manifest)

            uploaded_bytes = sum(c["size"] for c in chunks_dict.values())
            uploaded_chunks = len(chunks_dict)
            is_complete = (uploaded_bytes == file_size_bytes and uploaded_chunks == total_chunks)
            return uploaded_bytes, uploaded_chunks, is_complete, False

    def append_chunk_data(
        self, session_id: str, chunk_index: int, chunk_bytes: bytes,
        total_chunks: int = 1, chunk_size_bytes: int = 64 * 1024 * 1024, file_size_bytes: int = 0
    ) -> int:
        """
        Backward-compatible chunk writer that uses seek-based deterministic positioning.
        """
        eff_file_size = file_size_bytes or (chunk_index + 1) * len(chunk_bytes)
        eff_total_chunks = max(total_chunks, chunk_index + 1)
        eff_chunk_size = chunk_size_bytes or len(chunk_bytes)
        uploaded_bytes, _, _, _ = self.write_upload_chunk(
            session_id=session_id,
            chunk_index=chunk_index,
            chunk_bytes=chunk_bytes,
            total_chunks=eff_total_chunks,
            chunk_size_bytes=eff_chunk_size,
            file_size_bytes=eff_file_size,
        )
        return uploaded_bytes

    def finalize_part_file(
        self, session_id: str, original_filename: str, expected_size: int, total_chunks: int | None = None
    ) -> tuple[Path, str, str, int, str]:
        """
        Validate and atomically finalize the completed upload .part file into permanent storage.
        Verifies that all required chunks exist in manifest, exact byte count, computes SHA-256,
        and verifies media container structure via FFprobe.
        
        Returns:
            (final_path, clean_original_name, internal_filename, actual_size_bytes, final_sha256)
        """
        lock = self.get_session_lock(session_id)
        with lock:
            part_path = self.get_upload_session_part_path(session_id)
            if not part_path.exists():
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Upload session file not found for session '{session_id}'.",
                )

            manifest = self.get_session_manifest(session_id)
            chunks_dict = manifest.get("chunks", {})
            expected_total_chunks = total_chunks or manifest.get("total_chunks")

            # Verify chunk manifest completeness if total_chunks is known
            if expected_total_chunks is not None and expected_total_chunks > 0:
                missing_chunks = [i for i in range(expected_total_chunks) if str(i) not in chunks_dict]
                if missing_chunks:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail=(
                            f"Cannot finalize incomplete upload: required chunk {missing_chunks[0]} is missing "
                            f"({len(chunks_dict)}/{expected_total_chunks} chunks uploaded). Missing chunks: {missing_chunks[:10]}."
                        ),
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
                manifest_path = self.get_upload_session_manifest_path(session_id)
                manifest_path.unlink(missing_ok=True)
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Upload corrupted or incomplete: received {actual_size} bytes, expected {expected_size} bytes.",
                )

            clean_original_name = sanitize_filename(original_filename)
            try:
                file_ext = validate_upload_extension(clean_original_name)
            except ValueError as exc:
                part_path.unlink(missing_ok=True)
                manifest_path = self.get_upload_session_manifest_path(session_id)
                manifest_path.unlink(missing_ok=True)
                raise HTTPException(
                    status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                    detail=str(exc),
                )

            # Compute full SHA-256 hash of the assembled file
            hasher = hashlib.sha256()
            with open(part_path, "rb") as f:
                while chunk := f.read(1024 * 1024):
                    hasher.update(chunk)
            file_sha256 = hasher.hexdigest()

            # Validate media content with FFprobe (verifies container and audio stream)
            try:
                probe_info = probe_audio(part_path)
                if probe_info["duration"] <= 0:
                    part_path.unlink(missing_ok=True)
                    manifest_path = self.get_upload_session_manifest_path(session_id)
                    manifest_path.unlink(missing_ok=True)
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail="Uploaded media file has zero or invalid duration.",
                    )
            except HTTPException:
                raise
            except Exception as exc:
                part_path.unlink(missing_ok=True)
                manifest_path = self.get_upload_session_manifest_path(session_id)
                manifest_path.unlink(missing_ok=True)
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

            # Clean up manifest file
            manifest_path = self.get_upload_session_manifest_path(session_id)
            manifest_path.unlink(missing_ok=True)

            logger.info(
                "Finalized resumable upload: %s -> %s (%d bytes, SHA256=%s)",
                clean_original_name,
                internal_filename,
                actual_size,
                file_sha256,
            )
            return final_path, clean_original_name, internal_filename, actual_size, file_sha256

    def cancel_upload_part(self, session_id: str) -> None:
        """Safely clean up temporary .part file and manifest when an upload session is cancelled or failed."""
        lock = self.get_session_lock(session_id)
        with lock:
            part_path = self.get_upload_session_part_path(session_id)
            if part_path.exists():
                try:
                    part_path.unlink(missing_ok=True)
                    logger.info("Removed temporary upload file for session %s", session_id)
                except Exception as exc:
                    logger.warning("Error deleting temporary part file for session %s: %s", session_id, exc)

            manifest_path = self.get_upload_session_manifest_path(session_id)
            if manifest_path.exists():
                try:
                    manifest_path.unlink(missing_ok=True)
                except Exception as exc:
                    logger.warning("Error deleting manifest file for session %s: %s", session_id, exc)

    def cleanup_stale_uploads(
        self, active_session_ids: set[str] | None = None, max_age_hours: int = 24
    ) -> dict[str, int]:
        """
        Clean up orphaned and expired .part files, manifests, and abandoned session files.
        Guarantees path containment within settings.upload_dir and handles missing or locked files safely.
        """
        upload_dir = self.settings.upload_dir.resolve()
        cleaned_files = 0
        freed_bytes = 0
        cutoff = time.time() - (max_age_hours * 3600)
        active_ids = active_session_ids or set()

        patterns = ["session_*.part", "session_*.manifest.json", "session_*.manifest.tmp"]
        candidate_files: list[Path] = []
        for pat in patterns:
            candidate_files.extend(self.settings.upload_dir.glob(pat))

        for file_path in candidate_files:
            try:
                # Path containment check (defense against path traversal)
                resolved = file_path.resolve()
                if not resolved.is_relative_to(upload_dir):
                    logger.warning("Security alert: Attempted cleanup of file outside upload_dir: %s", resolved)
                    continue

                stem = file_path.stem
                if stem.startswith("session_"):
                    raw_id = stem.replace("session_", "").split(".")[0]
                else:
                    raw_id = ""

                # Active sessions within retention must never be deleted
                if raw_id and raw_id in active_ids:
                    continue

                stat = file_path.stat()
                if stat.st_mtime < cutoff:
                    file_size = stat.st_size
                    file_path.unlink(missing_ok=True)
                    cleaned_files += 1
                    freed_bytes += file_size
                    logger.info("Cleaned up stale upload artifact: %s (%d bytes)", file_path.name, file_size)
            except FileNotFoundError:
                continue
            except PermissionError as exc:
                logger.warning("Permission denied deleting stale upload file %s: %s", file_path.name, exc)
            except OSError as exc:
                logger.warning("Filesystem error during cleanup of %s: %s", file_path.name, exc)
            except Exception as exc:
                logger.warning("Unexpected error during cleanup of %s: %s", file_path.name, exc)

        return {"cleaned_files": cleaned_files, "freed_bytes": freed_bytes}

    def cleanup_abandoned_parts(self, active_session_ids: set[str], max_age_hours: int = 24) -> int:
        """Backward compatibility alias for cleanup_stale_uploads."""
        res = self.cleanup_stale_uploads(active_session_ids=active_session_ids, max_age_hours=max_age_hours)
        return res["cleaned_files"]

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
