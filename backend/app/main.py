"""
MixNote – AI Transcription Studio

Main FastAPI application entry point.
"""

from __future__ import annotations

import logging
import sys
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.router import api_router
from app.config import get_settings
from app.database import close_db, init_db
from app.engines.registry import get_engine_registry
from app.utils.ffmpeg_utils import check_ffmpeg_available
from app.utils.system_info import get_gpu_info
from app.workers.task_worker import get_transcription_worker

# ── Logging Setup (Windows CP1252 & UTF-8 Safe) ─────────────────────

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(name)-30s | %(message)s",
    datefmt="%H:%M:%S",
    handlers=[logging.StreamHandler(sys.stdout)],
)

logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)

logger = logging.getLogger("mixnote")


# ── Application Lifecycle ────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup and shutdown lifecycle management."""
    settings = get_settings()

    logger.info("============================================================")
    logger.info("  MixNote - AI Transcription Studio")
    logger.info("============================================================")
    logger.info("Starting up...")
    logger.info("Database: %s", settings.db_path)
    logger.info("Upload dir: %s", settings.upload_dir)
    logger.info("ASR engine: %s", settings.asr_engine)
    logger.info("ASR model: %s", settings.asr_model)

    # 1. Initialize SQLite tables and enable WAL mode
    await init_db()
    logger.info("Database initialized (WAL mode active)")

    # 2. Check FFmpeg availability
    ffmpeg_ok, ffmpeg_ver = check_ffmpeg_available()
    if ffmpeg_ok:
        logger.info("FFmpeg: %s", ffmpeg_ver)
    else:
        logger.warning(
            "FFmpeg not found! Audio processing will not work. "
            "Install via: winget install Gyan.FFmpeg"
        )

    # 3. Hardware check: GPU VRAM & precision capability
    gpu_info = get_gpu_info()
    if gpu_info.get("available"):
        logger.info(
            "GPU: %s (%.0f MB VRAM, %.0f MB free, CC %s, FP16=%s, BF16=%s)",
            gpu_info.get("name"),
            gpu_info.get("vram_total_mb", 0),
            gpu_info.get("vram_free_mb", 0),
            gpu_info.get("compute_capability"),
            gpu_info.get("supports_fp16"),
            gpu_info.get("supports_bf16"),
        )
    else:
        logger.info("GPU: None detected or unavailable. Using CPU inference.")

    # 4. Start background worker thread and recover interrupted jobs
    worker = get_transcription_worker()
    worker.start()
    await worker.recover_interrupted_jobs()

    logger.info("Server ready at http://%s:%d", settings.host, settings.port)
    logger.info("============================================================")

    yield

    # Shutdown
    logger.info("Shutting down worker and unloading models...")
    worker.stop()
    get_engine_registry().unload_active_engine()
    await close_db()
    logger.info("Shutdown complete")


# ── Application Factory ──────────────────────────────────────────────

def create_app() -> FastAPI:
    """Create and configure the FastAPI application."""
    settings = get_settings()

    app = FastAPI(
        title="MixNote – AI Transcription Studio",
        description="Local-first AI-powered audio transcription with Arabic-English code-switching support.",
        version="1.0.0",
        lifespan=lifespan,
        docs_url="/api/docs",
        redoc_url="/api/redoc",
    )

    # CORS middleware for frontend dev server
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            f"http://localhost:{settings.port}",
            f"http://127.0.0.1:{settings.port}",
        ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Mount API routes
    app.include_router(api_router)

    return app


app = create_app()
