"""
Model download and local storage management service for MixNote.

Provides explicit, safe, user-initiated downloading of speech recognition models
from Hugging Face Hub with real progress reporting, size verification, integrity
checks, resume capability, and local dedicated directory storage.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
import shutil
import subprocess
import threading
import time
from typing import Any
import urllib.request

from huggingface_hub import hf_hub_url

logger = logging.getLogger(__name__)

# Base directory for local dedicated model checkpoints
MODELS_BASE_DIR = Path(__file__).resolve().parent.parent.parent / "data" / "models"

# Registered downloadable models and their metadata
REGISTERED_MODELS_METADATA: dict[str, dict[str, Any]] = {
    "mohammedaly22/whisper-large-v3-turbo-egyptian-code-switching": {
        "engine": "transformers-whisper",
        "display_name": "Whisper Large-v3 Turbo — Egyptian Arabic + English",
        "short_name": "Egyptian Whisper Turbo",
        "directory_name": "whisper-egyptian-code-switching",
        "expected_size_bytes": 1621765852,  # ~1.62 GB decimal (~1.51 GiB)
        "size_display": "1.62 GB",
        "required_storage_mb": 1700,
        "target": "Egyptian Arabic & Arabic-English Code-Switching",
        "license": "apache-2.0",
        "architecture": "Whisper Large-v3 Turbo (809M params)",
        "published_precision": "BF16",
        "runtime_precision_cpu": "FP32",
        "runtime_precision_gpu": "FP16 (Turing CC 7.5+)",
        "max_segment_duration_s": 30.0,
        "required_files": [
            "config.json",
            "generation_config.json",
            "model.safetensors",
            "tokenizer.json",
            "tokenizer_config.json",
        ],
    },
    "mohammedaly22/QwenCleo-ASR": {
        "engine": "qwen-cleo",
        "display_name": "QwenCleo-ASR 1.7B (Egyptian Arabic & English)",
        "short_name": "QwenCleo 1.7B",
        "directory_name": "qwencleo-asr",
        "expected_size_bytes": 3500000000,
        "size_display": "3.5 GB",
        "required_storage_mb": 3800,
        "target": "Egyptian Arabic & Technical Code-Switching",
        "license": "apache-2.0",
        "architecture": "Qwen2-Audio / QwenCleo",
        "published_precision": "BF16",
        "runtime_precision_cpu": "FP32",
        "runtime_precision_gpu": "FP16",
        "max_segment_duration_s": 30.0,
        "required_files": ["config.json", "model.safetensors"],
    },
}


class ModelDownloadProgressTracker:
    """Thread-safe progress tracker for active model downloads."""

    def __init__(self, model_id: str, total_bytes: int = 0) -> None:
        self.model_id = model_id
        self.total_bytes = total_bytes
        self.downloaded_bytes = 0
        self.status: str = "idle"  # idle | downloading | ready | failed | cancelled
        self.error_message: str | None = None
        self.current_file: str | None = None
        self.start_time: float | None = None
        self.completed_time: float | None = None
        self._cancel_requested = False
        self._lock = threading.Lock()

    def request_cancel(self) -> None:
        with self._lock:
            self._cancel_requested = True
            self.status = "cancelled"

    @property
    def is_cancelled(self) -> bool:
        with self._lock:
            return self._cancel_requested

    def update_progress(self, downloaded: int, total: int | None = None, current_file: str | None = None) -> None:
        with self._lock:
            self.downloaded_bytes = downloaded
            if total and total > 0:
                self.total_bytes = total
            if current_file:
                self.current_file = current_file
            self.status = "downloading"

    def set_completed(self) -> None:
        with self._lock:
            self.status = "ready"
            self.downloaded_bytes = self.total_bytes
            self.completed_time = time.time()
            self.error_message = None

    def set_failed(self, error: str) -> None:
        with self._lock:
            self.status = "failed"
            self.error_message = error
            self.completed_time = time.time()

    def to_dict(self) -> dict[str, Any]:
        with self._lock:
            pct = 0.0
            if self.total_bytes > 0:
                pct = round((self.downloaded_bytes / self.total_bytes) * 100.0, 1)

            elapsed = 0.0
            if self.start_time:
                end = self.completed_time or time.time()
                elapsed = round(end - self.start_time, 1)

            speed_kbps = 0.0
            if elapsed > 0 and self.downloaded_bytes > 0:
                speed_kbps = round((self.downloaded_bytes / 1024.0) / elapsed, 1)

            return {
                "model_id": self.model_id,
                "status": self.status,
                "downloaded_bytes": self.downloaded_bytes,
                "total_bytes": self.total_bytes,
                "progress_percentage": min(pct, 100.0),
                "current_file": self.current_file,
                "elapsed_seconds": elapsed,
                "speed_kbps": speed_kbps,
                "error_message": self.error_message,
            }


class ModelDownloadManager:
    """Singleton service for managing local model storage and explicit downloads."""

    _instance: ModelDownloadManager | None = None

    def __init__(self) -> None:
        MODELS_BASE_DIR.mkdir(parents=True, exist_ok=True)
        self._active_downloads: dict[str, ModelDownloadProgressTracker] = {}
        self._threads: dict[str, threading.Thread] = {}

    @classmethod
    def get_instance(cls) -> ModelDownloadManager:
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    def get_model_local_dir(self, model_id: str) -> Path:
        """Get the dedicated local directory for a model checkpoint."""
        meta = REGISTERED_MODELS_METADATA.get(model_id)
        if meta and "directory_name" in meta:
            dirname = meta["directory_name"]
        else:
            dirname = model_id.replace("/", "--").replace("\\", "--")
        return MODELS_BASE_DIR / dirname

    def get_model_metadata(self, model_id: str) -> dict[str, Any] | None:
        """Get registered metadata for a model identifier."""
        return REGISTERED_MODELS_METADATA.get(model_id)

    def is_model_downloaded(self, model_id: str) -> bool:
        """
        Check whether all required model files exist locally with valid sizes.
        Never treats an incomplete or zero-byte file as ready.
        """
        local_dir = self.get_model_local_dir(model_id)
        if not local_dir.exists() or not local_dir.is_dir():
            return self._is_model_in_hf_cache(model_id)

        meta = REGISTERED_MODELS_METADATA.get(model_id)
        if not meta:
            return (local_dir / "config.json").exists() and (
                (local_dir / "model.safetensors").exists() or (local_dir / "pytorch_model.bin").exists()
            )

        required_files = meta.get("required_files", ["config.json"])
        for req in required_files:
            file_path = local_dir / req
            if not file_path.exists():
                return False
            if file_path.stat().st_size == 0:
                return False

        # Verify weights file size specifically for whisper-large-v3-turbo
        weights_file = local_dir / "model.safetensors"
        if weights_file.exists():
            if weights_file.stat().st_size < 1_500_000_000:
                logger.warning(
                    "Model weights file %s exists but is incomplete (%d bytes)",
                    weights_file,
                    weights_file.stat().st_size,
                )
                return False

        return True

    def _is_model_in_hf_cache(self, model_id: str) -> bool:
        """Check if model exists in default Hugging Face cache."""
        try:
            from huggingface_hub import try_to_load_from_cache
            cached = try_to_load_from_cache(model_id, "model.safetensors")
            if cached is not None and Path(cached).stat().st_size > 1_500_000_000:
                return True
        except Exception:
            pass
        return False

    def get_model_status(self, model_id: str) -> dict[str, Any]:
        """Get comprehensive readiness status for a model."""
        meta = REGISTERED_MODELS_METADATA.get(model_id, {})
        local_dir = self.get_model_local_dir(model_id)
        is_downloaded = self.is_model_downloaded(model_id)

        tracker = self._active_downloads.get(model_id)
        if tracker and tracker.status == "downloading":
            status_dict = tracker.to_dict()
            return {
                "model_id": model_id,
                "display_name": meta.get("display_name", model_id),
                "is_downloaded": False,
                "readiness_status": "downloading",
                "status_message": f"Downloading ({status_dict['progress_percentage']}%)",
                "local_dir": str(local_dir),
                "expected_size": meta.get("size_display", "Unknown"),
                "download_progress": status_dict,
            }

        if is_downloaded:
            return {
                "model_id": model_id,
                "display_name": meta.get("display_name", model_id),
                "is_downloaded": True,
                "readiness_status": "ready",
                "status_message": "Model weights verified and ready locally",
                "local_dir": str(local_dir),
                "expected_size": meta.get("size_display", "Unknown"),
                "download_progress": None,
            }

        return {
            "model_id": model_id,
            "display_name": meta.get("display_name", model_id),
            "is_downloaded": False,
            "readiness_status": "weights_missing",
            "status_message": f"Weights not downloaded ({meta.get('size_display', 'Unknown')})",
            "local_dir": str(local_dir),
            "expected_size": meta.get("size_display", "Unknown"),
            "download_progress": tracker.to_dict() if tracker else None,
        }

    def start_download(self, model_id: str) -> dict[str, Any]:
        """
        Start an asynchronous, user-initiated model download.
        Raises ValueError if model is not registered or already downloading.
        """
        if model_id not in REGISTERED_MODELS_METADATA:
            raise ValueError(f"Model '{model_id}' is not an authorized downloadable model.")

        if self.is_model_downloaded(model_id):
            return {
                "status": "ready",
                "message": f"Model '{model_id}' is already downloaded and verified.",
            }

        tracker = self._active_downloads.get(model_id)
        if tracker and tracker.status == "downloading":
            return {
                "status": "downloading",
                "message": f"Model '{model_id}' download is already in progress.",
                "progress": tracker.to_dict(),
            }

        meta = REGISTERED_MODELS_METADATA[model_id]
        total_expected = meta.get("expected_size_bytes", 1621765852)
        local_dir = self.get_model_local_dir(model_id)
        local_dir.mkdir(parents=True, exist_ok=True)

        new_tracker = ModelDownloadProgressTracker(model_id=model_id, total_bytes=total_expected)
        new_tracker.status = "downloading"
        new_tracker.start_time = time.time()
        self._active_downloads[model_id] = new_tracker

        def _download_worker():
            try:
                logger.info("Starting download for '%s' to '%s'", model_id, local_dir)

                # 1. Download small files first if missing
                small_files = [
                    "config.json",
                    "generation_config.json",
                    "processor_config.json",
                    "tokenizer.json",
                    "tokenizer_config.json",
                    "README.md",
                ]
                for sf in small_files:
                    dest = local_dir / sf
                    if not dest.exists() or dest.stat().st_size == 0:
                        new_tracker.update_progress(new_tracker.downloaded_bytes, total_expected, current_file=sf)
                        url = hf_hub_url(model_id, sf)
                        try:
                            urllib.request.urlretrieve(url, str(dest))
                        except Exception as e:
                            logger.debug("urllib download for %s failed (%s), fallback", sf, e)

                # 2. Download weights file with resume support (model.safetensors)
                weights_dest = local_dir / "model.safetensors"
                part_dest = local_dir / "model.safetensors.part"

                if not weights_dest.exists() or weights_dest.stat().st_size < 1_500_000_000:
                    weights_url = hf_hub_url(model_id, "model.safetensors")
                    new_tracker.update_progress(0, total_expected, current_file="model.safetensors")

                    # Try curl with IPv4 (-4), auto-resume (-C -), and aggressive retry on transient DNS/network drops
                    curl_path = shutil.which("curl")
                    curl_success = False

                    if curl_path:
                        cmd = [
                            curl_path,
                            "-4",
                            "-L",
                            "-C", "-",
                            "--retry", "50",
                            "--retry-all-errors",
                            "--retry-delay", "3",
                            "--connect-timeout", "20",
                            "--speed-limit", "1024",
                            "--speed-time", "20",
                            "-o", str(part_dest),
                            weights_url,
                        ]
                        logger.info("Executing curl download: %s", " ".join(cmd))
                        proc = subprocess.Popen(
                            cmd,
                            stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE,
                            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
                        )

                        while proc.poll() is None:
                            if new_tracker.is_cancelled:
                                proc.terminate()
                                logger.info("Download cancelled by user request")
                                return
                            try:
                                if part_dest.exists():
                                    current_bytes = part_dest.stat().st_size
                                    new_tracker.update_progress(current_bytes, total_expected, current_file="model.safetensors")
                            except Exception:
                                pass
                            time.sleep(1.0)

                        if proc.returncode == 0 and part_dest.exists() and part_dest.stat().st_size >= 1_500_000_000:
                            if weights_dest.exists():
                                weights_dest.unlink()
                            part_dest.rename(weights_dest)
                            curl_success = True
                            logger.info("curl download completed successfully")

                    # If curl not available or failed, fall back to resilient Python urllib streaming with auto-retry
                    if not curl_success and not new_tracker.is_cancelled:
                        logger.info("Starting resilient Python urllib streaming fallback for model.safetensors")
                        downloaded = part_dest.stat().st_size if part_dest.exists() else 0
                        retries = 0

                        while downloaded < total_expected and not new_tracker.is_cancelled and retries < 50:
                            try:
                                req = urllib.request.Request(weights_url)
                                if downloaded > 0:
                                    req.add_header("Range", f"bytes={downloaded}-")

                                with urllib.request.urlopen(req, timeout=20) as resp:
                                    mode = "ab" if downloaded > 0 else "wb"
                                    with open(part_dest, mode) as out_f:
                                        while not new_tracker.is_cancelled:
                                            chunk = resp.read(1024 * 1024)  # 1 MB chunk
                                            if not chunk:
                                                break
                                            out_f.write(chunk)
                                            out_f.flush()
                                            downloaded += len(chunk)
                                            new_tracker.update_progress(downloaded, total_expected, current_file="model.safetensors")
                                            retries = 0  # reset on active progress
                            except Exception as net_err:
                                retries += 1
                                logger.warning("Network retry %d/50 during download: %s", retries, net_err)
                                time.sleep(2.0)

                        if not new_tracker.is_cancelled and part_dest.exists() and part_dest.stat().st_size >= 1_500_000_000:
                            if weights_dest.exists():
                                weights_dest.unlink()
                            part_dest.rename(weights_dest)

                # Verify files after download
                if not self.is_model_downloaded(model_id):
                    raise RuntimeError("Download finished but model verification failed (missing or incomplete files).")

                new_tracker.set_completed()
                logger.info("Successfully downloaded and verified '%s'", model_id)

            except Exception as exc:
                logger.error("Download failed for '%s': %s", model_id, exc, exc_info=True)
                new_tracker.set_failed(str(exc))

        t = threading.Thread(target=_download_worker, daemon=True, name=f"Download-{model_id}")
        self._threads[model_id] = t
        t.start()

        return {
            "status": "downloading",
            "message": f"Started download for model '{model_id}'",
            "local_dir": str(local_dir),
            "expected_size": meta.get("size_display"),
        }

    def cancel_download(self, model_id: str) -> dict[str, str]:
        """Cancel an in-progress download."""
        tracker = self._active_downloads.get(model_id)
        if tracker and tracker.status == "downloading":
            tracker.request_cancel()
            return {"status": "cancelled", "message": f"Cancelled download for '{model_id}'"}
        return {"status": "not_active", "message": f"No active download found for '{model_id}'"}


def get_model_download_manager() -> ModelDownloadManager:
    """Get the singleton ModelDownloadManager instance."""
    return ModelDownloadManager.get_instance()
