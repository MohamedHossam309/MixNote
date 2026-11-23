"""
Qwen3-ASR engine adapter for Alibaba Qwen3-ASR models.

Supports:
- Qwen/Qwen3-ASR-0.6B (low-resource option fitting comfortably in 4 GB VRAM)
- Qwen/Qwen3-ASR-1.7B
"""

from __future__ import annotations

import gc
import logging
from pathlib import Path
from typing import Any

from app.engines.base import ASREngine, EngineCapabilities, TranscriptionSegment
from app.utils.system_info import get_gpu_info

logger = logging.getLogger(__name__)


class Qwen3ASREngine(ASREngine):
    """
    Adapter for official Qwen3-ASR models (0.6B and 1.7B).
    """

    DEFAULT_MODEL_ID = "Qwen/Qwen3-ASR-0.6B"

    def __init__(self) -> None:
        self._model = None
        self._model_id: str | None = None
        self._device: str = "cpu"
        self._precision: str = "float32"

    def get_capabilities(self) -> EngineCapabilities:
        return EngineCapabilities(
            engine_id="qwen3-asr",
            display_name="Qwen3-ASR (Alibaba)",
            default_model=self.DEFAULT_MODEL_ID,
            supported_devices=["cuda", "cpu"],
            supported_precisions=["float16", "float32"],
            supports_timestamps=False,
            timestamp_granularity="chunk",
            supports_prompt_context=False,
            supported_languages=["ar", "en", "mixed", "zh"],
            description=(
                "Official Qwen3-ASR base models. 0.6B runs fast within 4 GB VRAM, "
                "1.7B offers higher base accuracy."
            ),
        )

    def load(
        self,
        model_id: str | None = None,
        device: str = "auto",
        precision: str = "float16",
    ) -> None:
        import torch

        target_model = model_id or self.DEFAULT_MODEL_ID
        gpu_info = get_gpu_info()

        is_06b = "0.6b" in target_model.lower() or "0.6B" in target_model
        # 0.6B fits easily in 4 GB VRAM; 1.7B needs ~3.5 GB
        min_vram = 1500 if is_06b else 2500

        resolved_device = device
        if device == "auto":
            resolved_device = "cuda" if gpu_info.get("available") and gpu_info.get("vram_free_mb", 0) >= min_vram else "cpu"

        torch_dtype = torch.float16 if resolved_device == "cuda" else torch.float32
        selected_precision = "float16" if resolved_device == "cuda" else "float32"
        device_str = "cuda:0" if resolved_device == "cuda" else "cpu"

        logger.info(
            "Loading Qwen3-ASR '%s' on %s (%s)...",
            target_model,
            resolved_device,
            selected_precision,
        )

        try:
            from qwen_asr import Qwen3ASRModel
            self._model = Qwen3ASRModel.from_pretrained(
                target_model,
                dtype=torch_dtype,
                device_map=device_str,
            )
            self._model_id = target_model
            self._device = resolved_device
            self._precision = selected_precision
            logger.info("Qwen3-ASR loaded successfully on %s", resolved_device)
        except Exception as exc:
            err_msg = str(exc).lower()
            if resolved_device == "cuda" and ("out of memory" in err_msg or "cuda" in err_msg):
                logger.warning("CUDA OOM loading %s on GPU. Falling back to CPU...", target_model)
                self.unload()
                from qwen_asr import Qwen3ASRModel
                self._model = Qwen3ASRModel.from_pretrained(
                    target_model,
                    dtype=torch.float32,
                    device_map="cpu",
                )
                self._model_id = target_model
                self._device = "cpu"
                self._precision = "float32"
                logger.info("Successfully recovered Qwen3-ASR on CPU")
            else:
                self.unload()
                raise

    def transcribe(
        self,
        audio_path: Path,
        language: str | None = None,
        context_prompt: str | None = None,
    ) -> list[TranscriptionSegment]:
        if not self.is_loaded or self._model is None:
            raise RuntimeError("Qwen3-ASR model is not loaded. Call load() first.")

        lang = "Arabic" if language in ["ar", "arabic", None] else "English"
        try:
            result = self._model.transcribe(audio=str(audio_path), language=lang)
            text = getattr(result[0], "text", str(result[0])).strip() if isinstance(result, list) and result else getattr(result, "text", str(result)).strip()
            return [TranscriptionSegment(text=text, language=language or "ar")]
        except Exception as exc:
            logger.error("Error during Qwen3-ASR transcription: %s", exc)
            raise

    def unload(self) -> None:
        if self._model is not None:
            del self._model
            self._model = None
            self._model_id = None
            gc.collect()
            try:
                import torch
                if torch.cuda.is_available():
                    torch.cuda.empty_cache()
            except ImportError:
                pass
            logger.info("Qwen3-ASR model unloaded")

    @property
    def is_loaded(self) -> bool:
        return self._model is not None

    def get_device_info(self) -> dict[str, Any]:
        return {
            "device": self._device,
            "precision": self._precision,
            "is_loaded": self.is_loaded,
        }

    def get_model_info(self) -> dict[str, Any]:
        return {
            "engine": "qwen3-asr",
            "model_id": self._model_id,
            "is_loaded": self.is_loaded,
        }

    def supports_timestamps(self) -> bool:
        return False
