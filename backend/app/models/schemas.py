"""
Pydantic schemas for API request and response validation.
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


# ── Status and Mode Enums ────────────────────────────────────────────


class JobStatusSchema(str, Enum):
    QUEUED = "queued"
    VALIDATING = "validating"
    EXTRACTING_AUDIO = "extracting_audio"
    SEGMENTING = "segmenting"
    LOADING_MODEL = "loading_model"
    TRANSCRIBING = "transcribing"
    ASSEMBLING = "assembling"
    FORMATTING = "formatting"
    EXPORTING = "exporting"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class ChunkStatusSchema(str, Enum):
    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"


class TranscriptionModeSchema(str, Enum):
    VERBATIM = "verbatim"
    CLEAN = "clean"


class ProcessingModeSchema(str, Enum):
    TRANSCRIPT_ONLY = "transcript_only"
    AUDIO_ONLY = "audio_only"
    AUDIO_AND_TRANSCRIPT = "audio_and_transcript"


class ResourceProfileSchema(str, Enum):
    LOW = "low"
    BALANCED = "balanced"
    PERFORMANCE = "performance"


VALID_ENGINE_IDS = frozenset({
    "qwen-cleo",
    "qwen3-asr",
    "faster-whisper",
    "transformers-whisper",
    "mock-asr",
})

VALID_COMPUTE_DEVICES = frozenset({"auto", "cuda", "cpu"})

VALID_EXPORT_FORMATS = frozenset({"docx", "txt", "json", "srt", "vtt"})

VALID_PROCESSING_MODES = frozenset({"transcript_only", "audio_only", "audio_and_transcript"})

VALID_RESOURCE_PROFILES = frozenset({"low", "balanced", "performance"})

VALID_AUDIO_DELIVERABLE_FORMATS = frozenset({"mp3", "wav", "m4a"})


# ── Request Schemas ──────────────────────────────────────────────────


class TranscriptionJobCreate(BaseModel):
    """Parameters submitted when uploading an audio/video recording."""
    engine: str = Field(
        default="qwen-cleo",
        description="ASR engine identifier: qwen-cleo, qwen3-asr, faster-whisper, mock-asr",
    )
    model: str = Field(
        default="mohammedaly22/QwenCleo-ASR",
        description="Model name or HF repo ID",
    )
    device: str = Field(
        default="auto",
        description="Compute device: auto, cuda, or cpu",
    )
    mode: TranscriptionModeSchema = Field(
        default=TranscriptionModeSchema.CLEAN,
        description="Presentation mode: clean or verbatim",
    )
    processing_mode: str = Field(
        default="transcript_only",
        description="Smart processing mode: transcript_only, audio_only, audio_and_transcript",
    )
    output_audio_format: str | None = Field(
        default=None,
        description="Output audio format for deliverables: mp3, wav, m4a",
    )
    selected_audio_stream_index: int = Field(
        default=0,
        ge=0,
        description="Zero-based audio stream index selected by the user",
    )
    resource_profile: str = Field(
        default="balanced",
        description="Resource allocation profile: low, balanced, performance",
    )

    model_config = {
        "json_schema_extra": {
            "example": {
                "engine": "qwen-cleo",
                "model": "mohammedaly22/QwenCleo-ASR",
                "device": "auto",
                "mode": "clean",
                "processing_mode": "transcript_only",
                "output_audio_format": "mp3",
                "selected_audio_stream_index": 0,
                "resource_profile": "balanced",
            }
        }
    }

    @field_validator("processing_mode")
    @classmethod
    def validate_processing_mode(cls, v: str) -> str:
        if v not in VALID_PROCESSING_MODES:
            raise ValueError(f"Invalid processing mode '{v}'. Must be one of: {sorted(VALID_PROCESSING_MODES)}")
        return v

    @field_validator("resource_profile")
    @classmethod
    def validate_resource_profile(cls, v: str) -> str:
        if v not in VALID_RESOURCE_PROFILES:
            raise ValueError(f"Invalid resource profile '{v}'. Must be one of: {sorted(VALID_RESOURCE_PROFILES)}")
        return v

    @field_validator("output_audio_format")
    @classmethod
    def validate_output_audio_format(cls, v: str | None) -> str | None:
        if v is not None and v.lower() not in VALID_AUDIO_DELIVERABLE_FORMATS:
            raise ValueError(f"Invalid output audio format '{v}'. Must be one of: {sorted(VALID_AUDIO_DELIVERABLE_FORMATS)}")
        return v.lower() if v else None

    @field_validator("engine")
    @classmethod
    def validate_engine(cls, v: str) -> str:
        if not v or v == "string" or v not in VALID_ENGINE_IDS:
            raise ValueError(
                f"Invalid ASR engine '{v}'. Must be one of: {sorted(VALID_ENGINE_IDS)}"
            )
        return v

    @field_validator("device")
    @classmethod
    def validate_device(cls, v: str) -> str:
        if not v or v == "string" or v not in VALID_COMPUTE_DEVICES:
            raise ValueError(
                f"Invalid compute device '{v}'. Must be one of: {sorted(VALID_COMPUTE_DEVICES)}"
            )
        return v

    @field_validator("model")
    @classmethod
    def validate_model(cls, v: str) -> str:
        if not v or v == "string" or not v.strip():
            raise ValueError("Model parameter cannot be empty or 'string'.")
        return v.strip()


class TranscriptUpdate(BaseModel):
    """Update manually edited transcript text."""
    edited_text: str = Field(..., description="User-edited transcript text")


class SettingsUpdate(BaseModel):
    """Update persistent user preferences."""
    default_engine: str | None = Field(
        default=None,
        description="Default ASR engine (e.g. qwen-cleo, faster-whisper, mock-asr)",
    )
    default_model: str | None = Field(
        default=None,
        description="Default model repo ID or name",
    )
    preferred_device: str | None = Field(
        default=None,
        description="Preferred compute device: auto, cuda, or cpu",
    )
    default_transcription_mode: str | None = Field(
        default=None,
        description="Default mode: clean or verbatim",
    )
    default_export_format: str | None = Field(
        default=None,
        description="Default export format: docx, txt, json, srt, or vtt",
    )
    ffmpeg_path: str | None = Field(
        default=None,
        description="Custom path to ffmpeg executable",
    )

    model_config = {
        "json_schema_extra": {
            "example": {
                "default_engine": "qwen-cleo",
                "default_model": "mohammedaly22/QwenCleo-ASR",
                "preferred_device": "auto",
                "default_transcription_mode": "clean",
                "default_export_format": "docx",
            }
        }
    }

    @field_validator("default_engine")
    @classmethod
    def validate_default_engine(cls, v: str | None) -> str | None:
        if v is not None:
            if v == "string" or v not in VALID_ENGINE_IDS:
                raise ValueError(
                    f"Invalid default_engine '{v}'. Must be one of: {sorted(VALID_ENGINE_IDS)}"
                )
        return v

    @field_validator("default_model")
    @classmethod
    def validate_default_model(cls, v: str | None) -> str | None:
        if v is not None:
            if v == "string" or not v.strip():
                raise ValueError("Invalid default_model. Model ID cannot be 'string' or empty.")
            return v.strip()
        return v

    @field_validator("preferred_device")
    @classmethod
    def validate_preferred_device(cls, v: str | None) -> str | None:
        if v is not None:
            if v == "string" or v not in VALID_COMPUTE_DEVICES:
                raise ValueError(
                    f"Invalid preferred_device '{v}'. Must be one of: {sorted(VALID_COMPUTE_DEVICES)}"
                )
        return v

    @field_validator("default_transcription_mode")
    @classmethod
    def validate_default_mode(cls, v: str | None) -> str | None:
        if v is not None:
            if v not in {"clean", "verbatim"}:
                raise ValueError(
                    f"Invalid default_transcription_mode '{v}'. Must be one of: ['clean', 'verbatim']"
                )
        return v

    @field_validator("default_export_format")
    @classmethod
    def validate_default_export_format(cls, v: str | None) -> str | None:
        if v is not None:
            if v == "string" or v not in VALID_EXPORT_FORMATS:
                raise ValueError(
                    f"Invalid default_export_format '{v}'. Must be one of: {sorted(VALID_EXPORT_FORMATS)}"
                )
        return v

    def validate_fields(self) -> None:
        """Validate input values against recognized domains (legacy helper)."""
        pass


# ── Response Schemas ─────────────────────────────────────────────────


class AudioChunkResponse(BaseModel):
    """Schema for individual audio chunk info."""
    id: str
    chunk_index: int
    start_time: float
    end_time: float
    status: str
    raw_text: str | None = None
    error_message: str | None = None
    retry_count: int = 0
    created_at: datetime
    processed_at: datetime | None = None

    model_config = {"from_attributes": True}


class TranscriptResponse(BaseModel):
    """Full transcript result containing raw, formatted, and edited versions."""
    id: str
    job_id: str
    raw_text: str | None = None
    formatted_text: str | None = None
    edited_text: str | None = None
    version: int = 1
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class TranscriptionJobSummary(BaseModel):
    """Summary representation for list views and queue monitoring."""
    id: str
    original_filename: str
    file_size: int
    duration_seconds: float | None = None
    media_type: str
    selected_engine: str
    selected_model: str
    selected_device: str
    selected_mode: str
    processing_mode: str = "transcript_only"
    output_audio_format: str | None = None
    output_audio_path: str | None = None
    output_audio_size: int | None = None
    selected_audio_stream_index: int = 0
    resource_profile: str = "balanced"
    status: str
    progress_percentage: float = 0.0
    total_chunks: int = 0
    completed_chunks: int = 0
    failed_chunks: int = 0
    current_stage: str
    error_message: str | None = None
    created_at: datetime
    started_at: datetime | None = None
    completed_at: datetime | None = None
    updated_at: datetime

    model_config = {"from_attributes": True}


# ── Media Probing & Multi-Audio Stream Schemas (Prompt 4.4) ───────────


class AudioStreamInfo(BaseModel):
    """Detailed stream metadata for user selection when multi-audio tracks exist."""
    index: int  # Container global stream index (matches FFprobe)
    audio_index: int = 0  # Audio-relative index (0, 1, 2...)
    codec: str
    sample_rate: int = 0
    channels: int = 1
    channel_layout: str | None = None
    bit_rate: int | None = None
    title: str | None = None
    language: str | None = None


class MediaProbeResponse(BaseModel):
    """Result of deep media inspection prior to job processing."""
    duration_seconds: float = 0.0
    container_format: str = "unknown"
    file_size_bytes: int = 0
    has_video: bool = False
    video_codec: str | None = None
    audio_stream_count: int = 0
    audio_streams: list[AudioStreamInfo] = []
    default_stream_index: int = 0


# ── Resource Monitoring Schema (Prompt 4.4) ──────────────────────────


class ResourceMonitorResponse(BaseModel):
    """Real-time physical hardware and process metrics without fabricated stats."""
    timestamp: datetime
    process_cpu_percent: float = 0.0
    process_ram_mb: float = 0.0
    system_cpu_percent: float = 0.0
    system_ram_total_mb: float = 0.0
    system_ram_available_mb: float = 0.0
    system_ram_percent: float = 0.0
    gpu: dict[str, Any] | None = None
    active_jobs_count: int = 0
    loaded_model_id: str | None = None
    loaded_engine_id: str | None = None
    model_lifecycle_state: str = "not_loaded"
    idle_timeout_seconds: int = 600


class TranscriptionJobDetail(TranscriptionJobSummary):
    """Full job details including chunks and transcript."""
    chunks: list[AudioChunkResponse] = []
    transcript: TranscriptResponse | None = None

    model_config = {"from_attributes": True}


class TranscriptionJobList(BaseModel):
    """Paginated list of transcription jobs."""
    items: list[TranscriptionJobSummary]
    total: int
    page: int = 1
    page_size: int = 20


class ApplicationSettingsResponse(BaseModel):
    """Persistent application settings response."""
    default_engine: str
    default_model: str
    preferred_device: str
    default_transcription_mode: str
    default_export_format: str
    ffmpeg_path: str | None = None
    data_directory: str | None = None

    model_config = {"from_attributes": True}


# ── Progress WebSocket Message ───────────────────────────────────────


class JobProgressEvent(BaseModel):
    """Real-time event pushed over WebSocket."""
    job_id: str
    status: str
    current_stage: str
    progress_percentage: float
    total_chunks: int
    completed_chunks: int
    current_chunk_index: int | None = None
    error_message: str | None = None
    estimated_seconds_remaining: float | None = None


# ── Engine and Capability Schemas ────────────────────────────────────


class EngineCapabilitySchema(BaseModel):
    engine_id: str
    display_name: str
    model_id: str
    default_model: str | None = None
    supported_devices: list[str] = []
    supported_precisions: list[str] = []
    supports_timestamps: bool = True
    timestamp_granularity: str = "chunk"  # "chunk", "word", or "none"
    supported_languages: list[str] = []
    description: str = ""
    is_installed: bool = True
    is_downloaded: bool = False
    weights_available: bool = False
    is_loaded: bool = False
    is_active: bool = False
    readiness_status: str = "ready"
    status_message: str = "Ready"

    model_config = {"from_attributes": True}


# ── Model Download Schemas ───────────────────────────────────────────


class ModelDownloadRequest(BaseModel):
    """Request to initiate model weights download."""
    model_id: str = Field(
        ...,
        description="Registered Hugging Face model identifier",
        examples=["mohammedaly22/whisper-large-v3-turbo-egyptian-code-switching"],
    )


class ModelDownloadProgressResponse(BaseModel):
    """Real-time progress reporting for model downloads."""
    model_id: str
    status: str  # idle | downloading | ready | failed | cancelled
    downloaded_bytes: int = 0
    total_bytes: int = 0
    progress_percentage: float = 0.0
    current_file: str | None = None
    elapsed_seconds: float = 0.0
    speed_kbps: float = 0.0
    error_message: str | None = None


class ModelInfoResponse(BaseModel):
    """Detailed model metadata, hardware requirements, and local status."""
    model_id: str
    engine: str
    display_name: str
    size_display: str
    expected_size_bytes: int
    required_storage_mb: int
    target: str
    license: str
    architecture: str
    is_downloaded: bool
    readiness_status: str
    status_message: str
    local_dir: str
    download_progress: ModelDownloadProgressResponse | None = None


# ── Large File Resumable Upload Schemas ──────────────────────────────


class UploadSessionCreate(BaseModel):
    """Initiate a resumable chunked upload session for large media files."""
    filename: str = Field(..., min_length=1, max_length=500, description="Original filename of the media recording")
    file_size_bytes: int = Field(..., gt=0, description="Total expected file size in bytes")
    chunk_size_bytes: int = Field(
        default=64 * 1024 * 1024,
        gt=0,
        description="Client slice chunk size in bytes (default: 64 MB = 67,108,864 bytes)",
    )
    engine: str = Field(default="qwen-cleo", description="Pre-selected ASR engine")
    model: str = Field(default="mohammedaly22/QwenCleo-ASR", description="Pre-selected ASR model")
    device: str = Field(default="auto", description="Compute device: auto, cuda, or cpu")
    mode: str = Field(default="clean", description="Presentation mode: clean or verbatim")
    processing_mode: str = Field(
        default="transcript_only",
        description="Smart processing mode: transcript_only, audio_only, audio_and_transcript",
    )
    output_audio_format: str | None = Field(
        default=None,
        description="Output audio format for deliverables: mp3, wav, m4a",
    )
    selected_audio_stream_index: int = Field(
        default=0,
        ge=0,
        description="Zero-based audio stream index selected by the user",
    )
    resource_profile: str = Field(
        default="balanced",
        description="Resource allocation profile: low, balanced, performance",
    )


class UploadSessionResponse(BaseModel):
    """State, progress, and resume information for an upload session."""
    session_id: str
    original_filename: str
    file_size_bytes: int
    chunk_size_bytes: int
    total_chunks: int
    uploaded_chunks: int
    uploaded_bytes: int
    next_chunk_index: int
    progress_percentage: float
    status: str
    processing_mode: str = "transcript_only"
    output_audio_format: str | None = None
    selected_audio_stream_index: int = 0
    resource_profile: str = "balanced"
    error_message: str | None = None
    created_job_id: str | None = None
    created_at: datetime
    updated_at: datetime
    expires_at: datetime


class UploadChunkResponse(BaseModel):
    """Confirmation and progress update following a successfully persisted chunk."""
    session_id: str
    chunk_index: int
    chunk_bytes: int
    uploaded_bytes: int
    total_bytes: int
    uploaded_chunks: int
    total_chunks: int
    next_chunk_index: int
    progress_percentage: float
    is_complete: bool
    status: str


# ── AI Transcript Correction Schemas (Prompt 5.0) ───────────────────


class CorrectionSuggestionResponse(BaseModel):
    """An individual suggested correction with confidence and audio mapping."""
    id: str
    run_id: str
    job_id: str
    chunk_index: int | None = None
    chunk_id: str | None = None
    original_text: str
    suggested_text: str
    category: str
    explanation: str
    confidence: str
    requires_audio_review: bool = False
    status: str
    start_char: int
    end_char: int
    context_prefix: str | None = None
    context_suffix: str | None = None
    applied_start_char: int | None = None
    applied_end_char: int | None = None
    audio_start_time: float | None = None
    audio_end_time: float | None = None
    created_at: datetime
    reviewed_at: datetime | None = None

    model_config = ConfigDict(from_attributes=True)


class CorrectionRunResponse(BaseModel):
    """Summary of a transcript correction run."""
    id: str
    job_id: str
    provider: str
    model_name: str
    model_version: str
    status: str
    total_suggestions: int
    accepted_count: int
    rejected_count: int
    applied_count: int
    reverted: bool
    source_text_hash: str | None = None
    error_message: str | None = None
    processing_time_seconds: float | None = None
    peak_ram_mb: float | None = None
    peak_cpu_percent: float | None = None
    created_at: datetime
    completed_at: datetime | None = None

    model_config = ConfigDict(from_attributes=True)


class CorrectionRunDetailResponse(CorrectionRunResponse):
    """Full detail of a correction run including all suggestions."""
    suggestions: list[CorrectionSuggestionResponse] = []


class CorrectionStartRequest(BaseModel):
    """Request to initiate an AI correction run for a completed transcription."""
    provider: Literal["auto", "rule-based", "ollama"] = "auto"
    model_name: str | None = None


class CorrectionStatusResponse(BaseModel):
    """Status of available AI correction engines on the host."""
    llm_available: bool
    llm_provider: str | None = None
    available_models: list[str] = []
    active_engine: str
    engine_description: str


class TranscriptRevisionResponse(BaseModel):
    """A historical snapshot or revision of transcript text."""
    id: str
    job_id: str
    transcript_id: str
    revision_type: str
    text: str
    version: int
    run_id: str | None = None
    comment: str | None = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)




