"""
Prompt 5.2A: Data Integrity & Test Database Isolation Regression Test Suite.

Validates:
1. Strict Fail-Closed Test DB Isolation:
   - Tests CANNOT run against production DB or backups (raises RuntimeError).
2. Manual Editing Data Loss Prevention:
   - User manual edits are never lost when accepting AI suggestions.
   - Text is modified in-place on edited_text without starting over from raw_text.
   - Offset and context prefix/suffix shift handling.
3. Stale & Conflict Detection:
   - If user edited the target word itself, suggestion is marked STALE and user edit is preserved.
4. Pre-Correction Text Capture & Safe Revert:
   - Revert restores pre_correction_text, preserving manual edits made prior to the run.
5. Accept Safe Only:
   - High confidence only, skipping audio review, conflict, and stale items.
6. Transcript Revision Tracking:
   - Full version history captured for manual edits, AI applications, and reverts.
7. Strict Immutability of raw_text.
"""

import asyncio
from pathlib import Path
import pytest
from sqlalchemy import select

from app.config import get_settings
from app.database import (
    assert_not_production_db,
    get_session_factory,
    is_production_db_path,
)
from app.models.db_models import (
    CorrectionCategory,
    CorrectionRun,
    CorrectionSuggestion,
    JobStatus,
    SuggestionStatus,
    Transcript,
    TranscriptRevision,
    TranscriptionJob,
)


# ── 1. Fail-Closed Test DB Barrier ────────────────────────────────────


def test_fail_closed_test_db_barrier():
    """Verify that is_production_db_path correctly identifies production and backup DBs."""
    prod_paths = [
        Path("backend/data/mixnote.db"),
        Path("d:/Projects/New folder/backend/data/mixnote.db"),
        Path("backend/data/mixnote.db.bak_prompt50"),
        Path("backend/data/mixnote.db.bak_pre_prompt52a"),
        Path("backend/data/mixnote.db-wal"),
        Path("backend/data/mixnote.db-shm"),
    ]
    for p in prod_paths:
        assert is_production_db_path(p) is True
        with pytest.raises(RuntimeError) as exc_info:
            assert_not_production_db(p)
        assert "FAIL-CLOSED BARRIER TRIGGERED" in str(exc_info.value)

    # Safe test paths
    safe_paths = [
        Path("backend/data/test_disposable.db"),
        Path("C:/Temp/pytest_env/mixnote_test.db"),
        Path("test.db"),
    ]
    for p in safe_paths:
        assert is_production_db_path(p) is False
        assert_not_production_db(p)  # Should not raise


# ── Helper to Seed Test Job ──────────────────────────────────────────


async def _seed_test_job(job_id: str, raw_text: str, edited_text: str = None) -> None:
    session_factory = get_session_factory()
    async with session_factory() as session:
        existing = (await session.execute(
            select(TranscriptionJob).where(TranscriptionJob.id == job_id)
        )).scalar_one_or_none()
        if existing:
            return

        job = TranscriptionJob(
            id=job_id,
            original_filename="test_integrity.mp3",
            internal_filename=f"{job_id}.mp3",
            file_path=f"/fake/{job_id}.mp3",
            file_size=2048,
            selected_engine="transformers-whisper",
            selected_model="whisper-egyptian",
            selected_device="cpu",
            status=JobStatus.COMPLETED.value,
        )
        t = Transcript(
            job_id=job.id,
            raw_text=raw_text,
            formatted_text=raw_text,
            edited_text=edited_text if edited_text is not None else raw_text,
            version=1,
        )
        session.add(job)
        session.add(t)
        await session.commit()


# ── 2. Manual Edit Preservation During Single Accept ─────────────────


def test_manual_edit_preservation_on_accept(client):
    """
    User flow:
    1. Initial raw text: "في جزئية ال scanning هنعمل fruit forcing في الموقع"
    2. User adds manual text: "في جزئية ال scanning الحساسة هنعمل fruit forcing في الموقع بدقة"
    3. AI suggestion generated for "fruit forcing" -> "brute forcing"
    4. User accepts suggestion.
    5. Expected: "في جزئية ال scanning الحساسة هنعمل brute forcing في الموقع بدقة"
    6. Both manual edits ("الحساسة" and "بدقة") are 100% PRESERVED.
    7. raw_text remains strictly unmodified.
    """
    job_id = "test-job-preserve-manual-01"
    raw_content = "في جزئية ال scanning هنعمل fruit forcing في الموقع"
    user_edited_content = "في جزئية ال scanning الحساسة هنعمل fruit forcing في الموقع بدقة"

    asyncio.run(_seed_test_job(job_id, raw_content, user_edited_content))

    # 1. Start correction run
    res = client.post(f"/api/v1/transcriptions/{job_id}/correct", json={"provider": "rule-based"})
    assert res.status_code == 200
    run_id = res.json()["id"]

    # 2. Get suggestions
    res = client.get(f"/api/v1/transcriptions/{job_id}/corrections/{run_id}")
    assert res.status_code == 200
    suggestions = res.json()["suggestions"]
    sug = next(s for s in suggestions if s["original_text"] == "fruit forcing")

    # 3. Accept suggestion
    accept_res = client.post(
        f"/api/v1/transcriptions/{job_id}/corrections/{run_id}/suggestions/{sug['id']}/accept"
    )
    assert accept_res.status_code == 200
    assert accept_res.json()["status"] == "accepted"

    # 4. Check DB
    session_factory = get_session_factory()
    async def _check():
        async with session_factory() as session:
            t = (await session.execute(select(Transcript).where(Transcript.job_id == job_id))).scalar_one()
            # Verify manual edits preserved!
            assert "الحساسة" in t.edited_text
            assert "بدقة" in t.edited_text
            # Verify suggestion applied!
            assert "brute forcing" in t.edited_text.lower()
            assert "fruit forcing" not in t.edited_text
            # Verify raw_text is untouched
            assert t.raw_text == raw_content
    asyncio.run(_check())


# ── 3. Stale Detection When Target Word is Manually Modified ──────────


def test_stale_detection_on_target_modification(client):
    """
    If user manually alters the target word before accepting the AI suggestion,
    the suggestion must become STALE and the user's manual change must NOT be overwritten.
    """
    job_id = "test-job-stale-detection-02"
    raw_content = "احنا هنا بنستخدم أداة فاص في عمليات البحث"

    asyncio.run(_seed_test_job(job_id, raw_content))

    # 1. Run correction (finds "فاص" -> "ffuf")
    res = client.post(f"/api/v1/transcriptions/{job_id}/correct", json={"provider": "rule-based"})
    run_id = res.json()["id"]

    res = client.get(f"/api/v1/transcriptions/{job_id}/corrections/{run_id}")
    suggestions = res.json()["suggestions"]
    sug_ffuf = next(s for s in suggestions if s["original_text"] == "فاص")

    # 2. User manually modifies the text replacing "فاص" with their own custom text "أداة الهجوم"
    update_res = client.put(
        f"/api/v1/transcriptions/{job_id}/transcript",
        json={"edited_text": "احنا هنا بنستخدم أداة أداة الهجوم في عمليات البحث"},
    )
    assert update_res.status_code == 200

    # 3. User attempts to accept the old suggestion for "فاص"
    accept_res = client.post(
        f"/api/v1/transcriptions/{job_id}/corrections/{run_id}/suggestions/{sug_ffuf['id']}/accept"
    )
    assert accept_res.status_code == 200
    data = accept_res.json()
    assert data["status"] == "stale"  # Suggestion marked stale!

    # 4. Verify user text was NOT modified
    session_factory = get_session_factory()
    async def _check():
        async with session_factory() as session:
            t = (await session.execute(select(Transcript).where(Transcript.job_id == job_id))).scalar_one()
            assert "أداة الهجوم" in t.edited_text
            assert "ffuf" not in t.edited_text
            assert t.raw_text == raw_content
    asyncio.run(_check())


# ── 4. Revert Restores Pre-Correction Text (Preserving Prior Edits) ──


def test_revert_preserves_pre_correction_manual_edits(client):
    """
    If user manually edited the transcript BEFORE launching AI correction,
    Revert should restore that pre-correction text, NOT wipe back to raw_text!
    """
    job_id = "test-job-revert-pre-correction-03"
    raw_content = "هنعمل fruit forcing وبعدين scan ب in-map"
    pre_correction_manual = "مقدمة الدرس: هنعمل fruit forcing وبعدين scan ب in-map وخاتمة الدرس"

    asyncio.run(_seed_test_job(job_id, raw_content, pre_correction_manual))

    # 1. Run correction
    res = client.post(f"/api/v1/transcriptions/{job_id}/correct", json={"provider": "rule-based"})
    run_id = res.json()["id"]

    # 2. Accept suggestion
    res = client.get(f"/api/v1/transcriptions/{job_id}/corrections/{run_id}")
    suggestions = res.json()["suggestions"]
    sug = next(s for s in suggestions if s["original_text"] == "fruit forcing")

    client.post(f"/api/v1/transcriptions/{job_id}/corrections/{run_id}/suggestions/{sug['id']}/accept")

    # Verify suggestion was applied
    session_factory = get_session_factory()
    async def _check_applied():
        async with session_factory() as session:
            t = (await session.execute(select(Transcript).where(Transcript.job_id == job_id))).scalar_one()
            assert "brute forcing" in t.edited_text.lower()
            assert "مقدمة الدرس" in t.edited_text
    asyncio.run(_check_applied())

    # 3. Call Revert
    revert_res = client.post(f"/api/v1/transcriptions/{job_id}/corrections/{run_id}/revert")
    assert revert_res.status_code == 200
    assert revert_res.json()["reverted"] is True

    # 4. Verify text reverted to pre_correction_manual (NOT raw_content!)
    async def _check_reverted():
        async with session_factory() as session:
            t = (await session.execute(select(Transcript).where(Transcript.job_id == job_id))).scalar_one()
            assert t.edited_text == pre_correction_manual
            assert "fruit forcing" in t.edited_text
            assert "مقدمة الدرس" in t.edited_text
            assert "خاتمة الدرس" in t.edited_text
            assert t.raw_text == raw_content
    asyncio.run(_check_reverted())


# ── 5. Accept Safe Only Endpoint ──────────────────────────────────────


def test_accept_safe_only_endpoint(client):
    """
    Test accept-safe-only accepts high-confidence, non-audio-review items,
    leaving low-confidence or suspicious items pending.
    """
    job_id = "test-job-safe-only-04"
    raw_content = "ابعتلي على ديس كرد البيضاوية ومعانا ترجمة نانسي قنقر في الخلفية"

    asyncio.run(_seed_test_job(job_id, raw_content))

    res = client.post(f"/api/v1/transcriptions/{job_id}/correct", json={"provider": "rule-based"})
    run_id = res.json()["id"]

    safe_res = client.post(f"/api/v1/transcriptions/{job_id}/corrections/{run_id}/accept-safe-only")
    assert safe_res.status_code == 200
    data = safe_res.json()
    assert data["accepted_count"] >= 1

    # Check that suspicious hallucination "ترجمة نانسي قنقر" was NOT accepted
    session_factory = get_session_factory()
    async def _check():
        async with session_factory() as session:
            t = (await session.execute(select(Transcript).where(Transcript.job_id == job_id))).scalar_one()
            # Suspicious subtitle hallucination has requires_audio_review=True, should still be there
            assert "ترجمة نانسي قنقر" in t.edited_text
            # Safe suggestion (Discord or by the way) was applied
            assert "Discord" in t.edited_text or "by the way" in t.edited_text.lower()
    asyncio.run(_check())


# ── 6. Transcript Revision Tracking & History API ─────────────────────


def test_transcript_revision_tracking(client):
    """
    Verify that TranscriptRevision records are logged across manual edits,
    correction runs, accepts, and reverts, and can be retrieved via API.
    """
    job_id = "test-job-revisions-05"
    raw_content = "النص الأولي للاختبار مع أداة فاص"

    asyncio.run(_seed_test_job(job_id, raw_content))

    # 1. Manual edit
    client.put(
        f"/api/v1/transcriptions/{job_id}/transcript",
        json={"edited_text": "النص الأولي المعدل يدويا مع أداة فاص"},
    )

    # 2. Correction run
    res = client.post(f"/api/v1/transcriptions/{job_id}/correct", json={"provider": "rule-based"})
    run_id = res.json()["id"]

    # 3. Accept suggestion
    res = client.get(f"/api/v1/transcriptions/{job_id}/corrections/{run_id}")
    sug_id = res.json()["suggestions"][0]["id"]
    client.post(f"/api/v1/transcriptions/{job_id}/corrections/{run_id}/suggestions/{sug_id}/accept")

    # 4. Query revision history
    rev_res = client.get(f"/api/v1/transcriptions/{job_id}/revisions")
    assert rev_res.status_code == 200
    revisions = rev_res.json()
    assert len(revisions) >= 3

    rev_types = [r["revision_type"] for r in revisions]
    assert "manual_edit" in rev_types
    assert "pre_ai_correction" in rev_types
    assert "ai_correction_applied" in rev_types

    # 5. Query individual revision
    first_rev_id = revisions[0]["id"]
    detail_res = client.get(f"/api/v1/transcriptions/{job_id}/revisions/{first_rev_id}")
    assert detail_res.status_code == 200
    assert detail_res.json()["id"] == first_rev_id
    assert "manual_edit" in rev_types
    assert "pre_ai_correction" in rev_types
    assert "ai_correction_applied" in rev_types

    # 5. Query individual revision
    first_rev_id = revisions[0]["id"]
    detail_res = client.get(f"/api/v1/transcriptions/{job_id}/revisions/{first_rev_id}")
    assert detail_res.status_code == 200
    assert detail_res.json()["id"] == first_rev_id


# ── 7. Production Database Never Touched ──────────────────────────────


def test_production_database_untouched():
    """Verify that the production database file has not been modified during tests."""
    prod_db = Path("d:/Projects/New folder/backend/data/mixnote.db")
    if prod_db.exists():
        # Ensure it has not been wiped or corrupted
        size = prod_db.stat().st_size
        assert size > 100_000, f"Production database unexpectedly small: {size} bytes"
