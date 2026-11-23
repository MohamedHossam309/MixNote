"""
Engine registry for MixNote ASR engines.

Manages registration, capability inspection, lazy loading, active model caching,
and graceful model unloading.
"""

from __future__ import annotations

import logging
from typing import Type

from app.engines.base import ASREngine, EngineCapabilities
from app.engines.faster_whisper_engine import FasterWhisperEngine
from app.engines.mock_engine import MockASREngine
from app.engines.qwen_asr_engine import Qwen3ASREngine
from app.engines.qwencleo_engine import QwenCleoEngine
from app.engines.transformers_whisper_engine import TransformersWhisperEngine

logger = logging.getLogger(__name__)


SUPPORTED_MODELS_BY_ENGINE: dict[str, list[str]] = {
    "qwen-cleo": [
        "mohammedaly22/QwenCleo-ASR",
    ],
    "qwen3-asr": [
        "Qwen/Qwen3-ASR-0.6B",
        "Qwen/Qwen3-ASR-1.7B",
    ],
    "faster-whisper": [
        "tiny", "tiny.en", "base", "base.en", "small", "small.en",
        "medium", "medium.en", "large-v1", "large-v2", "large-v3", "large-v3-turbo",
    ],
    "transformers-whisper": [
        "mohammedaly22/whisper-large-v3-turbo-egyptian-code-switching",
        "openai/whisper-tiny",
        "openai/whisper-base",
        "openai/whisper-small",
        "openai/whisper-medium",
        "openai/whisper-large-v3",
        "openai/whisper-large-v3-turbo",
    ],
    "mock-asr": [
        "mock-v1",
        "mock-default",
    ],
}


class EngineRegistry:
    """Registry managing available ASR engines and active loaded instances."""

    def __init__(self) -> None:
        self._engine_classes: dict[str, Type[ASREngine]] = {}
        self._active_engine: ASREngine | None = None
        self._active_engine_id: str | None = None
        self._active_model_id: str | None = None
        self._lifecycle_state: str = "not_loaded"
        self._last_used_timestamp: float = 0.0
        self._active_inference_count: int = 0
        self._torch_installed: bool | None = None  # Cached check result

        # Register standard built-in engines
        self.register_engine("qwen-cleo", QwenCleoEngine)
        self.register_engine("qwen3-asr", Qwen3ASREngine)
        self.register_engine("faster-whisper", FasterWhisperEngine)
        self.register_engine("transformers-whisper", TransformersWhisperEngine)
        self.register_engine("mock-asr", MockASREngine)

    def register_engine(self, engine_id: str, engine_cls: Type[ASREngine]) -> None:
        """Register a new ASR engine implementation."""
        self._engine_classes[engine_id] = engine_cls
        logger.debug("Registered ASR engine: %s", engine_id)

    def list_engine_ids(self) -> list[str]:
        """Return list of all registered ASR engine identifiers."""
        return list(self._engine_classes.keys())

    def is_valid_engine(self, engine_id: str) -> bool:
        """Check whether an engine ID is registered in the system."""
        return engine_id in self._engine_classes

    def get_default_model_for_engine(self, engine_id: str) -> str:
        """Return the default model identifier for a given engine."""
        caps = self.get_engine_capabilities(engine_id)
        return caps.default_model

    def is_valid_model_for_engine(self, engine_id: str, model_id: str) -> bool:
        """Check whether a model identifier is compatible with a given engine."""
        if not model_id or model_id == "string":
            return False
        if not self.is_valid_engine(engine_id):
            return False

        known_models = SUPPORTED_MODELS_BY_ENGINE.get(engine_id, [])
        if model_id in known_models:
            return True

        # Engine-specific heuristic matching for custom paths/checkpoints
        model_lower = model_id.lower()
        if engine_id == "faster-whisper":
            return any(k in model_lower for k in ["whisper", "base", "small", "medium", "large", "tiny"])
        if engine_id == "transformers-whisper":
            return "whisper" in model_lower
        if engine_id == "qwen-cleo":
            return "qwencleo" in model_lower or "cleo" in model_lower
        if engine_id == "qwen3-asr":
            return "qwen" in model_lower
        if engine_id == "mock-asr":
            return model_lower.startswith("mock")

        return False

    def _check_torch_installed(self) -> bool:
        """Check if torch is importable, with caching to avoid repeated slow DLL probes on Windows."""
        if self._torch_installed is not None:
            return self._torch_installed
        try:
            import importlib
            importlib.import_module("torch")
            self._torch_installed = True
        except (ImportError, OSError):
            self._torch_installed = False
        return self._torch_installed

    def list_engines(self) -> list[dict]:
        """List all registered engines and their capabilities."""
        results = []
        for engine_id, cls in self._engine_classes.items():
            # Instantiate temporarily to read static capabilities
            instance = cls()
            caps = instance.get_capabilities()
            is_active = (self._active_engine_id == engine_id) and (
                self._active_engine is not None and self._active_engine.is_loaded
            )

            # Check installation and model readiness
            is_installed = True
            weights_available = False
            status_message = "Engine ready"

            if engine_id in ["qwen-cleo", "qwen3-asr", "transformers-whisper"]:
                is_installed = self._check_torch_installed()
                if is_installed:
                    if engine_id == "transformers-whisper":
                        from app.services.model_downloader import get_model_download_manager
                        downloader = get_model_download_manager()
                        weights_available = downloader.is_model_downloaded(caps.default_model)
                    else:
                        try:
                            from huggingface_hub import try_to_load_from_cache
                            cached = try_to_load_from_cache(caps.default_model, "config.json")
                            weights_available = cached is not None
                        except Exception:
                            weights_available = False

            if engine_id == "mock-asr":
                weights_available = True
            elif engine_id == "faster-whisper":
                import importlib.util
                fw_found = importlib.util.find_spec("faster_whisper") is not None
                ct2_found = importlib.util.find_spec("ctranslate2") is not None
                is_installed = fw_found and ct2_found
                if is_installed:
                    try:
                        from huggingface_hub import try_to_load_from_cache
                        cached = try_to_load_from_cache("Systran/faster-whisper-base", "model.bin")
                        weights_available = cached is not None
                    except Exception:
                        weights_available = False

            if is_active:
                readiness_status = "loaded"
                status_message = "Model loaded and active in memory"
            elif not is_installed:
                readiness_status = "dependencies_missing"
                status_message = (
                    "Missing dependencies (faster-whisper/ctranslate2)"
                    if engine_id == "faster-whisper"
                    else "Missing dependencies (torch/transformers)"
                )
            elif not weights_available:
                if engine_id == "transformers-whisper":
                    from app.services.model_downloader import get_model_download_manager
                    m_status = get_model_download_manager().get_model_status(caps.default_model)
                    if m_status.get("readiness_status") == "downloading":
                        readiness_status = "downloading"
                        status_message = m_status.get("status_message", "Downloading...")
                    else:
                        readiness_status = "weights_missing"
                        status_message = f"Weights not downloaded ({caps.default_model})"
                else:
                    readiness_status = "weights_missing"
                    status_message = f"Weights not downloaded ({caps.default_model})"
            else:
                readiness_status = "ready"
                status_message = "Engine ready"

            results.append({
                "engine_id": caps.engine_id,
                "display_name": caps.display_name,
                "default_model": caps.default_model,
                "model_id": caps.default_model,  # Alias for EngineCapabilitySchema contract compatibility
                "supported_devices": caps.supported_devices,
                "supported_precisions": caps.supported_precisions,
                "supports_timestamps": caps.supports_timestamps,
                "timestamp_granularity": caps.timestamp_granularity,
                "supported_languages": caps.supported_languages,
                "description": caps.description,
                "is_installed": is_installed,
                "weights_available": weights_available,
                "is_downloaded": weights_available,
                "readiness_status": readiness_status,
                "status_message": status_message,
                "is_active": is_active,
                "is_loaded": is_active,
            })
        return results

    def get_engine_capabilities(self, engine_id: str) -> EngineCapabilities:
        if engine_id not in self._engine_classes:
            raise KeyError(f"Engine '{engine_id}' not found in registry")
        cls = self._engine_classes[engine_id]
        return cls().get_capabilities()

    def get_lifecycle_status(self) -> dict:
        """Return the current model lifecycle state and memory residency."""
        return {
            "state": self._lifecycle_state,
            "engine": self._active_engine_id,
            "model_id": self._active_model_id,
            "is_loaded": self._active_engine is not None and self._active_engine.is_loaded,
            "active_inferences": self._active_inference_count,
            "last_used_timestamp": self._last_used_timestamp,
        }

    def begin_inference(self) -> None:
        """Mark an inference operation as actively executing on the model."""
        self._active_inference_count += 1
        self._lifecycle_state = "inference_active"

    def finish_inference(self) -> None:
        """Mark an inference operation as concluded."""
        import time
        self._active_inference_count = max(0, self._active_inference_count - 1)
        if self._active_inference_count == 0:
            if self._active_engine is not None and self._active_engine.is_loaded:
                self._lifecycle_state = "idle"
            else:
                self._lifecycle_state = "not_loaded"
            self._last_used_timestamp = time.time()

    def get_or_load_engine(
        self,
        engine_id: str,
        model_id: str | None = None,
        device: str = "auto",
        precision: str = "float16",
        resource_profile: str = "balanced",
    ) -> ASREngine:
        """
        Get or load an ASR engine instance.
        Only keeps ONE active model in memory at a time to prevent VRAM exhaustion.
        Applies conservative CPU thread allocation for low resource profiles.
        """
        import gc
        import os
        import time

        if engine_id not in self._engine_classes:
            raise KeyError(
                f"Unknown ASR engine '{engine_id}'. "
                f"Available engines: {list(self._engine_classes.keys())}"
            )

        # Apply conservative CPU threading based on selected resource profile
        # Only adjust global PyTorch thread count when no inference is actively executing
        if self._active_inference_count == 0:
            if resource_profile == "low":
                try:
                    import torch
                    torch.set_num_threads(max(1, min(2, (os.cpu_count() or 2) // 2)))
                except Exception:
                    pass
            elif resource_profile == "balanced":
                try:
                    import torch
                    torch.set_num_threads(max(1, min(4, os.cpu_count() or 4)))
                except Exception:
                    pass

        # If an engine is already loaded with the same id and model, reuse it
        if (
            self._active_engine is not None
            and self._active_engine_id == engine_id
            and self._active_engine.is_loaded
        ):
            model_info = self._active_engine.get_model_info()
            if model_id is None or model_info.get("model_id") == model_id:
                logger.debug("Reusing already loaded engine: %s (%s)", engine_id, model_id)
                self._lifecycle_state = "idle"
                self._last_used_timestamp = time.time()
                return self._active_engine

        # Otherwise unload the current active engine first to free VRAM/RAM
        if self._active_engine is not None:
            logger.info("Unloading previous engine '%s' before loading '%s'", self._active_engine_id, engine_id)
            self.unload_active_engine(force=True)

        self._lifecycle_state = "loading"
        try:
            engine_cls = self._engine_classes[engine_id]
            engine = engine_cls()
            engine.load(model_id=model_id, device=device, precision=precision)

            self._active_engine = engine
            self._active_engine_id = engine_id
            self._active_model_id = model_id or self.get_default_model_for_engine(engine_id)
            self._lifecycle_state = "idle"
            self._last_used_timestamp = time.time()
            return engine
        except Exception as exc:
            self._lifecycle_state = "failed"
            logger.error("Failed to load engine '%s' (model='%s'): %s", engine_id, model_id, exc)
            raise

    def unload_active_engine(self, force: bool = False) -> bool:
        """
        Release any currently loaded model from GPU and RAM safely.
        Blocks unload if active inference is executing, unless force is True.
        """
        import gc

        if self._active_inference_count > 0 and not force:
            logger.warning("Refusing to unload engine during active inference (%d active)", self._active_inference_count)
            return False

        if self._active_engine is not None:
            self._lifecycle_state = "unloading"
            engine_name = self._active_engine_id
            try:
                self._active_engine.unload()
            except Exception as exc:
                logger.warning("Error during engine unload: %s", exc)

            self._active_engine = None
            self._active_engine_id = None
            self._active_model_id = None
            self._active_inference_count = 0
            self._lifecycle_state = "not_loaded"

            # Reclaim Python RAM and PyTorch CUDA cache
            gc.collect()
            try:
                import torch
                if torch.cuda.is_available():
                    torch.cuda.empty_cache()
            except Exception:
                pass

            logger.info("ASR engine '%s' unloaded successfully", engine_name)
            return True

        self._lifecycle_state = "not_loaded"
        return False

    def check_idle_timeout(self, idle_timeout_seconds: int = 600) -> bool:
        """
        Check if the active model has exceeded the idle inactivity threshold and unload it.
        Returns True if the model was unloaded due to idle inactivity.
        """
        import time

        if idle_timeout_seconds <= 0:
            return False  # Disabled

        if (
            self._active_engine is not None
            and self._active_engine.is_loaded
            and self._active_inference_count == 0
            and self._lifecycle_state == "idle"
        ):
            idle_elapsed = time.time() - self._last_used_timestamp
            if idle_elapsed >= idle_timeout_seconds:
                logger.info(
                    "Model '%s' idle for %.1f minutes (threshold %d min). Automatically unloading.",
                    self._active_model_id,
                    idle_elapsed / 60,
                    idle_timeout_seconds // 60,
                )
                return self.unload_active_engine(force=False)

        return False


_registry: EngineRegistry | None = None


def get_engine_registry() -> EngineRegistry:
    """Get the singleton engine registry."""
    global _registry
    if _registry is None:
        _registry = EngineRegistry()
    return _registry
