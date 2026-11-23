"""
Pytest configuration and Test Database Isolation (Prompt 5.2A).

Guarantees 100% strict isolation:
- All tests run against a disposable, temporary SQLite database.
- Production database (backend/data/mixnote.db and backups) is strictly protected by Fail-Closed barrier.
- Temporary storage directories are used for uploads, processing, and exports during tests.
"""

import asyncio
import os
import shutil
from pathlib import Path
import pytest
from starlette.testclient import TestClient

from app.config import get_settings
from app.database import close_db, get_db_session, init_db, get_session_factory
from app.main import create_app


@pytest.fixture(scope="session", autouse=True)
def setup_isolated_test_environment(tmp_path_factory):
    """
    Session-wide fixture that establishes an isolated test environment.
    Guarantees no automated test touches production data or databases.
    """
    test_dir = tmp_path_factory.mktemp("mixnote_test_env")
    test_db = test_dir / "mixnote_isolated_test.db"
    test_uploads = test_dir / "uploads"
    test_processing = test_dir / "processing"
    test_exports = test_dir / "exports"

    test_uploads.mkdir(parents=True, exist_ok=True)
    test_processing.mkdir(parents=True, exist_ok=True)
    test_exports.mkdir(parents=True, exist_ok=True)

    # Configure environment variables
    os.environ["MIXNOTE_TEST_MODE"] = "1"
    os.environ["MIXNOTE_DB_PATH"] = str(test_db)
    os.environ["MIXNOTE_UPLOAD_DIR"] = str(test_uploads)
    os.environ["MIXNOTE_PROCESSING_DIR"] = str(test_processing)
    os.environ["MIXNOTE_EXPORT_DIR"] = str(test_exports)

    # Override settings singleton
    settings = get_settings()
    settings.db_path = test_db
    settings.upload_dir = test_uploads
    settings.processing_dir = test_processing
    settings.export_dir = test_exports

    # Reset any existing engine
    asyncio.run(close_db())

    # Initialize isolated schema
    asyncio.run(init_db())

    yield {
        "test_dir": test_dir,
        "test_db": test_db,
        "settings": settings,
    }

    # Teardown
    asyncio.run(close_db())
    try:
        shutil.rmtree(test_dir, ignore_errors=True)
    except Exception:
        pass


@pytest.fixture(scope="module")
def client():
    """Create a TestClient connected exclusively to the isolated test database."""
    # Ensure tables are initialized on the test database
    asyncio.run(init_db())
    app = create_app()
    with TestClient(app) as test_client:
        yield test_client
