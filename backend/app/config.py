"""
MixNote application configuration.

Loads settings from environment variables and .env file.
All paths are resolved relative to the project root.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def _find_project_root() -> Path:
    """Walk up from this file to find the project root (contains backend/ dir)."""
    current = Path(__file__).resolve().parent
    for _ in range(10):
        if (current / "backend").is_dir() or (current / ".env.example").is_file():
            return current
        parent = current.parent
        if parent == current:
            break
        current = parent
    # Fallback: two levels up from app/config.py -> backend/ -> project root
    return Path(__file__).resolve().parent.parent.parent


PROJECT_ROOT = _find_project_root()


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_prefix="MIXNOTE_",
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Server
    host: str = "127.0.0.1"
    port: int = 8000

    # Database
    db_path: Path = Field(default=Path("./backend/data/mixnote.db"))

    # File storage
    upload_dir: Path = Field(default=Path("./backend/data/uploads"))
    processing_dir: Path = Field(default=Path("./backend/data/processing"))
    export_dir: Path = Field(default=Path("./backend/data/exports"))
    model_dir: Path = Field(default=Path("./backend/data/models"))

    # FFmpeg
    ffmpeg_path: str = ""
    ffprobe_path: str = ""

    # ASR Engine
    asr_engine: Literal[
        "transformers-whisper",
        "faster-whisper",
        "qwen-cleo",
        "qwen3-asr",
        "qwen-asr",
        "mock-asr",
    ] = "transformers-whisper"
    asr_model: str = "mohammedaly22/whisper-large-v3-turbo-egyptian-code-switching"
    device: Literal["auto", "cuda", "cpu"] = "auto"
    quantization: Literal["none", "int8", "int4"] = "none"

    # Processing
    max_workers: int = 1
    max_upload_size_mb: int = Field(
        default=20480,
        description="Maximum allowed upload file size in MB (20480 MB = 20 GiB / 20.48 GB). Configurable via MIXNOTE_MAX_UPLOAD_SIZE_MB.",
    )
    upload_chunk_size_mb: int = Field(
        default=64,
        description="Default chunk size for resumable chunked uploads in MB (default: 64 MB).",
    )
    upload_safety_margin_mb: int = Field(
        default=2048,
        description="Disk space safety margin in MB reserved for audio extraction and working chunks (default: 2048 MB = 2 GB).",
    )
    upload_session_expiry_hours: int = Field(
        default=24,
        description="Retention period in hours before an abandoned incomplete upload session is cleaned up.",
    )

    # UI
    ui_language: Literal["ar", "en"] = "ar"

    # Smart Processing Modes & Resource Management (Prompt 4.4)
    model_idle_unload_minutes: int = Field(
        default=10,
        description="Minutes of idle inactivity before loaded ASR model is automatically unloaded (0 to disable).",
    )
    default_resource_profile: Literal["low", "balanced", "performance"] = "balanced"
    default_processing_mode: Literal["transcript_only", "audio_only", "audio_and_transcript"] = "transcript_only"
    default_output_audio_format: Literal["mp3", "wav", "m4a"] = "mp3"

    @field_validator("db_path", "upload_dir", "processing_dir", "export_dir", "model_dir", mode="after")
    @classmethod
    def resolve_relative_paths(cls, v: Path) -> Path:
        """Resolve relative paths against project root."""
        if not v.is_absolute():
            v = PROJECT_ROOT / v
        return v.resolve()

    @property
    def max_upload_size_bytes(self) -> int:
        return self.max_upload_size_mb * 1024 * 1024

    @property
    def upload_chunk_size_bytes(self) -> int:
        return self.upload_chunk_size_mb * 1024 * 1024

    @property
    def upload_safety_margin_bytes(self) -> int:
        return self.upload_safety_margin_mb * 1024 * 1024

    @property
    def database_url(self) -> str:
        return f"sqlite+aiosqlite:///{self.db_path}"

    @property
    def database_url_sync(self) -> str:
        return f"sqlite:///{self.db_path}"

    def ensure_directories(self) -> None:
        """Create all required data directories."""
        for dir_path in [
            self.upload_dir,
            self.processing_dir,
            self.export_dir,
            self.model_dir,
            self.db_path.parent,
        ]:
            dir_path.mkdir(parents=True, exist_ok=True)

    def resolve_device(self) -> str:
        """Determine the actual compute device to use."""
        if self.device != "auto":
            return self.device
        try:
            import torch
            if torch.cuda.is_available():
                return "cuda"
        except ImportError:
            pass
        return "cpu"


# Singleton settings instance
_settings: Settings | None = None


def get_settings() -> Settings:
    """Get or create the application settings singleton."""
    global _settings
    if _settings is None:
        _settings = Settings()
        _settings.ensure_directories()
    return _settings
