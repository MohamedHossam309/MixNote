"""
API router aggregation.

Combines health, engines, settings, and transcription routes
under /api/v1.
"""

from __future__ import annotations

from fastapi import APIRouter

from app.api.engines import router as engines_router
from app.api.health import router as health_router
from app.api.settings import router as settings_router
from app.api.transcriptions import router as transcriptions_router
from app.api.uploads import router as uploads_router

api_v1_router = APIRouter(prefix="/api/v1")

api_v1_router.include_router(health_router)
api_v1_router.include_router(engines_router)
api_v1_router.include_router(settings_router)
api_v1_router.include_router(transcriptions_router)
api_v1_router.include_router(uploads_router)

# Root aggregator mounted by FastAPI main app
api_router = APIRouter()
api_router.include_router(api_v1_router)
