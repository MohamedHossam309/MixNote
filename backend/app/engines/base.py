"""
ASR engine abstract base class and common data models.

Defines the ASREngine interface implemented by all model providers
(QwenCleo, Qwen3-ASR, Faster-Whisper, Transformers-Whisper, and Mock).
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class WordTimestamp:
    """Word-level timing information (optional, engine-dependent)."""
    word: str
    start: float
    end: float
    confidence: float | None = None


@dataclass
class TranscriptionSegment:
    """Result from transcribing an audio chunk or full clip."""
    text: str
    start_time: float | None = None
    end_time: float | None = None
    language: str | None = None
    confidence: float | None = None
    words: list[WordTimestamp] | None = None


@dataclass
class EngineCapabilities:
    """Declared capabilities of an ASR engine."""
    engine_id: str
    display_name: str
    default_model: str
    supported_devices: list[str] = field(default_factory=lambda: ["cuda", "cpu"])
    supported_precisions: list[str] = field(default_factory=lambda: ["float16", "float32"])
    supports_timestamps: bool = True
    timestamp_granularity: str = "chunk"  # "chunk", "word", or "none"
    supports_prompt_context: bool = False
    supported_languages: list[str] = field(
        default_factory=lambda: ["ar", "en", "mixed"]
    )
    description: str = ""


class ASREngine(ABC):
    """
    Common interface for all MixNote speech recognition engines.
    """

    @abstractmethod
    def load(
        self,
        model_id: str | None = None,
        device: str = "auto",
        precision: str = "float16",
    ) -> None:
        """
        Load model weights into memory.
        
        Args:
            model_id: Model repository ID or path.
            device: 'cuda', 'cpu', or 'auto'.
            precision: 'float16', 'float32', or 'bfloat16' (if supported).
        """
        ...

    @abstractmethod
    def transcribe(
        self,
        audio_path: Path,
        language: str | None = None,
        context_prompt: str | None = None,
    ) -> list[TranscriptionSegment]:
        """
        Transcribe an audio file.

        Args:
            audio_path: Path to 16kHz mono WAV file.
            language: Target speech language (e.g. 'ar', 'en') or None for auto.
            context_prompt: Context from previous chunks (if supported).

        Returns:
            List of transcription segments.
        """
        ...

    @abstractmethod
    def unload(self) -> None:
        """Unload model from GPU and RAM, releasing memory."""
        ...

    @property
    @abstractmethod
    def is_loaded(self) -> bool:
        """Whether the model weights are loaded and ready for inference."""
        ...

    @abstractmethod
    def get_device_info(self) -> dict[str, Any]:
        """Return information about the device currently used (device, precision, VRAM)."""
        ...

    @abstractmethod
    def get_model_info(self) -> dict[str, Any]:
        """Return information about the loaded model ID and architecture."""
        ...

    @abstractmethod
    def supports_timestamps(self) -> bool:
        """Whether this engine produces timestamps for transcription segments."""
        ...

    @abstractmethod
    def get_capabilities(self) -> EngineCapabilities:
        """Return declared capabilities of this engine."""
        ...
