"""
Faster-Whisper ASR engine adapter using CTranslate2.

Provides fast, memory-efficient speech recognition on GPU (FP16 / INT8_FLOAT16)
or CPU (INT8 / FP32) with automatic CUDA out-of-memory fallback.
"""

from __future__ import annotations

import gc
import logging
from pathlib import Path
from typing import Any

from app.engines.base import ASREngine, EngineCapabilities, TranscriptionSegment, WordTimestamp
from app.engines.faster_whisper_compat import ensure_faster_whisper_compat, fallback_decode_audio
from app.utils.system_info import get_gpu_info

logger = logging.getLogger(__name__)


class FasterWhisperEngine(ASREngine):
    """
    ASR engine using faster-whisper (CTranslate2).
    """

    def __init__(self) -> None:
        self._model = None
        self._model_id: str | None = None
        self._device: str = "cpu"
        self._compute_type: str = "float32"

    def get_capabilities(self) -> EngineCapabilities:
        return EngineCapabilities(
            engine_id="faster-whisper",
            display_name="Faster-Whisper (CTranslate2)",
            default_model="base",
            supported_devices=["cuda", "cpu"],
            supported_precisions=["float16", "int8", "float32"],
            supports_timestamps=True,
            timestamp_granularity="word",
            supports_prompt_context=True,
            supported_languages=["ar", "en", "mixed"],
            description="High-speed local Whisper engine with low memory footprint and word timestamps.",
        )

    def load(
        self,
        model_id: str | None = None,
        device: str = "auto",
        precision: str = "float16",
    ) -> None:
        """
        Load a Whisper model using faster-whisper.
        Automatically handles CUDA OOM and falls back to CPU.
        """
        # Activate Windows Security compatibility bridge if needed
        ensure_faster_whisper_compat()

        try:
            from faster_whisper import WhisperModel
        except ModuleNotFoundError as exc:
            missing_mod = getattr(exc, "name", "") or str(exc)
            if missing_mod == "faster_whisper" or "faster_whisper" in str(exc):
                raise RuntimeError(
                    "faster-whisper is not installed. Install via: pip install faster-whisper"
                ) from exc
            raise RuntimeError(
                f"faster-whisper dependency missing ({missing_mod}). Install required packages."
            ) from exc
        except (ImportError, OSError) as exc:
            err_lower = str(exc).lower()
            if "application control" in err_lower or "blocked" in err_lower or "integrity" in err_lower:
                raise RuntimeError(
                    f"Windows Security policy or Smart App Control blocked a faster-whisper component: {exc}. "
                    "Review docs/RUNTIME_FAILURE_REPORT.md for details."
                ) from exc
            if "dll load failed" in err_lower:
                raise RuntimeError(
                    f"Native DLL loading failed for faster-whisper: {exc}. Ensure required C++ runtimes are installed."
                ) from exc
            raise RuntimeError(f"Failed to initialize faster-whisper: {exc}") from exc

        target_model = model_id or "base"
        gpu_info = get_gpu_info()

        # Resolve device
        resolved_device = device
        if device == "auto":
            can_cuda = False
            if gpu_info.get("available") and gpu_info.get("vram_free_mb", 0) > 1000:
                import ctypes
                try:
                    ctypes.CDLL("cublas64_12.dll")
                    can_cuda = True
                except (OSError, Exception):
                    can_cuda = False
            resolved_device = "cuda" if can_cuda else "cpu"

        # Resolve compute type (precision)
        if resolved_device == "cuda":
            # Turing CC 7.5 does not support bf16. Use float16 or int8_float16
            compute_type = "float16" if precision in ["float16", "auto"] else "int8_float16"
        else:
            compute_type = "int8" if precision in ["int8", "auto"] else "float32"

        logger.info(
            "Loading FasterWhisper model '%s' on %s (%s)...",
            target_model,
            resolved_device,
            compute_type,
        )

        try:
            self._model = WhisperModel(
                target_model,
                device=resolved_device,
                compute_type=compute_type,
            )
            self._model_id = target_model
            self._device = resolved_device
            self._compute_type = compute_type

            if resolved_device == "cuda":
                # Warm-up / probe to verify CTranslate2 CUDA runtime (cublas) is functional
                try:
                    import numpy as np
                    probe_segs, _ = self._model.transcribe(np.zeros(1600, dtype=np.float32), beam_size=1)
                    list(probe_segs)
                except Exception as cuda_probe_exc:
                    logger.warning(
                        "CUDA runtime probe failed (%s). Falling back to CPU...", cuda_probe_exc
                    )
                    self.unload()
                    self._model = WhisperModel(
                        target_model,
                        device="cpu",
                        compute_type="int8",
                    )
                    self._model_id = target_model
                    self._device = "cpu"
                    self._compute_type = "int8"
                    logger.info("Successfully recovered FasterWhisper on CPU after CUDA probe failure")

            logger.info("FasterWhisper model loaded successfully on %s", self._device)
        except Exception as exc:
            err_str = str(exc).lower()
            if resolved_device == "cuda" and ("out of memory" in err_str or "cuda" in err_str or "cublas" in err_str):
                logger.warning(
                    "CUDA load failed (%s). Falling back to CPU...", exc
                )
                self.unload()
                self._model = WhisperModel(
                    target_model,
                    device="cpu",
                    compute_type="int8",
                )
                self._model_id = target_model
                self._device = "cpu"
                self._compute_type = "int8"
                logger.info("Successfully recovered FasterWhisper on CPU")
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
            raise RuntimeError("FasterWhisper model is not loaded. Call load() first.")

        # Whisper language code
        lang = "ar" if language in ["ar", "arabic"] else ("en" if language in ["en", "english"] else None)

        try:
            # Pre-decode audio using SoundFile/FFmpeg bridge to ensure compatibility
            # and bypass any PyAV native dependency restrictions.
            try:
                audio_input: Any = fallback_decode_audio(audio_path, sampling_rate=16000)
                if isinstance(audio_input, tuple):
                    audio_input = audio_input[0]
            except Exception as decode_exc:
                logger.warning(
                    "fallback_decode_audio encountered error (%s); falling back to raw path",
                    decode_exc,
                )
                audio_input = str(audio_path)

            segments, info = self._model.transcribe(
                audio_input,
                language=lang,
                initial_prompt=context_prompt,
                word_timestamps=True,
                beam_size=5,
            )

            results: list[TranscriptionSegment] = []
            for s in segments:
                words = []
                if hasattr(s, "words") and s.words:
                    for w in s.words:
                        prob = getattr(w, "probability", None)
                        words.append(
                            WordTimestamp(
                                word=w.word,
                                start=float(w.start) if w.start is not None else 0.0,
                                end=float(w.end) if w.end is not None else 0.0,
                                confidence=float(prob) if prob is not None else None,
                            )
                        )

                avg_logprob = getattr(s, "avg_logprob", None)
                results.append(
                    TranscriptionSegment(
                        text=s.text.strip(),
                        start_time=float(s.start) if s.start is not None else None,
                        end_time=float(s.end) if s.end is not None else None,
                        language=getattr(info, "language", language),
                        confidence=float(avg_logprob) if avg_logprob is not None else None,
                        words=words if words else None,
                    )
                )

            return results
        except Exception as exc:
            err_str = str(exc).lower()
            if self._device == "cuda" and ("cublas" in err_str or "cuda" in err_str or "out of memory" in err_str):
                logger.warning("CUDA execution failed during transcribe (%s). Recovering on CPU...", exc)
                try:
                    from faster_whisper import WhisperModel
                    self.unload()
                    self._model = WhisperModel(
                        self._model_id or "base",
                        device="cpu",
                        compute_type="int8",
                    )
                    self._device = "cpu"
                    self._compute_type = "int8"
                    # Retry on CPU
                    segments, info = self._model.transcribe(
                        audio_input,
                        language=lang,
                        initial_prompt=context_prompt,
                        word_timestamps=True,
                        beam_size=5,
                    )
                    results = []
                    for s in segments:
                        words = []
                        if hasattr(s, "words") and s.words:
                            for w in s.words:
                                prob = getattr(w, "probability", None)
                                words.append(
                                    WordTimestamp(
                                        word=w.word,
                                        start=float(w.start) if w.start is not None else 0.0,
                                        end=float(w.end) if w.end is not None else 0.0,
                                        confidence=float(prob) if prob is not None else None,
                                    )
                                )
                        avg_logprob = getattr(s, "avg_logprob", None)
                        results.append(
                            TranscriptionSegment(
                                text=s.text.strip(),
                                start_time=float(s.start) if s.start is not None else None,
                                end_time=float(s.end) if s.end is not None else None,
                                language=getattr(info, "language", language),
                                confidence=float(avg_logprob) if avg_logprob is not None else None,
                                words=words if words else None,
                            )
                        )
                    return results
                except Exception as cpu_retry_exc:
                    logger.error("Failed to recover on CPU: %s", cpu_retry_exc)
                    raise
            logger.error("Error during FasterWhisper inference: %s", exc)
            raise

    def unload(self) -> None:
        """Release CTranslate2 model and free memory."""
        if self._model is not None:
            del self._model
            self._model = None
            self._model_id = None
            gc.collect()
            try:
                import torch
                if torch.cuda.is_available():
                    torch.cuda.empty_cache()
            except (ImportError, OSError, Exception):
                pass
            logger.info("FasterWhisper model unloaded")

    @property
    def is_loaded(self) -> bool:
        return self._model is not None

    def get_device_info(self) -> dict[str, Any]:
        return {
            "device": self._device,
            "compute_type": self._compute_type,
            "is_loaded": self.is_loaded,
        }

    def get_model_info(self) -> dict[str, Any]:
        return {
            "engine": "faster-whisper",
            "model_id": self._model_id,
            "is_loaded": self.is_loaded,
        }

    def supports_timestamps(self) -> bool:
        return True
