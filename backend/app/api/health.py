"""
Health check and system capability inspection endpoints.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter

from app.config import get_settings
from app.engines.registry import get_engine_registry
from app.models.schemas import ResourceMonitorResponse
from app.utils.system_info import (
    get_gpu_info,
    get_process_resource_metrics,
    get_ram_info,
    get_system_cpu_percent,
    get_system_summary,
)
from app.workers.task_worker import get_transcription_worker

router = APIRouter(prefix="", tags=["system"])


@router.get("/health")
async def health_check() -> dict[str, str]:
    """Basic health check endpoint."""
    return {"status": "ok", "service": "MixNote Transcription Studio"}


@router.get("/system-info")
async def system_info() -> dict[str, Any]:
    """Comprehensive hardware, GPU VRAM, RAM, disk, Python, and FFmpeg inspection."""
    return get_system_summary()


@router.get("/system/monitor", response_model=ResourceMonitorResponse)
async def system_resource_monitor() -> dict[str, Any]:
    """
    Real-time physical hardware and Python process resource monitoring.
    Reports actual measured CPU %, RAM MB, GPU VRAM MB, loaded model lifecycle, and active jobs.
    Zero fabricated metrics (no fake temperatures or fan speeds).
    """
    settings = get_settings()
    worker = get_transcription_worker()
    registry = get_engine_registry()

    proc_metrics = get_process_resource_metrics()
    ram_info = get_ram_info()
    gpu_info = get_gpu_info()
    lifecycle = registry.get_lifecycle_status()

    tot_ram = ram_info.get("ram_total_mb", 0.0)
    avail_ram = ram_info.get("ram_available_mb", 0.0)
    used_pct = round(((tot_ram - avail_ram) / tot_ram * 100.0), 1) if tot_ram > 0 else 0.0

    return {
        "timestamp": datetime.now(timezone.utc),
        "process_cpu_percent": proc_metrics.get("process_cpu_percent", 0.0),
        "process_ram_mb": proc_metrics.get("process_ram_mb", 0.0),
        "system_cpu_percent": get_system_cpu_percent(),
        "system_ram_total_mb": tot_ram,
        "system_ram_available_mb": avail_ram,
        "system_ram_percent": used_pct,
        "gpu": gpu_info if gpu_info.get("available") else None,
        "active_jobs_count": worker.get_active_jobs_count(),
        "loaded_model_id": lifecycle.get("model_id"),
        "loaded_engine_id": lifecycle.get("engine"),
        "model_lifecycle_state": lifecycle.get("state", "not_loaded"),
        "idle_timeout_seconds": settings.model_idle_unload_minutes * 60,
    }
