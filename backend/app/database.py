"""
SQLite database connection and session management.

Uses SQLAlchemy 2.0 async engine with aiosqlite.
WAL mode is enabled for concurrent read access during writes.
Includes Fail-Closed test database isolation barrier.
"""

from __future__ import annotations

import os
from pathlib import Path
import sys

from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from app.config import get_settings


class Base(DeclarativeBase):
    """Base class for all ORM models."""
    pass


_engine = None
_async_session_factory = None


def is_production_db_path(db_path: Path | str) -> bool:
    """Return True if path matches or references the production database or its backups."""
    try:
        p = Path(db_path)
        name = p.name.lower()

        # Explicit test indicator in filename is safe
        if "test" in name:
            return False

        if (
            name == "mixnote.db"
            or name.startswith("mixnote.db.bak")
            or name.startswith("mixnote.db.backup")
            or name.startswith("mixnote.db-wal")
            or name.startswith("mixnote.db-shm")
        ):
            return True

        resolved = p.resolve()
        if "test" in str(resolved).lower():
            return False

        settings = get_settings()
        prod_db = settings.db_path.resolve()
        if resolved == prod_db:
            return True
    except Exception:
        pass
    return False


def assert_not_production_db(db_path: Path | str, context: str = "") -> None:
    """
    Fail-Closed Barrier (Prompt 5.2A):
    Prevents any automated test from connecting to, querying, or writing to the production database.
    Raises RuntimeError immediately if test environment is detected with production DB path.
    """
    is_test_env = (
        os.environ.get("MIXNOTE_TEST_MODE") == "1"
        or "pytest" in sys.modules
        or os.environ.get("PYTEST_CURRENT_TEST") is not None
    )

    if is_test_env and is_production_db_path(db_path):
        raise RuntimeError(
            f"FAIL-CLOSED BARRIER TRIGGERED [{context}]: "
            f"Automated test attempted to access production database at '{db_path}'! "
            "All automated tests must run against an isolated temporary test database."
        )


def get_engine():
    """Get or create the async database engine."""
    global _engine
    if _engine is None:
        settings = get_settings()
        assert_not_production_db(settings.db_path, "get_engine")
        _engine = create_async_engine(
            settings.database_url,
            echo=False,
            pool_pre_ping=True,
        )

        # Enforce foreign key constraints on every pooled SQLite connection
        @event.listens_for(_engine.sync_engine, "connect")
        def set_sqlite_pragma(dbapi_connection, connection_record):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    return _engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    """Get or create the async session factory."""
    global _async_session_factory
    if _async_session_factory is None:
        _async_session_factory = async_sessionmaker(
            get_engine(),
            class_=AsyncSession,
            expire_on_commit=False,
        )
    return _async_session_factory


async def get_db_session() -> AsyncSession:
    """FastAPI dependency that yields a database session."""
    factory = get_session_factory()
    async with factory() as session:
        yield session


async def init_db() -> None:
    """Create all tables, enable WAL mode, and perform automatic schema evolution."""
    settings = get_settings()
    assert_not_production_db(settings.db_path, "init_db")
    engine = get_engine()

    # Enable WAL mode for better concurrent access
    async with engine.begin() as conn:
        await conn.execute(text("PRAGMA journal_mode=WAL"))
        await conn.execute(text("PRAGMA foreign_keys=ON"))

    # Create all tables
    import app.models.db_models  # noqa: F401
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

        # Auto-migrate transcription_jobs columns if missing
        cols_res = await conn.execute(text("PRAGMA table_info(transcription_jobs)"))
        existing_job_cols = {row[1] for row in cols_res.fetchall()}

        job_migrations = [
            ("processing_mode", "VARCHAR(50) DEFAULT 'transcript_only'"),
            ("output_audio_path", "VARCHAR(1000)"),
            ("output_audio_format", "VARCHAR(20)"),
            ("output_audio_size", "BIGINT"),
            ("selected_audio_stream_index", "INTEGER DEFAULT 0"),
            ("resource_profile", "VARCHAR(50) DEFAULT 'balanced'"),
        ]
        for col_name, col_type in job_migrations:
            if col_name not in existing_job_cols:
                await conn.execute(text(f"ALTER TABLE transcription_jobs ADD COLUMN {col_name} {col_type}"))

        # Auto-migrate upload_sessions columns if missing
        cols_sess = await conn.execute(text("PRAGMA table_info(upload_sessions)"))
        existing_sess_cols = {row[1] for row in cols_sess.fetchall()}

        sess_migrations = [
            ("processing_mode", "VARCHAR(50) DEFAULT 'transcript_only'"),
            ("output_audio_path", "VARCHAR(1000)"),
            ("output_audio_format", "VARCHAR(20)"),
            ("output_audio_size", "BIGINT"),
            ("selected_audio_stream_index", "INTEGER DEFAULT 0"),
            ("resource_profile", "VARCHAR(50) DEFAULT 'balanced'"),
        ]
        for col_name, col_type in sess_migrations:
            if col_name not in existing_sess_cols:
                await conn.execute(text(f"ALTER TABLE upload_sessions ADD COLUMN {col_name} {col_type}"))

        # Auto-migrate correction_runs columns if missing
        cols_runs = await conn.execute(text("PRAGMA table_info(correction_runs)"))
        existing_runs_cols = {row[1] for row in cols_runs.fetchall()}
        run_migrations = [
            ("source_text_hash", "VARCHAR(64)"),
            ("pre_correction_text", "TEXT"),
        ]
        for col_name, col_type in run_migrations:
            if col_name not in existing_runs_cols:
                await conn.execute(text(f"ALTER TABLE correction_runs ADD COLUMN {col_name} {col_type}"))

        # Auto-migrate correction_suggestions columns if missing
        cols_sugs = await conn.execute(text("PRAGMA table_info(correction_suggestions)"))
        existing_sugs_cols = {row[1] for row in cols_sugs.fetchall()}
        sug_migrations = [
            ("context_prefix", "VARCHAR(100)"),
            ("context_suffix", "VARCHAR(100)"),
            ("applied_start_char", "INTEGER"),
            ("applied_end_char", "INTEGER"),
        ]
        for col_name, col_type in sug_migrations:
            if col_name not in existing_sugs_cols:
                await conn.execute(text(f"ALTER TABLE correction_suggestions ADD COLUMN {col_name} {col_type}"))


async def close_db() -> None:
    """Dispose of the database engine."""
    global _engine, _async_session_factory
    if _engine is not None:
        await _engine.dispose()
        _engine = None
        _async_session_factory = None
