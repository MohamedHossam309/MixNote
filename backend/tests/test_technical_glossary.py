"""
Automated Regression Tests for Technical Glossary Service & Endpoints (Prompt 4.6).

Verifies:
1. Boundary-aware token matching for English technical terms.
2. Casing and spelling canonicalization (OmniRoute, MCP Servers, Task Observer, Headroom).
3. Preservation of raw transcript (immutability).
4. Application of user-confirmed suggestions to edited_text.
5. FastAPI endpoints:
   - GET /api/v1/transcriptions/{job_id}/glossary/suggestions
   - POST /api/v1/transcriptions/{job_id}/glossary/apply
"""

import uuid
import pytest
from fastapi.testclient import TestClient

from app.database import get_session_factory
from app.main import app
from app.models.db_models import JobStatus, Transcript, TranscriptionJob
from app.services.technical_glossary import TechnicalGlossaryService


class TestTechnicalGlossary:
    """Test suite for Technical Glossary."""

    def test_01_find_suggestions_boundary_matching(self):
        """Verify boundary-aware token matching identifies technical misrecognitions."""
        sample_text = (
            "لا تفتح كلاود كود قبل ما تركب Omnirote وتضبط mcb servers وتفعل task ob server "
            "وتجرب head room وتثبت cloud code setup و sub agents و skills."
        )
        service = TechnicalGlossaryService()
        suggestions = service.find_suggestions(sample_text)

        found_canonicals = {s.canonical for s in suggestions}
        assert "OmniRoute" in found_canonicals
        assert "MCP Servers" in found_canonicals
        assert "Task Observer" in found_canonicals
        assert "Headroom" in found_canonicals
        assert "Cloud Code Setup" in found_canonicals
        assert "Subagents" in found_canonicals
        assert "Skills" in found_canonicals

    def test_02_apply_confirmed_corrections_immutability(self):
        """Verify applying corrections returns new string without mutating raw text."""
        raw_text = "استخدم Omnirote مع mcb servers للـ sub agents."
        service = TechnicalGlossaryService()
        suggestions = service.find_suggestions(raw_text)

        # Apply corrections
        corrected = service.apply_confirmed_corrections(raw_text, suggestions)

        # Verify raw_text is completely unchanged
        assert "Omnirote" in raw_text
        assert "mcb servers" in raw_text
        assert "sub agents" in raw_text

        # Verify corrected has canonical terms
        assert "OmniRoute" in corrected
        assert "MCP Servers" in corrected
        assert "Subagents" in corrected

    @pytest.mark.anyio
    async def test_03_glossary_api_endpoints(self):
        """Verify GET suggestions and POST apply endpoints through FastAPI TestClient."""
        client = TestClient(app)
        factory = get_session_factory()
        job_id = str(uuid.uuid4())
        raw_text = "جرب إضافة Omnirote لتشغيل mcb servers."

        async with factory() as session:
            job = TranscriptionJob(
                id=job_id,
                original_filename="test_glossary.mp4",
                internal_filename="test_glossary.mp4",
                file_path="mock://path",
                file_size=1024,
                status=JobStatus.COMPLETED.value,
            )
            session.add(job)
            transcript = Transcript(
                id=str(uuid.uuid4()),
                job_id=job_id,
                raw_text=raw_text,
                formatted_text=raw_text,
            )
            session.add(transcript)
            await session.commit()

        # 1. GET suggestions
        res_get = client.get(f"/api/v1/transcriptions/{job_id}/glossary/suggestions")
        assert res_get.status_code == 200
        data = res_get.json()
        assert data["suggestions_count"] >= 2
        canonicals = [s["canonical"] for s in data["suggestions"]]
        assert "OmniRoute" in canonicals
        assert "MCP Servers" in canonicals

        # 2. POST apply confirmed suggestions
        res_post = client.post(
            f"/api/v1/transcriptions/{job_id}/glossary/apply",
            json={"confirmed_suggestions": data["suggestions"]},
        )
        assert res_post.status_code == 200
        post_data = res_post.json()
        assert "OmniRoute" in post_data["corrected_text"]
        assert "MCP Servers" in post_data["corrected_text"]

        # 3. Verify in DB: raw_text remains untouched, edited_text has corrections
        async with factory() as session:
            t = await session.get(Transcript, transcript.id)
            assert t.raw_text == raw_text  # IMMUTABLE!
            assert "OmniRoute" in t.edited_text
            assert "MCP Servers" in t.edited_text
            assert t.version >= 2

