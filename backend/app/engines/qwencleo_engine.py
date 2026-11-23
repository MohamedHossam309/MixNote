"""
QwenCleo-ASR engine adapter for Egyptian Arabic and Arabic-English code-switching.

Official Model: mohammedaly22/QwenCleo-ASR
Official Repo: https://github.com/MohammedAly22/qwencleo-asr

Hardware notes:
- Target GPU: NVIDIA Quadro T1000 (Turing CC 7.5, 4 GB VRAM)
- Turing does NOT support native BF16 operations. Uses torch.float16 on GPU,
  or torch.float32 on CPU.
- If GPU VRAM is insufficient (1.7B weights + cache > available VRAM),
  the engine catches CUDA OutOfMemoryError and falls back to CPU.
"""

from __future__ import annotations

import gc
import logging
from pathlib import Path
from typing import Any

from app.engines.base import ASREngine, EngineCapabilities, TranscriptionSegment
from app.utils.system_info import get_gpu_info

logger = logging.getLogger(__name__)


class QwenCleoEngine(ASREngine):
    """
    Adapter for QwenCleo-ASR fine-tuned for Egyptian Arabic and code-switching.
    """

    DEFAULT_MODEL_ID = "mohammedaly22/QwenCleo-ASR"

    def __init__(self) -> None:
        self._model = None
        self._model_id: str | None = None
        self._device: str = "cpu"
        self._precision: str = "float32"

    def get_capabilities(self) -> EngineCapabilities:
        return EngineCapabilities(
            engine_id="qwen-cleo",
            display_name="QwenCleo-ASR (Egyptian Arabic & Code-Switching)",
            default_model=self.DEFAULT_MODEL_ID,
            supported_devices=["cuda", "cpu"],
            supported_precisions=["float16", "float32"],
            supports_timestamps=True,
            timestamp_granularity="chunk",
            supports_prompt_context=False,
            supported_languages=["ar", "en", "mixed"],
            description=(
                "Primary quality engine fine-tuned for Egyptian Arabic and Arabic-English "
                "code-switching. Preserves English technical terminology naturally."
            ),
        )

    def load(
        self,
        model_id: str | None = None,
        device: str = "auto",
        precision: str = "float16",
    ) -> None:
        """
        Load QwenCleo model weights.
        
        Args:
            model_id: Hugging Face model ID or path.
            device: 'cuda', 'cpu', or 'auto'.
            precision: 'float16' or 'float32' (Turing does NOT support bf16!).
        """
        import torch

        target_model = model_id or self.DEFAULT_MODEL_ID
        gpu_info = get_gpu_info()

        # Resolve device
        resolved_device = device
        if device == "auto":
            # 1.7B model in FP16 requires ~3.5 GB VRAM. Quadro T1000 has 4 GB total,
            # with ~2.9 GB free. GPU may OOM, so we attempt GPU if >= 2.8 GB free,
            # and fall back to CPU if OOM occurs.
            resolved_device = "cuda" if gpu_info.get("available") and gpu_info.get("vram_free_mb", 0) >= 2500 else "cpu"

        # Explicit hardware check: never use bfloat16 on Turing CC 7.5
        if resolved_device == "cuda":
            torch_dtype = torch.float16
            selected_precision = "float16"
            device_str = "cuda:0"
        else:
            torch_dtype = torch.float32
            selected_precision = "float32"
            device_str = "cpu"

        logger.info(
            "Loading QwenCleo model '%s' on %s (%s)...",
            target_model,
            resolved_device,
            selected_precision,
        )

        try:
            self._load_internal(target_model, device_str, torch_dtype)
            self._model_id = target_model
            self._device = resolved_device
            self._precision = selected_precision
            logger.info("QwenCleo loaded successfully on %s", resolved_device)
        except (torch.cuda.OutOfMemoryError, RuntimeError) as exc:
            err_msg = str(exc).lower()
            if resolved_device == "cuda" and ("out of memory" in err_msg or "cuda" in err_msg):
                logger.warning(
                    "CUDA out of memory while loading %s on GPU (4 GB VRAM limit). "
                    "Cleaning GPU memory and falling back to CPU: %s",
                    target_model,
                    exc,
                )
                self.unload()
                logger.info("Loading QwenCleo on CPU (float32 fallback)...")
                self._load_internal(target_model, "cpu", torch.float32)
                self._model_id = target_model
                self._device = "cpu"
                self._precision = "float32"
                logger.info("Successfully recovered QwenCleo on CPU")
            else:
                self.unload()
                raise

    def _load_internal(self, model_id: str, device_str: str, torch_dtype: Any) -> None:
        """Internal loader attempting qwencleo_asr or upstream qwen_asr."""
        try:
            # 1. Try high-level qwencleo_asr package if available
            from qwencleo_asr import QwenCleoASR
            self._model = QwenCleoASR(model_name=model_id, device=device_str, dtype=torch_dtype)
            return
        except (ImportError, TypeError):
            pass

        try:
            # 2. Try upstream qwen_asr Qwen3ASRModel
            from qwen_asr import Qwen3ASRModel
            self._model = Qwen3ASRModel.from_pretrained(
                model_id,
                dtype=torch_dtype,
                device_map=device_str,
            )
            return
        except ImportError:
            pass

        # 3. Try standard transformers AutoModelForSpeechSeq2Seq / pipeline
        from transformers import AutoModelForSpeechSeq2Seq, AutoProcessor, pipeline
        processor = AutoProcessor.from_pretrained(model_id)
        model = AutoModelForSpeechSeq2Seq.from_pretrained(
            model_id,
            torch_dtype=torch_dtype,
            low_cpu_mem_usage=True,
        )
        if device_str != "cpu":
            model = model.to(device_str)

        self._model = pipeline(
            "automatic-speech-recognition",
            model=model,
            tokenizer=processor.tokenizer,
            feature_extractor=processor.feature_extractor,
            torch_dtype=torch_dtype,
            device=device_str if device_str != "cpu" else -1,
        )

    def transcribe(
        self,
        audio_path: Path,
        language: str | None = None,
        context_prompt: str | None = None,
    ) -> list[TranscriptionSegment]:
        if not self.is_loaded or self._model is None:
            raise RuntimeError("QwenCleo model is not loaded. Call load() first.")

        # Default language for Egyptian Arabic & mixed code-switching
        lang = "Arabic" if language in ["ar", "arabic", None] else "English"

        try:
            # Check which API wrapper is loaded
            if hasattr(self._model, "transcribe"):
                # qwencleo_asr or qwen_asr API
                try:
                    result = self._model.transcribe(audio=str(audio_path), language=lang)
                except TypeError:
                    result = self._model.transcribe(str(audio_path))

                if isinstance(result, list) and len(result) > 0:
                    text = getattr(result[0], "text", str(result[0])).strip()
                elif hasattr(result, "text"):
                    text = result.text.strip()
                else:
                    text = str(result).strip()
            else:
                # Hugging Face pipeline
                out = self._model(str(audio_path))
                text = out.get("text", "").strip() if isinstance(out, dict) else str(out).strip()

            return [
                TranscriptionSegment(
                    text=text,
                    language=language or "ar",
                )
            ]
        except Exception as exc:
            logger.error("Error during QwenCleo transcription of %s: %s", audio_path.name, exc)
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
            logger.info("QwenCleo model unloaded and GPU cache cleared")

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
            "engine": "qwen-cleo",
            "model_id": self._model_id,
            "is_loaded": self.is_loaded,
        }

    def supports_timestamps(self) -> bool:
        return False  # Chunk-level timestamps handled by segmenter
