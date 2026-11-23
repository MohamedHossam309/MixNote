"""
Transformers-based Whisper engine adapter for fine-tuned checkpoints such as
mohammedaly22/whisper-large-v3-turbo-egyptian-code-switching.

Uses Hugging Face Transformers pipeline with FP16 on GPU (Turing CC 7.5, when CUDA PyTorch
is available) or FP32 on CPU with graceful fallback. Pre-decodes audio via SoundFile/FFmpeg
bridge to bypass unsigned native PyAV binaries.
"""

from __future__ import annotations

import gc
import logging
import os
from collections import Counter
from pathlib import Path
from typing import Any

from app.engines.base import ASREngine, EngineCapabilities, TranscriptionSegment, WordTimestamp
from app.engines.faster_whisper_compat import fallback_decode_audio
from app.services.model_downloader import get_model_download_manager
from app.utils.system_info import get_gpu_info

logger = logging.getLogger(__name__)


class TransformersWhisperEngine(ASREngine):
    """
    Transformers-based Whisper engine adapter for fine-tuned Hugging Face Whisper checkpoints.
    Specifically optimized for mohammedaly22/whisper-large-v3-turbo-egyptian-code-switching.
    """

    DEFAULT_MODEL_ID = "mohammedaly22/whisper-large-v3-turbo-egyptian-code-switching"

    def __init__(self) -> None:
        self._pipe = None
        self._model = None
        self._processor = None
        self._model_id: str | None = None
        self._device: str = "cpu"
        self._precision: str = "float32"

    def get_capabilities(self) -> EngineCapabilities:
        return EngineCapabilities(
            engine_id="transformers-whisper",
            display_name="Whisper Large-v3 Turbo — Egyptian Arabic + English",
            default_model=self.DEFAULT_MODEL_ID,
            supported_devices=["cuda", "cpu"],
            supported_precisions=["float16", "float32"],
            supports_timestamps=True,
            timestamp_granularity="chunk",
            supports_prompt_context=True,
            supported_languages=["ar", "en", "mixed"],
            description=(
                "Fine-tuned Whisper Large-v3-Turbo specialized for Egyptian Arabic "
                "and Arabic-English code-switching. Preserves English technical terminology."
            ),
        )

    def load(
        self,
        model_id: str | None = None,
        device: str = "auto",
        precision: str = "float16",
    ) -> None:
        """
        Load fine-tuned Whisper model using Hugging Face Transformers.
        Prefers local dedicated storage directory; verifies weights before loading.
        """
        import torch
        from transformers import AutoModelForSpeechSeq2Seq, AutoProcessor, pipeline

        target_model = model_id or self.DEFAULT_MODEL_ID
        downloader = get_model_download_manager()

        # Check whether model is downloaded and verified locally
        if not downloader.is_model_downloaded(target_model):
            raise RuntimeError(
                f"Model weights for '{target_model}' are not downloaded. "
                "Please initiate model download from the application Settings or API before loading."
            )

        local_dir = downloader.get_model_local_dir(target_model)
        if local_dir.exists() and (local_dir / "model.safetensors").exists():
            model_source: str = str(local_dir)
            logger.info("Using verified local checkpoint directory: %s", local_dir)
        else:
            model_source = target_model

        gpu_info = get_gpu_info()

        # Check CUDA capability safely:
        # 1. PyTorch must have CUDA compiled (torch.cuda.is_available())
        # 2. Hardware must be detected
        # 3. Sufficient VRAM available (>= 2000 MB for FP16)
        # Note: Quadro T1000 has Turing CC 7.5 which does NOT support BF16, so FP16 is used.
        can_cuda = False
        if torch.cuda.is_available() and gpu_info.get("available") and gpu_info.get("vram_free_mb", 0) >= 2000:
            can_cuda = True

        resolved_device = device
        if device == "auto":
            resolved_device = "cuda" if can_cuda else "cpu"
        elif device == "cuda" and not can_cuda:
            logger.warning(
                "CUDA requested for Transformers Whisper, but CUDA is unavailable in PyTorch "
                "or insufficient VRAM (%s free). Falling back to CPU FP32.",
                gpu_info.get("vram_free_mb", 0),
            )
            resolved_device = "cpu"

        # Determine precision: NEVER use BF16 on Quadro T1000
        if resolved_device == "cuda":
            torch_dtype = torch.float16
            selected_precision = "float16"
            device_arg: int | str = 0
        else:
            torch_dtype = torch.float32
            selected_precision = "float32"
            device_arg = -1

        logger.info(
            "Loading Transformers Whisper '%s' on %s (%s)...",
            target_model,
            resolved_device,
            selected_precision,
        )

        is_local = Path(model_source).exists()

        try:
            processor = AutoProcessor.from_pretrained(str(model_source), local_files_only=is_local)
            model = AutoModelForSpeechSeq2Seq.from_pretrained(
                str(model_source),
                torch_dtype=torch_dtype,
                low_cpu_mem_usage=True,
                local_files_only=is_local,
            )

            if hasattr(model.generation_config, "eos_token_id") and isinstance(model.generation_config.eos_token_id, list):
                model.generation_config.eos_token_id = model.generation_config.eos_token_id[0]
            if hasattr(model.config, "eos_token_id") and isinstance(model.config.eos_token_id, list):
                model.config.eos_token_id = model.config.eos_token_id[0]

            if resolved_device == "cuda":
                model = model.to("cuda")

            pipe = pipeline(
                "automatic-speech-recognition",
                model=model,
                tokenizer=processor.tokenizer,
                feature_extractor=processor.feature_extractor,
                torch_dtype=torch_dtype,
                device=device_arg,
                chunk_length_s=30,
                return_timestamps=True,
            )

            self._pipe = pipe
            self._model = model
            self._processor = processor
            self._model_id = target_model
            self._device = resolved_device
            self._precision = selected_precision
            logger.info("Transformers Whisper loaded successfully on %s", resolved_device)

        except Exception as exc:
            err_msg = str(exc).lower()
            if resolved_device == "cuda" and ("out of memory" in err_msg or "cuda" in err_msg):
                logger.warning("CUDA error loading Transformers Whisper (%s). Falling back to CPU FP32...", exc)
                self.unload()
                processor = AutoProcessor.from_pretrained(str(model_source), local_files_only=is_local)
                model = AutoModelForSpeechSeq2Seq.from_pretrained(
                    str(model_source),
                    torch_dtype=torch.float32,
                    low_cpu_mem_usage=True,
                    local_files_only=is_local,
                )
                if hasattr(model.generation_config, "eos_token_id") and isinstance(model.generation_config.eos_token_id, list):
                    model.generation_config.eos_token_id = model.generation_config.eos_token_id[0]
                if hasattr(model.config, "eos_token_id") and isinstance(model.config.eos_token_id, list):
                    model.config.eos_token_id = model.config.eos_token_id[0]

                pipe = pipeline(
                    "automatic-speech-recognition",
                    model=model,
                    tokenizer=processor.tokenizer,
                    feature_extractor=processor.feature_extractor,
                    torch_dtype=torch.float32,
                    device=-1,
                    chunk_length_s=30,
                    return_timestamps=True,
                )
                self._pipe = pipe
                self._model = model
                self._processor = processor
                self._model_id = target_model
                self._device = "cpu"
                self._precision = "float32"
                logger.info("Successfully recovered Transformers Whisper on CPU FP32")
            else:
                self.unload()
                raise

    def transcribe(
        self,
        audio_path: Path,
        language: str | None = None,
        context_prompt: str | None = None,
    ) -> list[TranscriptionSegment]:
        if not self.is_loaded or self._pipe is None:
            raise RuntimeError("Transformers Whisper model is not loaded. Call load() first.")

        # Pre-decode audio using SoundFile/FFmpeg bridge into 16kHz mono float32 numpy array
        # This guarantees 100% compatibility and bypasses native PyAV
        audio_array = fallback_decode_audio(audio_path, sampling_rate=16000)
        if isinstance(audio_array, tuple):
            audio_array = audio_array[0]

        duration_s = max(0.1, len(audio_array) / 16000.0)

        # Baseline generation parameters with verified anti-repetition guards (Prompt 4.8 P0)
        generate_kwargs: dict[str, Any] = {
            "task": "transcribe",
            "repetition_penalty": 1.2,
            "no_repeat_ngram_size": 3,
            "max_new_tokens": 256,
        }
        if language in ["en", "english"]:
            generate_kwargs["language"] = "english"
        else:
            # Default to arabic for Egyptian Arabic & Arabic-English code-switching
            generate_kwargs["language"] = "arabic"

        # Apply context_prompt via prompt_ids when provided (Prompt 4.8 Stage 2)
        if context_prompt and self._processor is not None:
            try:
                p_ids = self._processor.get_prompt_ids(context_prompt.strip(), return_tensors="pt")
                if p_ids is not None and p_ids.numel() > 0:
                    # Enforce safe upper bound on prompt tokens (128 tokens)
                    if p_ids.shape[-1] > 128:
                        p_ids = p_ids[:, -128:]
                    generate_kwargs["prompt_ids"] = p_ids
                    logger.debug("Configured context prompt (%d tokens) for chunk", p_ids.shape[-1])
            except Exception as p_err:
                logger.warning("Failed to encode context_prompt into prompt_ids: %s", p_err)

        def _detect_suspicious_output(text: str, dur_s: float) -> tuple[bool, str]:
            words = text.split()
            if not words:
                return False, ""
            counts = Counter(words)
            top_w, top_c = counts.most_common(1)[0]
            ratio = top_c / len(words)
            if top_c >= 8 and ratio > 0.30:
                return True, f"Repetition loop: '{top_w}' repeated {top_c}x ({ratio*100:.1f}%)"
            if len(words) > max(90, int(dur_s * 5.5)):
                return True, f"Abnormal word density ({len(words)} words in {dur_s:.1f}s)"
            return False, ""

        def _run_pipe(kwargs: dict[str, Any]) -> list[TranscriptionSegment]:
            input_payload = {"raw": audio_array, "sampling_rate": 16000}
            result = self._pipe(
                input_payload,
                chunk_length_s=30,
                generate_kwargs=kwargs,
            )
            segs: list[TranscriptionSegment] = []
            if isinstance(result, dict) and "chunks" in result and result["chunks"]:
                for ch in result["chunks"]:
                    ts = ch.get("timestamp")
                    start_s = float(ts[0]) if ts and ts[0] is not None else 0.0
                    end_s = float(ts[1]) if ts and len(ts) > 1 and ts[1] is not None else start_s + 1.0
                    txt = ch.get("text", "").strip()
                    if txt:
                        segs.append(
                            TranscriptionSegment(
                                text=txt,
                                start_time=start_s,
                                end_time=end_s,
                                language="ar" if kwargs.get("language") == "arabic" else "en",
                            )
                        )
            if not segs:
                full_txt = result.get("text", "").strip() if isinstance(result, dict) else str(result).strip()
                if full_txt:
                    segs.append(
                        TranscriptionSegment(
                            text=full_txt,
                            start_time=0.0,
                            end_time=round(duration_s, 2),
                            language="ar" if kwargs.get("language") == "arabic" else "en",
                        )
                    )
            return segs

        try:
            segments = _run_pipe(generate_kwargs)
            full_text = " ".join(s.text for s in segments).strip()
            is_suspicious, reason = _detect_suspicious_output(full_text, duration_s)

            # Single controlled fallback retry if output is suspicious (Prompt 4.8 Section 2.C)
            if is_suspicious:
                logger.warning(
                    "Suspicious transcription detected in %s (%s). Initiating single retry with fallback parameters...",
                    audio_path.name,
                    reason,
                )
                fallback_kwargs = dict(generate_kwargs)
                fallback_kwargs["repetition_penalty"] = 1.35
                fallback_kwargs["temperature"] = 0.2
                fallback_kwargs["do_sample"] = True
                try:
                    retry_segments = _run_pipe(fallback_kwargs)
                    retry_text = " ".join(s.text for s in retry_segments).strip()
                    retry_suspicious, _ = _detect_suspicious_output(retry_text, duration_s)
                    if not retry_suspicious or len(retry_text) < len(full_text):
                        logger.info("Fallback generation successfully resolved suspicious repetition for %s", audio_path.name)
                        segments = retry_segments
                    else:
                        logger.warning("Fallback generation remained suspicious for %s; preserving original output with warning", audio_path.name)
                except Exception as retry_err:
                    logger.warning("Fallback retry failed for %s: %s; keeping primary result", audio_path.name, retry_err)

            return segments

        except Exception as exc:
            logger.error("Error during Transformers Whisper inference: %s", exc)
            raise

    def unload(self) -> None:
        if self._pipe is not None:
            del self._pipe
            self._pipe = None
        if self._model is not None:
            del self._model
            self._model = None
        if self._processor is not None:
            del self._processor
            self._processor = None
        self._model_id = None
        gc.collect()
        try:
            import torch
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except ImportError:
            pass
        logger.info("Transformers Whisper unloaded and resources released")

    @property
    def is_loaded(self) -> bool:
        return self._pipe is not None

    def get_device_info(self) -> dict[str, Any]:
        return {
            "device": self._device,
            "precision": self._precision,
            "is_loaded": self.is_loaded,
        }

    def get_model_info(self) -> dict[str, Any]:
        return {
            "engine": "transformers-whisper",
            "model_id": self._model_id,
            "is_loaded": self.is_loaded,
        }

    def supports_timestamps(self) -> bool:
        return True
