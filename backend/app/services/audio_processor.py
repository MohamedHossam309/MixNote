"""
Audio processing service.

Handles file upload validation, audio extraction from video,
and audio metadata retrieval. Orchestrates FFmpeg operations
for the transcription pipeline.
"""

from __future__ import annotations

import logging
from pathlib import Path

from app.config import get_settings
from app.utils.ffmpeg_utils import (
    extract_audio_segment,
    extract_audio_to_wav,
    probe_audio,
)
from app.utils.file_utils import (
    create_upload_directory,
    is_video_file,
    validate_upload_extension,
)

logger = logging.getLogger(__name__)


class AudioProcessor:
    """Service for audio file preparation and extraction."""

    def __init__(self):
        self.settings = get_settings()

    async def prepare_upload(
        self,
        filename: str,
        save_path: Path,
    ) -> dict:
        """
        Validate and probe an uploaded audio/video file.

        Returns metadata dict with duration, codec, etc.
        Raises ValueError for unsupported formats.
        Raises RuntimeError for corrupted or unreadable files.
        """
        ext = validate_upload_extension(filename)

        try:
            metadata = probe_audio(save_path)
        except Exception as e:
            raise RuntimeError(
                f"Could not read audio from '{filename}': {e}"
            ) from e

        if metadata["duration"] <= 0:
            raise ValueError(f"File '{filename}' has zero or negative duration")

        return {
            "original_format": ext.lstrip("."),
            "duration_seconds": metadata["duration"],
            "sample_rate": metadata["sample_rate"],
            "channels": metadata["channels"],
            "audio_codec": metadata["codec"],
            "is_video": is_video_file(filename),
        }

    async def extract_wav(
        self,
        source_path: Path,
        transcription_id: str,
    ) -> Path:
        """
        Extract and convert audio to 16kHz mono WAV.

        The output is stored in the processing directory under
        the transcription's ID.

        Returns the path to the extracted WAV file.
        """
        processing_dir = self.settings.processing_dir / transcription_id
        processing_dir.mkdir(parents=True, exist_ok=True)

        output_path = processing_dir / "audio.wav"

        extract_audio_to_wav(
            input_path=source_path,
            output_path=output_path,
            sample_rate=16000,
            mono=True,
        )

        logger.info(
            "WAV extraction complete for %s: %.1f MB",
            transcription_id,
            output_path.stat().st_size / (1024 * 1024),
        )

        return output_path

    async def extract_segment(
        self,
        audio_path: Path,
        transcription_id: str,
        chunk_index: int,
        start_time: float,
        duration: float,
    ) -> Path:
        """
        Extract a specific audio segment for ASR processing.

        Returns path to the extracted segment WAV file.
        """
        processing_dir = self.settings.processing_dir / transcription_id
        processing_dir.mkdir(parents=True, exist_ok=True)

        segment_path = processing_dir / f"chunk_{chunk_index:05d}.wav"

        extract_audio_segment(
            input_path=audio_path,
            output_path=segment_path,
            start_seconds=start_time,
            duration_seconds=duration,
            sample_rate=16000,
        )

        return segment_path

    def get_processing_dir(self, transcription_id: str) -> Path:
        """Get the processing directory for a transcription."""
        return self.settings.processing_dir / transcription_id
