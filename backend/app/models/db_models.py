"""
SQLAlchemy ORM models for the MixNote database.

Tables:
- transcription_jobs: Full lifecycle state of each audio/video transcription.
- audio_chunks: Speech-segmented audio chunks with individual timing and raw text.
- transcripts: Preserves original raw text separate from clean formatted and edited text.
- application_settings: Persistent local configuration.
"""

from __future__ import annotations

import enum
import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _new_uuid() -> str:
    return str(uuid.uuid4())


class JobStatus(str, enum.Enum):
    """Lifecycle states for a transcription job."""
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
    PAUSED = "paused"
    FAILED = "failed"
    CANCELLED = "cancelled"


class ChunkStatus(str, enum.Enum):
    """Processing status of an individual audio chunk."""
    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"


class TranscriptionMode(str, enum.Enum):
    """Transcription presentation mode."""
    VERBATIM = "verbatim"
    CLEAN = "clean"


class ProcessingMode(str, enum.Enum):
    """Smart processing mode defining the job deliverables."""
    TRANSCRIPT_ONLY = "transcript_only"
    AUDIO_ONLY = "audio_only"
    AUDIO_AND_TRANSCRIPT = "audio_and_transcript"


class ResourceProfile(str, enum.Enum):
    """Resource intensity profile."""
    LOW = "low"
    BALANCED = "balanced"
    PERFORMANCE = "performance"


class UploadSessionStatus(str, enum.Enum):
    """Lifecycle status of a resumable chunked upload session."""
    ACTIVE = "active"
    PAUSED = "paused"
    INTERRUPTED = "interrupted"
    VERIFYING = "verifying"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    FAILED = "failed"


class TranscriptionJob(Base):
    """A transcription job for an uploaded audio/video recording."""

    __tablename__ = "transcription_jobs"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=_new_uuid
    )
    original_filename: Mapped[str] = mapped_column(String(500), nullable=False)
    internal_filename: Mapped[str] = mapped_column(String(500), nullable=False)
    file_path: Mapped[str] = mapped_column(String(1000), nullable=False)
    file_size: Mapped[int] = mapped_column(Integer, default=0)
    duration_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    media_type: Mapped[str] = mapped_column(String(50), default="audio")

    # Engine and hardware configuration
    selected_engine: Mapped[str] = mapped_column(String(50), default="qwen-cleo")
    selected_model: Mapped[str] = mapped_column(
        String(200), default="mohammedaly22/QwenCleo-ASR"
    )
    selected_device: Mapped[str] = mapped_column(String(20), default="auto")
    selected_mode: Mapped[str] = mapped_column(String(20), default="clean")

    # Smart Processing Modes & Deliverables (Prompt 4.4)
    processing_mode: Mapped[str] = mapped_column(
        String(50), default=ProcessingMode.TRANSCRIPT_ONLY.value
    )
    output_audio_path: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    output_audio_format: Mapped[str | None] = mapped_column(String(20), nullable=True)
    output_audio_size: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    selected_audio_stream_index: Mapped[int] = mapped_column(Integer, default=0)
    resource_profile: Mapped[str] = mapped_column(
        String(30), default=ResourceProfile.BALANCED.value
    )

    # Status and progress tracking
    status: Mapped[str] = mapped_column(String(50), default=JobStatus.QUEUED.value)
    progress_percentage: Mapped[float] = mapped_column(Float, default=0.0)
    total_chunks: Mapped[int] = mapped_column(Integer, default=0)
    completed_chunks: Mapped[int] = mapped_column(Integer, default=0)
    failed_chunks: Mapped[int] = mapped_column(Integer, default=0)
    current_stage: Mapped[str] = mapped_column(String(100), default="queued")
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Timestamps
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow
    )
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )

    # Relationships
    chunks: Mapped[list[AudioChunk]] = relationship(
        "AudioChunk",
        back_populates="job",
        cascade="all, delete-orphan",
        order_by="AudioChunk.chunk_index",
    )
    transcript: Mapped[Transcript | None] = relationship(
        "Transcript",
        back_populates="job",
        uselist=False,
        cascade="all, delete-orphan",
    )
    correction_runs: Mapped[list[CorrectionRun]] = relationship(
        "CorrectionRun",
        back_populates="job",
        cascade="all, delete-orphan",
        order_by="CorrectionRun.created_at.desc()",
    )

    def __repr__(self) -> str:
        return (
            f"<TranscriptionJob id={self.id[:8]}... "
            f"file='{self.original_filename}' "
            f"status={self.status}>"
        )


class AudioChunk(Base):
    """An individual segmented audio slice of a transcription job."""

    __tablename__ = "audio_chunks"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=_new_uuid
    )
    job_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("transcription_jobs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    start_time: Mapped[float] = mapped_column(Float, nullable=False)
    end_time: Mapped[float] = mapped_column(Float, nullable=False)
    audio_path: Mapped[str] = mapped_column(String(1000), nullable=False)
    status: Mapped[str] = mapped_column(String(50), default=ChunkStatus.PENDING.value)
    raw_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    retry_count: Mapped[int] = mapped_column(Integer, default=0)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow
    )
    processed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # Relationship
    job: Mapped[TranscriptionJob] = relationship(
        "TranscriptionJob", back_populates="chunks"
    )

    def __repr__(self) -> str:
        return (
            f"<AudioChunk #{self.chunk_index} "
            f"[{self.start_time:.1f}s-{self.end_time:.1f}s] "
            f"status={self.status}>"
        )


class Transcript(Base):
    """
    Transcript storage separating raw verbatim transcription from clean
    formatting and manual edits.
    """

    __tablename__ = "transcripts"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=_new_uuid
    )
    job_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("transcription_jobs.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    raw_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    formatted_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    edited_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )

    # Relationship
    job: Mapped[TranscriptionJob] = relationship(
        "TranscriptionJob", back_populates="transcript"
    )
    revisions: Mapped[list["TranscriptRevision"]] = relationship(
        "TranscriptRevision",
        back_populates="transcript",
        cascade="all, delete-orphan",
        order_by="TranscriptRevision.version",
    )

    def __repr__(self) -> str:
        return f"<Transcript job_id={self.job_id[:8]}... version={self.version}>"


class TranscriptRevision(Base):
    """
    Historical snapshot of transcript text, preserving initial output,
    manual user edits, pre-correction states, and post-correction outputs separately.
    """
    __tablename__ = "transcript_revisions"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=_new_uuid
    )
    job_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("transcription_jobs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    transcript_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("transcripts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    revision_type: Mapped[str] = mapped_column(
        String(50), nullable=False
    )  # 'initial', 'manual_edit', 'pre_ai_correction', 'ai_correction_applied', 'revert'
    text: Mapped[str] = mapped_column(Text, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    run_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow
    )

    transcript: Mapped["Transcript"] = relationship(
        "Transcript", back_populates="revisions"
    )

    def __repr__(self) -> str:
        return (
            f"<TranscriptRevision id={self.id[:8]}... "
            f"type={self.revision_type} v={self.version}>"
        )


class ApplicationSettings(Base):
    """Persistent local user and application preferences."""

    __tablename__ = "application_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    default_engine: Mapped[str] = mapped_column(String(50), default="qwen-cleo")
    default_model: Mapped[str] = mapped_column(
        String(200), default="mohammedaly22/QwenCleo-ASR"
    )
    preferred_device: Mapped[str] = mapped_column(String(20), default="auto")
    default_transcription_mode: Mapped[str] = mapped_column(
        String(20), default="clean"
    )
    default_export_format: Mapped[str] = mapped_column(String(20), default="docx")
    ffmpeg_path: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    data_directory: Mapped[str | None] = mapped_column(String(1000), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )


class UploadSession(Base):
    """
    Persistent state tracking for large, resumable multi-chunk file uploads.
    Supports incremental 64 MB chunk appending directly to disk with zero duplicate memory/storage overhead.
    """

    __tablename__ = "upload_sessions"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=_new_uuid
    )
    original_filename: Mapped[str] = mapped_column(String(500), nullable=False)
    file_size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    chunk_size_bytes: Mapped[int] = mapped_column(
        Integer, default=64 * 1024 * 1024
    )
    total_chunks: Mapped[int] = mapped_column(Integer, nullable=False)
    uploaded_chunks: Mapped[int] = mapped_column(Integer, default=0)
    uploaded_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    part_file_path: Mapped[str] = mapped_column(String(1000), nullable=False)

    # Transcription parameters pre-selected by the user
    selected_engine: Mapped[str] = mapped_column(String(50), default="qwen-cleo")
    selected_model: Mapped[str] = mapped_column(
        String(200), default="mohammedaly22/QwenCleo-ASR"
    )
    selected_device: Mapped[str] = mapped_column(String(20), default="auto")
    selected_mode: Mapped[str] = mapped_column(String(20), default="clean")

    # Smart Processing Modes & Deliverables (Prompt 4.4)
    processing_mode: Mapped[str] = mapped_column(
        String(50), default=ProcessingMode.TRANSCRIPT_ONLY.value
    )
    output_audio_path: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    output_audio_format: Mapped[str | None] = mapped_column(String(20), nullable=True)
    output_audio_size: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    selected_audio_stream_index: Mapped[int] = mapped_column(Integer, default=0)
    resource_profile: Mapped[str] = mapped_column(
        String(30), default=ResourceProfile.BALANCED.value
    )

    # Session Lifecycle: active | paused | interrupted | verifying | completed | cancelled | failed
    status: Mapped[str] = mapped_column(
        String(50), default=UploadSessionStatus.ACTIVE.value
    )
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_job_id: Mapped[str | None] = mapped_column(String(36), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )

    def __repr__(self) -> str:
        return (
            f"<UploadSession id={self.id[:8]}... "
            f"file='{self.original_filename}' "
            f"progress={self.uploaded_bytes}/{self.file_size_bytes} "
            f"status={self.status}>"
        )


class CorrectionCategory(str, enum.Enum):
    """Categorization of proposed transcript corrections (Prompt 5.0)."""
    SPELLING = "spelling"
    DIALECT = "dialect"
    CODE_SWITCHING = "code_switching"
    CYBERSECURITY = "cybersecurity"
    FORMATTING = "formatting"
    HALLUCINATION_SUSPICIOUS = "hallucination_suspicious"


class ConfidenceTier(str, enum.Enum):
    """Confidence tier for proposed corrections."""
    HIGH = "High"
    MEDIUM = "Medium"
    LOW = "Low"


class SuggestionStatus(str, enum.Enum):
    """Review state of a proposed correction."""
    PENDING = "pending"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    STALE = "stale"
    CONFLICT = "conflict"


class CorrectionRunStatus(str, enum.Enum):
    """Lifecycle status of an AI correction run."""
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class CorrectionRun(Base):
    """
    An independent post-ASR review run for a transcription job (Prompt 5.0).
    Preserves raw_text intact and maintains independent versions of suggestions.
    """
    __tablename__ = "correction_runs"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=_new_uuid
    )
    job_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("transcription_jobs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    provider: Mapped[str] = mapped_column(String(50), default="rule-based")
    model_name: Mapped[str] = mapped_column(String(100), default="mixnote-acoustic-linguistic-v1")
    model_version: Mapped[str] = mapped_column(String(50), default="1.0.0")
    status: Mapped[str] = mapped_column(String(50), default=CorrectionRunStatus.PENDING.value)
    total_suggestions: Mapped[int] = mapped_column(Integer, default=0)
    accepted_count: Mapped[int] = mapped_column(Integer, default=0)
    rejected_count: Mapped[int] = mapped_column(Integer, default=0)
    applied_count: Mapped[int] = mapped_column(Integer, default=0)
    reverted: Mapped[bool] = mapped_column(Boolean, default=False)
    source_text_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    pre_correction_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    processing_time_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    peak_ram_mb: Mapped[float | None] = mapped_column(Float, nullable=True)
    peak_cpu_percent: Mapped[float | None] = mapped_column(Float, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    job: Mapped["TranscriptionJob"] = relationship(
        "TranscriptionJob", back_populates="correction_runs"
    )
    suggestions: Mapped[list["CorrectionSuggestion"]] = relationship(
        "CorrectionSuggestion",
        back_populates="run",
        cascade="all, delete-orphan",
        order_by="CorrectionSuggestion.start_char",
    )

    def __repr__(self) -> str:
        return (
            f"<CorrectionRun id={self.id[:8]}... "
            f"job={self.job_id[:8]}... "
            f"provider={self.provider} "
            f"status={self.status} "
            f"suggestions={self.total_suggestions}>"
        )


class CorrectionSuggestion(Base):
    """
    An individual suggested correction generated during a correction run (Prompt 5.0).
    Requires explicit user review (acceptance/rejection) and maps to original audio.
    """
    __tablename__ = "correction_suggestions"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=_new_uuid
    )
    run_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("correction_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    job_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("transcription_jobs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    chunk_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    chunk_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    original_text: Mapped[str] = mapped_column(Text, nullable=False)
    suggested_text: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(
        String(50), default=CorrectionCategory.CYBERSECURITY.value
    )
    explanation: Mapped[str] = mapped_column(Text, default="")
    confidence: Mapped[str] = mapped_column(
        String(20), default=ConfidenceTier.HIGH.value
    )
    requires_audio_review: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(
        String(20), default=SuggestionStatus.PENDING.value
    )
    start_char: Mapped[int] = mapped_column(Integer, default=0)
    end_char: Mapped[int] = mapped_column(Integer, default=0)
    context_prefix: Mapped[str | None] = mapped_column(String(100), nullable=True)
    context_suffix: Mapped[str | None] = mapped_column(String(100), nullable=True)
    applied_start_char: Mapped[int | None] = mapped_column(Integer, nullable=True)
    applied_end_char: Mapped[int | None] = mapped_column(Integer, nullable=True)
    audio_start_time: Mapped[float | None] = mapped_column(Float, nullable=True)
    audio_end_time: Mapped[float | None] = mapped_column(Float, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    run: Mapped["CorrectionRun"] = relationship(
        "CorrectionRun", back_populates="suggestions"
    )

    def __repr__(self) -> str:
        return (
            f"<CorrectionSuggestion id={self.id[:8]}... "
            f"'{self.original_text}' -> '{self.suggested_text}' "
            f"category={self.category} status={self.status}>"
        )







