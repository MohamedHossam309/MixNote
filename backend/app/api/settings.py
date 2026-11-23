"""
Persistent application settings API endpoints.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

import logging

from app.database import get_db_session
from app.engines.registry import get_engine_registry
from app.models.db_models import ApplicationSettings
from app.models.schemas import (
    VALID_COMPUTE_DEVICES,
    VALID_EXPORT_FORMATS,
    ApplicationSettingsResponse,
    SettingsUpdate,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/settings", tags=["settings"])


def _sanitize_settings_record(settings_rec: ApplicationSettings) -> bool:
    """
    Safely inspect and recover corrupted settings values (e.g. from Swagger 'string' defaults)
    while strictly preserving valid user preferences.
    Returns True if any correction was made.
    """
    corrected = False
    valid_engines = get_engine_registry().list_engine_ids()

    if (
        not settings_rec.default_engine
        or settings_rec.default_engine == "string"
        or settings_rec.default_engine not in valid_engines
    ):
        logger.warning(
            "Recovering corrupted default_engine '%s' -> falling back to 'qwen-cleo'",
            settings_rec.default_engine,
        )
        settings_rec.default_engine = "qwen-cleo"
        corrected = True

    if not settings_rec.default_model or settings_rec.default_model == "string":
        default_model = (
            "mohammedaly22/QwenCleo-ASR"
            if settings_rec.default_engine == "qwen-cleo"
            else "base"
        )
        logger.warning(
            "Recovering corrupted default_model '%s' -> falling back to '%s'",
            settings_rec.default_model,
            default_model,
        )
        settings_rec.default_model = default_model
        corrected = True

    if (
        not settings_rec.preferred_device
        or settings_rec.preferred_device == "string"
        or settings_rec.preferred_device not in VALID_COMPUTE_DEVICES
    ):
        logger.warning(
            "Recovering corrupted preferred_device '%s' -> falling back to 'auto'",
            settings_rec.preferred_device,
        )
        settings_rec.preferred_device = "auto"
        corrected = True

    if (
        not settings_rec.default_transcription_mode
        or settings_rec.default_transcription_mode not in {"clean", "verbatim"}
    ):
        settings_rec.default_transcription_mode = "clean"
        corrected = True

    if (
        not settings_rec.default_export_format
        or settings_rec.default_export_format == "string"
        or settings_rec.default_export_format not in VALID_EXPORT_FORMATS
    ):
        logger.warning(
            "Recovering corrupted default_export_format '%s' -> falling back to 'docx'",
            settings_rec.default_export_format,
        )
        settings_rec.default_export_format = "docx"
        corrected = True

    if settings_rec.ffmpeg_path == "string":
        logger.warning("Recovering corrupted ffmpeg_path 'string' -> unsetting")
        settings_rec.ffmpeg_path = None
        corrected = True

    return corrected


async def _get_or_create_settings(session: AsyncSession) -> ApplicationSettings:
    query = await session.execute(select(ApplicationSettings).limit(1))
    settings_rec = query.scalar_one_or_none()
    if settings_rec is None:
        settings_rec = ApplicationSettings()
        session.add(settings_rec)
        await session.commit()
        await session.refresh(settings_rec)
    else:
        # Check and recover corrupted settings
        if _sanitize_settings_record(settings_rec):
            await session.commit()
            await session.refresh(settings_rec)
    return settings_rec


@router.get("", response_model=ApplicationSettingsResponse)
async def get_settings_endpoint(
    session: AsyncSession = Depends(get_db_session),
) -> ApplicationSettingsResponse:
    """Retrieve current application preferences."""
    settings_rec = await _get_or_create_settings(session)
    return ApplicationSettingsResponse.model_validate(settings_rec)


@router.put("", response_model=ApplicationSettingsResponse)
async def update_settings_endpoint(
    updates: SettingsUpdate,
    session: AsyncSession = Depends(get_db_session),
) -> ApplicationSettingsResponse:
    """Update application preferences."""
    # 1. Validate fields with Pydantic validator logic
    try:
        updates.validate_fields()
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        )

    # 2. Check engine validity against registry
    registry = get_engine_registry()
    if updates.default_engine is not None:
        if not registry.is_valid_engine(updates.default_engine) or updates.default_engine == "string":
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Invalid default_engine '{updates.default_engine}'. Supported engines: {sorted(registry.list_engine_ids())}",
            )

    settings_rec = await _get_or_create_settings(session)
    target_engine = updates.default_engine if updates.default_engine is not None else settings_rec.default_engine

    # 3. Check model validity and compatibility with target engine
    if updates.default_model is not None:
        if updates.default_model == "string" or not updates.default_model.strip():
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Invalid default_model. Model ID cannot be 'string' or empty.",
            )
        if not registry.is_valid_model_for_engine(target_engine, updates.default_model):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Model '{updates.default_model}' is not compatible with engine '{target_engine}'.",
            )

    # 4. Check device validity
    if updates.preferred_device is not None:
        if updates.preferred_device not in VALID_COMPUTE_DEVICES or updates.preferred_device == "string":
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Invalid preferred_device '{updates.preferred_device}'. Supported devices: {sorted(VALID_COMPUTE_DEVICES)}",
            )

    # 5. Check export format
    if updates.default_export_format is not None:
        if updates.default_export_format not in VALID_EXPORT_FORMATS or updates.default_export_format == "string":
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Invalid default_export_format '{updates.default_export_format}'. Supported formats: {sorted(VALID_EXPORT_FORMATS)}",
            )

    if updates.default_engine is not None:
        settings_rec.default_engine = updates.default_engine
        # If model was not explicitly updated, align model to new engine if current model is incompatible
        if updates.default_model is None and not registry.is_valid_model_for_engine(updates.default_engine, settings_rec.default_model):
            settings_rec.default_model = registry.get_default_model_for_engine(updates.default_engine)
    if updates.default_model is not None:
        settings_rec.default_model = updates.default_model
    if updates.preferred_device is not None:
        settings_rec.preferred_device = updates.preferred_device
    if updates.default_transcription_mode is not None:
        settings_rec.default_transcription_mode = updates.default_transcription_mode
    if updates.default_export_format is not None:
        settings_rec.default_export_format = updates.default_export_format
    if updates.ffmpeg_path is not None:
        if updates.ffmpeg_path == "string":
            settings_rec.ffmpeg_path = None
        else:
            settings_rec.ffmpeg_path = updates.ffmpeg_path

    await session.commit()
    await session.refresh(settings_rec)
    return ApplicationSettingsResponse.model_validate(settings_rec)

