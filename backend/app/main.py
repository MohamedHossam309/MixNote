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
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from app.api.router import api_router
from app.config import get_settings
from app.database import close_db, init_db
from app.engines.registry import get_engine_registry
from app.services.storage_manager import get_storage_manager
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

    # 5. Startup cleanup of expired/stale upload sessions (Prompt 5.2D / P0-08)
    try:
        from app.api.uploads import cleanup_stale_upload_sessions
        await cleanup_stale_upload_sessions(max_age_hours=settings.upload_session_expiry_hours)
    except Exception as cleanup_err:
        logger.warning("Startup upload cleanup notice: %s", cleanup_err)

    logger.info("Server ready at http://%s:%d", settings.host, settings.port)
    logger.info("============================================================")

    yield

    # Shutdown
    logger.info("Shutting down worker and unloading models...")
    worker.stop()
    get_engine_registry().unload_active_engine()
    await close_db()
    logger.info("Shutdown complete")


# ── Early Media Probe ASGI Filter Middleware ─────────────────────────


class EarlyStreamLimitException(StarletteHTTPException):
    def __init__(self, detail: str, status_code: int = 413) -> None:
        super().__init__(status_code=status_code, detail=detail)


class EarlySpoolStorageException(StarletteHTTPException):
    def __init__(self, detail: str, status_code: int = 507) -> None:
        super().__init__(status_code=status_code, detail=detail)


class EarlyMediaProbeFilterMiddleware:
    """
    ASGI middleware (Prompts 5.2B.2 & 5.2B.3) that intercepts requests to /media/probe
    BEFORE Starlette's MultiPartParser reads and spools the multipart stream to disk.

    Features:
    1. Early Content-Length preflight rejection (413 & 507).
    2. Pure ASGI receive-wrapper for unknown or chunked body streaming:
       - Incremental byte counting without in-memory buffering (O(1) memory).
       - Hard ceiling enforcement against oversized multipart bodies (413).
       - Live temporary spool disk capacity verification at and beyond rollover (507).
       - Immediate closure and OS deletion of Starlette's SpooledTemporaryFile on abort.
    3. Concurrency-safe in-flight probe storage reservations preventing multi-upload disk depletion.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["method"] == "POST":
            path = scope.get("path", "").rstrip("/")
            if path.endswith("/media/probe"):
                await self._handle_probe_request(scope, receive, send)
                return

        await self.app(scope, receive, send)

    async def _handle_probe_request(self, scope: Scope, receive: Receive, send: Send) -> None:
        storage = get_storage_manager()
        settings = storage.settings

        # Allowed body size = max upload file size + 2MB allowance for multipart boundaries and headers
        max_file_bytes = settings.max_upload_size_bytes
        max_body_bytes = max_file_bytes + (2 * 1024 * 1024)

        headers = dict(scope.get("headers", []))
        cl_raw = headers.get(b"content-length")
        content_length: int | None = None
        if cl_raw:
            try:
                content_length = int(cl_raw.decode("latin-1"))
            except (ValueError, UnicodeDecodeError):
                content_length = None

        # 1. Early preflight when Content-Length is present
        if content_length is not None:
            if content_length > max_body_bytes:
                response = JSONResponse(
                    status_code=413,
                    content={
                        "detail": (
                            f"File size ({content_length / (1024 * 1024):.1f} MiB) exceeds "
                            f"maximum allowed upload size of {settings.max_upload_size_mb} MiB."
                        )
                    },
                )
                await response(scope, receive, send)
                return

            try:
                storage.check_probe_disk_space(expected_bytes=content_length)
            except Exception as exc:
                status_code = getattr(exc, "status_code", 507)
                detail = getattr(exc, "detail", "Insufficient disk storage on server volume.")
                response = JSONResponse(
                    status_code=status_code,
                    content={"detail": detail},
                )
                await response(scope, receive, send)
                return

        # 2. In-flight reservation
        initial_reservation = content_length if content_length is not None else (10 * 1024 * 1024)
        storage.reserve_probe_space(initial_reservation)
        current_reserved = initial_reservation

        # 3. Pure ASGI receive-wrapper for active stream monitoring
        bytes_received = 0
        last_disk_check = 0
        DISK_CHECK_INTERVAL = 5 * 1024 * 1024  # Check disk every 5MB or at rollover
        response_started = False

        async def wrapped_receive():
            nonlocal bytes_received, last_disk_check, current_reserved
            message = await receive()
            msg_type = message.get("type")

            if msg_type == "http.request":
                chunk = message.get("body", b"")
                chunk_len = len(chunk)
                if chunk_len > 0:
                    bytes_received += chunk_len

                    # Enforce strict body size limit
                    if bytes_received > max_body_bytes:
                        raise EarlyStreamLimitException(
                            f"Request body size exceeds maximum allowed upload size of {settings.max_upload_size_mb} MiB.",
                            status_code=413,
                        )

                    # Dynamically update reservation if received bytes exceed initial
                    if bytes_received > current_reserved:
                        delta = bytes_received - current_reserved
                        storage.reserve_probe_space(delta)
                        current_reserved = bytes_received

                    # Check temporary volume capacity once rollover threshold (1MB) is reached
                    if bytes_received > (1024 * 1024) and (last_disk_check == 0 or bytes_received - last_disk_check >= DISK_CHECK_INTERVAL):
                        last_disk_check = bytes_received
                        try:
                            storage.check_spool_disk_space(
                                current_streamed_bytes=bytes_received,
                                current_reservation=current_reserved,
                            )
                        except Exception as exc:
                            status_code = getattr(exc, "status_code", 507)
                            detail = getattr(exc, "detail", "Insufficient disk storage on temporary spool volume.")
                            raise EarlySpoolStorageException(detail=detail, status_code=status_code)

            return message

        async def wrapped_send(message):
            nonlocal response_started
            if message.get("type") == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, wrapped_receive, wrapped_send)
        except EarlyStreamLimitException as exc:
            if not response_started:
                resp = JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})
                await resp(scope, receive, send)
        except EarlySpoolStorageException as exc:
            if not response_started:
                resp = JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})
                await resp(scope, receive, send)
        finally:
            if current_reserved > 0:
                storage.release_probe_space(current_reserved)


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

    # Early ASGI filter to protect disk from oversize or out-of-disk multipart spooling (Prompt 5.2B.2)
    app.add_middleware(EarlyMediaProbeFilterMiddleware)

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
