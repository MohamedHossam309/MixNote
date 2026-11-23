"""
Engine and model management API endpoints.
Provides engine capability inspection, model listing, hardware resource monitoring,
and user-initiated local model downloads with real-time progress.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, status

from app.engines.registry import get_engine_registry
from app.models.schemas import (
    ModelDownloadProgressResponse,
    ModelDownloadRequest,
    ModelInfoResponse,
)
from app.services.model_downloader import (
    REGISTERED_MODELS_METADATA,
    get_model_download_manager,
)
from app.utils.system_info import get_gpu_info

router = APIRouter(prefix="", tags=["engines"])


@router.get("/engines")
async def list_engines() -> list[dict[str, Any]]:
    """List all registered ASR engines and their capabilities."""
    registry = get_engine_registry()
    return registry.list_engines()


@router.get("/models")
async def list_models() -> list[dict[str, Any]]:
    """List all recommended and supported models with real-time readiness and size."""
    downloader = get_model_download_manager()

    raw_models = [
        {
            "engine": "transformers-whisper",
            "model_id": "mohammedaly22/whisper-large-v3-turbo-egyptian-code-switching",
            "display_name": "Whisper Large-v3 Turbo — Egyptian Arabic + English",
            "recommended": True,
            "target": "Egyptian Arabic & English Code-Switching (809M params)",
            "required_vram_mb": 2000,
            "supports_gpu": True,
            "supports_cpu": True,
            "size_display": "1.62 GB",
            "architecture": "Whisper Large-v3 Turbo",
        },
        {
            "engine": "faster-whisper",
            "model_id": "base",
            "display_name": "Faster-Whisper Base",
            "recommended": False,
            "target": "Multilingual Fast Baseline (74M params)",
            "required_vram_mb": 500,
            "supports_gpu": True,
            "supports_cpu": True,
            "size_display": "145 MB",
            "architecture": "Whisper Base",
        },
        {
            "engine": "faster-whisper",
            "model_id": "small",
            "display_name": "Faster-Whisper Small",
            "recommended": False,
            "target": "Multilingual Medium Quality (244M params)",
            "required_vram_mb": 1000,
            "supports_gpu": True,
            "supports_cpu": True,
            "size_display": "488 MB",
            "architecture": "Whisper Small",
        },
        {
            "engine": "qwen-cleo",
            "model_id": "mohammedaly22/QwenCleo-ASR",
            "display_name": "QwenCleo-ASR 1.7B",
            "recommended": False,
            "target": "Egyptian Arabic & Technical Code-Switching (1.7B params)",
            "required_vram_mb": 3500,
            "supports_gpu": True,
            "supports_cpu": True,
            "size_display": "3.5 GB",
            "architecture": "Qwen2-Audio",
        },
        {
            "engine": "qwen3-asr",
            "model_id": "Qwen/Qwen3-ASR-0.6B",
            "display_name": "Qwen3-ASR 0.6B",
            "recommended": False,
            "target": "General Arabic & English (0.6B params)",
            "required_vram_mb": 1500,
            "supports_gpu": True,
            "supports_cpu": True,
            "size_display": "1.2 GB",
            "architecture": "Qwen3-ASR",
        },
        {
            "engine": "mock-asr",
            "model_id": "mock-v1",
            "display_name": "Mock ASR Engine (Testing Only)",
            "recommended": False,
            "target": "Pipeline Testing / Verification Only",
            "required_vram_mb": 0,
            "supports_gpu": True,
            "supports_cpu": True,
            "size_display": "0 MB",
            "architecture": "Mock",
        },
    ]

    # Augment with dynamic download and readiness status
    results = []
    for m in raw_models:
        mid = m["model_id"]
        status_info = downloader.get_model_status(mid)
        # Check faster-whisper default caching
        if m["engine"] == "faster-whisper" and mid == "base":
            try:
                from huggingface_hub import try_to_load_from_cache
                cached = try_to_load_from_cache("Systran/faster-whisper-base", "model.bin")
                is_dl = cached is not None
            except Exception:
                is_dl = False
            status_info = {
                "is_downloaded": is_dl,
                "readiness_status": "ready" if is_dl else "weights_missing",
                "status_message": "Ready" if is_dl else "Weights not downloaded",
            }

        item = {**m}
        item["is_downloaded"] = status_info.get("is_downloaded", False)
        item["readiness_status"] = status_info.get("readiness_status", "weights_missing")
        item["status_message"] = status_info.get("status_message", "")
        item["download_progress"] = status_info.get("download_progress")
        results.append(item)

    return results


@router.get("/models/info/{model_id:path}", response_model=ModelInfoResponse)
async def get_model_info(model_id: str) -> dict[str, Any]:
    """Get detailed model metadata, expected size, storage directory, and status."""
    downloader = get_model_download_manager()
    meta = downloader.get_model_metadata(model_id)
    if not meta:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Model '{model_id}' is not in the registered models directory.",
        )

    status_info = downloader.get_model_status(model_id)
    return {
        "model_id": model_id,
        "engine": meta["engine"],
        "display_name": meta["display_name"],
        "size_display": meta["size_display"],
        "expected_size_bytes": meta["expected_size_bytes"],
        "required_storage_mb": meta["required_storage_mb"],
        "target": meta["target"],
        "license": meta["license"],
        "architecture": meta["architecture"],
        "is_downloaded": status_info["is_downloaded"],
        "readiness_status": status_info["readiness_status"],
        "status_message": status_info["status_message"],
        "local_dir": status_info["local_dir"],
        "download_progress": status_info.get("download_progress"),
    }


@router.post("/models/download")
async def download_model(request: ModelDownloadRequest) -> dict[str, Any]:
    """
    Explicitly initiate local download of an authorized model checkpoint.
    Does not allow arbitrary public URLs.
    """
    downloader = get_model_download_manager()
    try:
        result = downloader.start_download(request.model_id)
        return result
    except ValueError as val_err:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(val_err),
        )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to initiate download: {exc}",
        )


@router.get("/models/download/progress", response_model=ModelDownloadProgressResponse)
async def get_download_progress(
    model_id: str = Query(..., description="Target model identifier"),
) -> dict[str, Any]:
    """Poll real-time progress for an ongoing or completed model download."""
    downloader = get_model_download_manager()
    tracker = downloader._active_downloads.get(model_id)
    if tracker:
        return tracker.to_dict()

    # Check if already completed and verified locally
    if downloader.is_model_downloaded(model_id):
        meta = downloader.get_model_metadata(model_id) or {}
        tot = meta.get("expected_size_bytes", 0)
        return {
            "model_id": model_id,
            "status": "ready",
            "downloaded_bytes": tot,
            "total_bytes": tot,
            "progress_percentage": 100.0,
            "current_file": None,
            "elapsed_seconds": 0.0,
            "speed_kbps": 0.0,
            "error_message": None,
        }

    return {
        "model_id": model_id,
        "status": "idle",
        "downloaded_bytes": 0,
        "total_bytes": 0,
        "progress_percentage": 0.0,
        "current_file": None,
        "elapsed_seconds": 0.0,
        "speed_kbps": 0.0,
        "error_message": None,
    }


@router.post("/models/download/cancel")
async def cancel_download(request: ModelDownloadRequest) -> dict[str, str]:
    """Request safe cancellation of an active model download."""
    downloader = get_model_download_manager()
    return downloader.cancel_download(request.model_id)


@router.get("/models/status")
async def get_model_status() -> dict[str, Any]:
    """Get active model, device, and VRAM memory consumption."""
    registry = get_engine_registry()
    gpu = get_gpu_info()

    active_engine = registry._active_engine
    if active_engine is not None and active_engine.is_loaded:
        model_info = active_engine.get_model_info()
        device_info = active_engine.get_device_info()
        return {
            "loaded": True,
            "engine": model_info.get("engine"),
            "model_id": model_info.get("model_id"),
            "device": device_info.get("device"),
            "precision": device_info.get("precision") or device_info.get("compute_type"),
            "gpu": gpu,
        }

    return {
        "loaded": False,
        "engine": None,
        "model_id": None,
        "device": None,
        "precision": None,
        "gpu": gpu,
    }


@router.post("/models/unload")
async def unload_model() -> dict[str, str]:
    """Release active model weights from GPU and RAM."""
    registry = get_engine_registry()
    unloaded = registry.unload_active_engine()
    if not unloaded and registry.get_lifecycle_status().get("active_inferences", 0) > 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot unload model while inference is actively executing.",
        )
    return {"message": "Active model unloaded successfully"}
