"""
File handling utilities.

Provides safe file operations for uploads, processing artifacts,
and cleanup. Ensures no path traversal or unsafe operations.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import uuid
from pathlib import Path

logger = logging.getLogger(__name__)

# Audio and video formats supported by FFmpeg
SUPPORTED_AUDIO_EXTENSIONS = frozenset({
    ".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".wma", ".opus",
})

SUPPORTED_VIDEO_EXTENSIONS = frozenset({
    ".mp4", ".mkv", ".mov", ".webm", ".avi", ".wmv", ".flv", ".ts",
})

SUPPORTED_EXTENSIONS = SUPPORTED_AUDIO_EXTENSIONS | SUPPORTED_VIDEO_EXTENSIONS

# Maximum filename length (Windows MAX_PATH consideration)
MAX_FILENAME_LENGTH = 200


def sanitize_filename(filename: str) -> str:
    """
    Sanitize a filename for safe filesystem storage.

    - Removes path separators and special characters.
    - Preserves Unicode characters (Arabic filenames).
    - Truncates to a safe length.
    """
    # Remove any path components
    filename = Path(filename).name

    # Remove characters that are problematic on Windows
    filename = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", filename)

    # Remove leading/trailing dots and spaces (Windows quirk)
    filename = filename.strip(". ")

    # Truncate if necessary while preserving extension
    if len(filename) > MAX_FILENAME_LENGTH:
        stem = Path(filename).stem[:MAX_FILENAME_LENGTH - 10]
        suffix = Path(filename).suffix
        filename = stem + suffix

    return filename or "unnamed_file"


def validate_upload_extension(filename: str) -> str:
    """
    Validate that the file extension is supported.

    Returns the lowercase extension.
    Raises ValueError if not supported.
    """
    ext = Path(filename).suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        raise ValueError(
            f"Unsupported file format: '{ext}'. "
            f"Supported formats: {', '.join(sorted(SUPPORTED_EXTENSIONS))}"
        )
    return ext


def is_video_file(filename: str) -> bool:
    """Check if a filename has a video extension."""
    return Path(filename).suffix.lower() in SUPPORTED_VIDEO_EXTENSIONS


def create_upload_directory(base_dir: Path) -> tuple[Path, str]:
    """
    Create a unique directory for an uploaded file.

    Returns (directory_path, upload_id).
    """
    upload_id = str(uuid.uuid4())
    upload_dir = base_dir / upload_id
    upload_dir.mkdir(parents=True, exist_ok=True)
    return upload_dir, upload_id


async def save_upload_file(
    upload_dir: Path,
    filename: str,
    file_content_iterator,
) -> tuple[Path, int]:
    """
    Save an uploaded file to disk in a streaming manner.

    Reads the file in chunks to avoid loading the entire file into RAM.
    Returns (saved_path, file_size_bytes).
    """
    safe_name = sanitize_filename(filename)
    file_path = upload_dir / safe_name

    total_bytes = 0
    chunk_size = 1024 * 1024  # 1 MB chunks

    with open(file_path, "wb") as f:
        async for chunk in file_content_iterator:
            f.write(chunk)
            total_bytes += len(chunk)

    logger.info("Saved upload: %s (%d bytes)", file_path.name, total_bytes)
    return file_path, total_bytes


def safe_delete_directory(dir_path: Path) -> bool:
    """
    Safely delete a directory and all its contents.

    Returns True if successful, False if the directory could not be deleted
    (e.g., file locking on Windows).
    """
    if not dir_path.exists():
        return True

    try:
        shutil.rmtree(dir_path)
        return True
    except PermissionError:
        logger.warning(
            "Could not delete directory (files may be locked): %s", dir_path
        )
        return False
    except Exception as e:
        logger.error("Error deleting directory %s: %s", dir_path, e)
        return False


def safe_delete_file(file_path: Path) -> bool:
    """Safely delete a single file."""
    try:
        if file_path.exists():
            file_path.unlink()
        return True
    except PermissionError:
        logger.warning("Could not delete file (locked): %s", file_path)
        return False
    except Exception as e:
        logger.error("Error deleting file %s: %s", file_path, e)
        return False


def format_file_size(size_bytes: int) -> str:
    """Format a file size in human-readable form."""
    if size_bytes < 1024:
        return f"{size_bytes} B"
    elif size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.1f} KB"
    elif size_bytes < 1024 * 1024 * 1024:
        return f"{size_bytes / (1024 * 1024):.1f} MB"
    else:
        return f"{size_bytes / (1024 * 1024 * 1024):.2f} GB"


def format_duration(seconds: float) -> str:
    """Format seconds into HH:MM:SS or MM:SS string."""
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = int(seconds % 60)

    if hours > 0:
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"
