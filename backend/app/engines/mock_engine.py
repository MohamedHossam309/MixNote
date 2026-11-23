"""
Mock ASR Engine for unit and integration testing.

Allows testing the entire transcription pipeline, chunking, deduplication,
WebSockets, recovery, and exports without requiring model weights to be downloaded.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from app.engines.base import ASREngine, EngineCapabilities, TranscriptionSegment

logger = logging.getLogger(__name__)

SAMPLE_BILINGUAL_RESPONSES = [
    "النهارده هنتكلم عن مفهوم الـ Network Security",
    "Security وإزاي الـ Firewall بيحمي الـ Network من الـ Attacks المختلفة",
    "وعلشان نفهم الـ Penetration Testing لازم نطبق على معمل حقيقي",
]


class MockASREngine(ASREngine):
    """Mock engine simulating Egyptian Arabic-English code-switched ASR."""

    def __init__(self) -> None:
        self._is_loaded = False
        self._model_id: str | None = None
        self._device: str = "cpu"
        self._call_count = 0

    def get_capabilities(self) -> EngineCapabilities:
        return EngineCapabilities(
            engine_id="mock-asr",
            display_name="Mock ASR Engine (Testing)",
            default_model="mock-v1",
            supported_devices=["cpu", "cuda"],
            supported_precisions=["float32"],
            supports_timestamps=True,
            timestamp_granularity="chunk",
            supports_prompt_context=True,
            supported_languages=["ar", "en", "mixed"],
            description="Mock engine for testing pipeline flow without downloading model weights.",
        )

    def load(
        self,
        model_id: str | None = None,
        device: str = "auto",
        precision: str = "float32",
    ) -> None:
        self._is_loaded = True
        self._model_id = model_id or "mock-v1"
        self._device = device if device != "auto" else "cpu"
        logger.info("Mock ASR engine loaded (%s on %s)", self._model_id, self._device)

    def transcribe(
        self,
        audio_path: Path,
        language: str | None = None,
        context_prompt: str | None = None,
    ) -> list[TranscriptionSegment]:
        if not self._is_loaded:
            raise RuntimeError("Mock ASR engine is not loaded")

        idx = self._call_count % len(SAMPLE_BILINGUAL_RESPONSES)
        text = SAMPLE_BILINGUAL_RESPONSES[idx]
        self._call_count += 1

        return [
            TranscriptionSegment(
                text=text,
                language="ar",
                confidence=0.95,
            )
        ]

    def unload(self) -> None:
        self._is_loaded = False
        self._model_id = None
        logger.info("Mock ASR engine unloaded")

    @property
    def is_loaded(self) -> bool:
        return self._is_loaded

    def get_device_info(self) -> dict[str, Any]:
        return {
            "device": self._device,
            "precision": "float32",
            "is_loaded": self._is_loaded,
        }

    def get_model_info(self) -> dict[str, Any]:
        return {
            "engine": "mock-asr",
            "model_id": self._model_id,
            "is_loaded": self._is_loaded,
        }

    def supports_timestamps(self) -> bool:
        return True
