"""
System and hardware inspection utilities for MixNote.

Detects GPU details (VRAM, compute capability, precision support),
system RAM, CPU, disk space, Python environment, and FFmpeg/FFprobe availability.
"""

from __future__ import annotations

import logging
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from app.config import get_settings
from app.utils.ffmpeg_utils import check_ffmpeg_available, find_ffmpeg, find_ffprobe

logger = logging.getLogger(__name__)


def get_gpu_info() -> dict[str, Any]:
    """
    Detect NVIDIA GPU hardware using nvidia-smi.
    
    Returns structured info including:
    - available: bool
    - name: str
    - vram_total_mb: float
    - vram_free_mb: float
    - vram_used_mb: float
    - driver_version: str
    - compute_capability: str
    - supports_fp16: bool
    - supports_bf16: bool (False for Turing / CC < 8.0)
    - recommended_device: str ("cuda" or "cpu")
    - recommended_precision: str ("float16" or "float32")
    """
    nvidia_smi = shutil.which("nvidia-smi")
    if not nvidia_smi:
        # Check standard Windows paths if not on PATH
        candidates = [
            Path("C:/Windows/System32/nvidia-smi.exe"),
            Path("C:/Program Files/NVIDIA Corporation/NVSMI/nvidia-smi.exe"),
        ]
        for c in candidates:
            if c.exists():
                nvidia_smi = str(c)
                break

    if not nvidia_smi:
        return {
            "available": False,
            "reason": "nvidia-smi not found on system",
            "supports_fp16": False,
            "supports_bf16": False,
            "recommended_device": "cpu",
            "recommended_precision": "float32",
        }

    try:
        cmd = [
            nvidia_smi,
            "--query-gpu=name,memory.total,memory.free,memory.used,driver_version,compute_cap",
            "--format=csv,noheader,nounits",
        ]
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=5,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        if result.returncode != 0 or not result.stdout.strip():
            return {
                "available": False,
                "reason": f"nvidia-smi returned code {result.returncode}",
                "supports_fp16": False,
                "supports_bf16": False,
                "recommended_device": "cpu",
                "recommended_precision": "float32",
            }

        line = result.stdout.strip().split("\n")[0]
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 6:
            return {
                "available": False,
                "reason": f"Unexpected nvidia-smi output: {line}",
                "supports_fp16": False,
                "supports_bf16": False,
                "recommended_device": "cpu",
                "recommended_precision": "float32",
            }

        name = parts[0]
        vram_total = float(parts[1])
        vram_free = float(parts[2])
        vram_used = float(parts[3])
        driver_version = parts[4]
        compute_cap_str = parts[5]

        # Parse compute capability
        try:
            compute_cap = float(compute_cap_str)
        except ValueError:
            compute_cap = 0.0

        # Hardware capabilities rule:
        # FP16 tensor cores available on CC >= 7.0 (Volta, Turing 7.5, Ampere 8.x)
        supports_fp16 = compute_cap >= 7.0
        # BF16 native operations require Ampere or newer (CC >= 8.0)
        # Turing (Quadro T1000 = CC 7.5) DOES NOT support native BF16!
        supports_bf16 = compute_cap >= 8.0

        # Recommendation:
        # If free VRAM > 2000 MB and supports FP16, GPU FP16 is viable for 0.6B models.
        # For 1.7B models or when VRAM is tight (< 2.5 GB free), CPU is recommended.
        recommended_device = "cuda" if vram_free >= 1500 else "cpu"
        recommended_precision = "float16" if supports_fp16 else "float32"

        return {
            "available": True,
            "name": name,
            "vram_total_mb": vram_total,
            "vram_free_mb": vram_free,
            "vram_used_mb": vram_used,
            "driver_version": driver_version,
            "compute_capability": compute_cap_str,
            "supports_fp16": supports_fp16,
            "supports_bf16": supports_bf16,
            "recommended_device": recommended_device,
            "recommended_precision": recommended_precision,
        }
    except Exception as exc:
        logger.warning("Error querying nvidia-smi: %s", exc)
        return {
            "available": False,
            "reason": str(exc),
            "supports_fp16": False,
            "supports_bf16": False,
            "recommended_device": "cpu",
            "recommended_precision": "float32",
        }


def get_ram_info() -> dict[str, float]:
    """Get system RAM in megabytes."""
    total_mb = 0.0
    free_mb = 0.0

    if os.name == "nt":
        try:
            # Use PowerShell or ctypes GlobalMemoryStatusEx
            import ctypes

            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            stat = MEMORYSTATUSEX()
            stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
                total_mb = round(stat.ullTotalPhys / (1024 * 1024), 2)
                free_mb = round(stat.ullAvailPhys / (1024 * 1024), 2)
        except Exception as exc:
            logger.debug("ctypes memory query failed: %s", exc)

    return {
        "ram_total_mb": total_mb,
        "ram_available_mb": free_mb,
    }


_last_cpu_sample_time: float = 0.0
_last_proc_time_sample: float = 0.0
_last_calculated_cpu_pct: float = 0.0

_last_sys_idle: int = 0
_last_sys_kernel: int = 0
_last_sys_user: int = 0
_last_sys_sample_time: float = 0.0
_last_sys_cpu_pct: float = 0.0


def get_system_cpu_percent() -> float:
    """
    Measure genuine system-wide CPU utilization using Win32 GetSystemTimes.
    Non-blocking: computes differential against previous sample without freezing.
    """
    global _last_sys_idle, _last_sys_kernel, _last_sys_user, _last_sys_sample_time, _last_sys_cpu_pct
    import time

    if os.name != "nt":
        return 0.0

    try:
        import ctypes
        from ctypes import wintypes

        class FILETIME(ctypes.Structure):
            _fields_ = [("dwLowDateTime", wintypes.DWORD), ("dwHighDateTime", wintypes.DWORD)]

        def _ft_to_int(ft: FILETIME) -> int:
            return (ft.dwHighDateTime << 32) + ft.dwLowDateTime

        idle_ft, kern_ft, user_ft = FILETIME(), FILETIME(), FILETIME()
        if not ctypes.windll.kernel32.GetSystemTimes(
            ctypes.byref(idle_ft), ctypes.byref(kern_ft), ctypes.byref(user_ft)
        ):
            return _last_sys_cpu_pct

        curr_idle = _ft_to_int(idle_ft)
        curr_kern = _ft_to_int(kern_ft)
        curr_user = _ft_to_int(user_ft)
        now = time.time()

        if _last_sys_sample_time > 0 and (now - _last_sys_sample_time) >= 0.2:
            d_idle = curr_idle - _last_sys_idle
            d_kern = curr_kern - _last_sys_kernel
            d_user = curr_user - _last_sys_user
            d_total = d_kern + d_user
            if d_total > 0 and d_idle <= d_total:
                _last_sys_cpu_pct = round(max(0.0, min(100.0, (1.0 - (d_idle / d_total)) * 100.0)), 1)
            _last_sys_idle = curr_idle
            _last_sys_kernel = curr_kern
            _last_sys_user = curr_user
            _last_sys_sample_time = now
        elif _last_sys_sample_time == 0:
            _last_sys_idle = curr_idle
            _last_sys_kernel = curr_kern
            _last_sys_user = curr_user
            _last_sys_sample_time = now

        return _last_sys_cpu_pct
    except Exception as exc:
        logger.debug("Win32 GetSystemTimes failed: %s", exc)
        return _last_sys_cpu_pct


def get_process_resource_metrics() -> dict[str, float]:
    """
    Query real process memory and CPU consumption for the Python backend.
    Uses Win32 APIs without third-party dependencies or security bypasses.
    Disentangles process-level CPU from overall system CPU.
    """
    global _last_cpu_sample_time, _last_proc_time_sample, _last_calculated_cpu_pct
    import time

    ram_mb = 0.0
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes

            ctypes.windll.kernel32.GetCurrentProcess.restype = wintypes.HANDLE

            class PMC(ctypes.Structure):
                _fields_ = [
                    ("cb", wintypes.DWORD),
                    ("PageFaultCount", wintypes.DWORD),
                    ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t),
                ]

            ctypes.windll.psapi.GetProcessMemoryInfo.argtypes = [
                wintypes.HANDLE,
                ctypes.POINTER(PMC),
                wintypes.DWORD,
            ]
            pmc = PMC()
            pmc.cb = ctypes.sizeof(PMC)
            h = ctypes.windll.kernel32.GetCurrentProcess()
            if ctypes.windll.psapi.GetProcessMemoryInfo(h, ctypes.byref(pmc), pmc.cb):
                ram_mb = round(pmc.WorkingSetSize / (1024 * 1024), 2)
        except Exception as exc:
            logger.debug("Process memory query failed: %s", exc)

    # CPU estimation via time.process_time()
    now_wall = time.time()
    now_proc = time.process_time()
    if _last_cpu_sample_time > 0:
        elapsed_wall = now_wall - _last_cpu_sample_time
        if elapsed_wall >= 0.5:
            elapsed_proc = now_proc - _last_proc_time_sample
            cpu_cores = os.cpu_count() or 1
            cpu_pct = min(100.0, max(0.0, (elapsed_proc / (elapsed_wall * cpu_cores)) * 100.0))
            _last_calculated_cpu_pct = round(cpu_pct, 1)
            _last_cpu_sample_time = now_wall
            _last_proc_time_sample = now_proc
    else:
        _last_cpu_sample_time = now_wall
        _last_proc_time_sample = now_proc

    return {
        "process_ram_mb": ram_mb,
        "process_cpu_percent": _last_calculated_cpu_pct,
    }


def get_disk_info() -> dict[str, float]:
    """Get disk space in gigabytes for the volume hosting the data directory."""
    settings = get_settings()
    target_path = str(settings.upload_dir)

    try:
        usage = shutil.disk_usage(target_path)
        return {
            "disk_total_gb": round(usage.total / (1024**3), 2),
            "disk_free_gb": round(usage.free / (1024**3), 2),
            "disk_used_gb": round(usage.used / (1024**3), 2),
        }
    except Exception as exc:
        logger.warning("Could not read disk usage for %s: %s", target_path, exc)
        return {
            "disk_total_gb": 0.0,
            "disk_free_gb": 0.0,
            "disk_used_gb": 0.0,
        }


def get_system_summary() -> dict[str, Any]:
    """Aggregate full system health and hardware capabilities."""
    settings = get_settings()
    ffmpeg_ok, ffmpeg_version = check_ffmpeg_available()
    ffmpeg_bin = find_ffmpeg()
    ffprobe_bin = find_ffprobe()

    gpu_info = get_gpu_info()
    ram_info = get_ram_info()
    disk_info = get_disk_info()

    return {
        "app_name": "MixNote – AI Transcription Studio",
        "version": "1.0.0",
        "platform": {
            "os": platform.system(),
            "os_release": platform.release(),
            "os_version": platform.version(),
            "architecture": platform.machine(),
            "processor": platform.processor(),
        },
        "python": {
            "version": sys.version.split()[0],
            "executable": sys.executable,
            "is_virtual_env": sys.prefix != sys.base_prefix,
        },
        "gpu": gpu_info,
        "ram": ram_info,
        "disk": disk_info,
        "ffmpeg": {
            "available": ffmpeg_ok,
            "version": ffmpeg_version,
            "ffmpeg_path": str(ffmpeg_bin) if ffmpeg_bin else None,
            "ffprobe_path": str(ffprobe_bin) if ffprobe_bin else None,
        },
        "config": {
            "default_engine": settings.asr_engine,
            "default_model": settings.asr_model,
            "preferred_device": settings.device,
            "max_upload_size_mb": settings.max_upload_size_mb,
            "max_upload_size_bytes": settings.max_upload_size_bytes,
            "upload_chunk_size_mb": settings.upload_chunk_size_mb,
            "upload_safety_margin_mb": settings.upload_safety_margin_mb,
            "data_directory": str(settings.upload_dir.parent),
        },
    }
