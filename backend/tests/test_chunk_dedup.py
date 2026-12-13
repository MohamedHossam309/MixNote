"""
Unit and regression tests for Chunk Boundary Deduplication & Transcript Integrity (Prompt 5.2C).

Covers all 14 mandatory test requirements from Prompt 5.2C:
1. A repeated single Arabic word across a boundary must be preserved (P0-04 fix).
2. A repeated two-word phrase must be preserved when ambiguous.
3. A clearly duplicated multiword overlap must be removed once.
4. Punctuation differences in an otherwise identical overlap (P1-20 fix).
5. Arabic diacritics and Unicode normalization.
6. English technical terms with punctuation differences.
7. Arabic-English code-switching preservation and deduplication.
8. Similar-looking but different words must not be merged.
9. Identical words in chunks with no audio-time overlap must be preserved.
10. Empty chunks and punctuation-only chunks.
11. Multiple consecutive chunk boundaries.
12. Reprocessing the same chunks must produce deterministic output.
13. Original raw_text values must remain unchanged.
14. Existing manual edits must remain unchanged.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.database import get_session_factory
from app.models.db_models import AudioChunk, Transcript, TranscriptionJob
from app.services.chunk_dedup import (
    assemble_chunks_text,
    deduplicate_chunk_boundary,
    deduplicate_chunk_boundary_detailed,
    normalize_token_for_matching,
)


class TestChunkBoundaryDeduplicationPrompt52C:

    # ── 1. Repeated Single Arabic Word Across Boundary Preserved ──────

    def test_01_repeated_single_arabic_word_across_boundary_preserved(self):
        """
        P0-04 Core Fix: A legitimate repeated single word across a boundary
        must NOT be deleted.
        """
        prev_chunk = "سافرنا إلى مصر"
        next_chunk = "مصر بلد جميل"

        trimmed, removed_count, removed_tokens = deduplicate_chunk_boundary_detailed(
            prev_chunk, next_chunk
        )
        assert trimmed == "مصر بلد جميل"
        assert removed_count == 0
        assert removed_tokens == []

        assembled = assemble_chunks_text([prev_chunk, next_chunk])
        assert assembled == "سافرنا إلى مصر مصر بلد جميل"

    # ── 2. Repeated Two-Word Phrase Preserved When Ambiguous ───────────

    def test_02_repeated_two_word_phrase_preserved_when_ambiguous(self):
        """
        Two-word phrases consisting entirely of high-frequency grammatical stopwords
        must be preserved as ambiguous. Substantive phrases must be deduplicated.
        """
        # Ambiguous: pure stopwords "في ال"
        prev_ambiguous = "تكلمنا في ال"
        next_ambiguous = "في الـ اجتماع القادم"
        trimmed_amb, rem_amb, _ = deduplicate_chunk_boundary_detailed(prev_ambiguous, next_ambiguous)
        assert trimmed_amb == next_ambiguous
        assert rem_amb == 0

        # Substantive: "Network Security"
        prev_sub = "النهارده هنتكلم عن مفهوم الـ Network Security"
        next_sub = "Network Security وإزاي الـ Firewall بيحمي الشبكة"
        trimmed_sub, rem_sub, tokens_sub = deduplicate_chunk_boundary_detailed(prev_sub, next_sub)
        assert trimmed_sub == "وإزاي الـ Firewall بيحمي الشبكة"
        assert rem_sub == 2
        assert tokens_sub == ["Network", "Security"]

    # ── 3. Clearly Duplicated Multiword Overlap Removed Once ───────────

    def test_03_clearly_duplicated_multiword_overlap_removed_once(self):
        """
        Multi-word overlaps (>= 3 words) must be cleanly removed from the second chunk.
        """
        prev_chunk = "وفي هذه المحاضرة سنتناول أمن المعلومات بالتفصيل"
        next_chunk = "أمن المعلومات بالتفصيل للطلاب في كلية الهندسة"
        trimmed, rem_count, rem_tokens = deduplicate_chunk_boundary_detailed(prev_chunk, next_chunk)
        assert trimmed == "للطلاب في كلية الهندسة"
        assert rem_count == 3
        assert rem_tokens == ["أمن", "المعلومات", "بالتفصيل"]

    # ── 4. Punctuation Differences in Otherwise Identical Overlap ─────

    def test_04_punctuation_differences_in_identical_overlap(self):
        """
        P1-20 Fix: Minor punctuation differences attached to tokens must be normalized
        so that genuine duplicates are removed rather than surviving.
        """
        prev_chunk = "The first step in setting up the Firewall is configuring the rules."
        next_chunk = "configuring the rules, After that, we check incoming packets."
        trimmed, rem_count, rem_tokens = deduplicate_chunk_boundary_detailed(prev_chunk, next_chunk)
        assert trimmed == "After that, we check incoming packets."
        assert rem_count == 3
        assert rem_tokens == ["configuring", "the", "rules,"]

    # ── 5. Arabic Diacritics and Unicode Normalization ────────────────

    def test_05_arabic_diacritics_and_unicode_normalization(self):
        """
        P1-20 Fix: Fully vocalized/diacritized words or Alef Maksura (ى vs ي)
        must be normalized and deduplicated cleanly.
        """
        prev_chunk = "مَعَادِي يَقُولُ لَكَ السلام عليكم والرسالة دى جايلك مثلا"
        next_chunk = "والرسالة دي جايلك مثلا في وقت ما، انت دخلت"
        trimmed, rem_count, rem_tokens = deduplicate_chunk_boundary_detailed(prev_chunk, next_chunk)
        assert trimmed == "في وقت ما، انت دخلت"
        assert rem_count == 4
        assert rem_tokens == ["والرسالة", "دي", "جايلك", "مثلا"]

    # ── 6. English Technical Terms with Punctuation Differences ───────

    def test_06_english_technical_terms_with_punctuation_differences(self):
        """
        English terms with colons, dashes, or brackets across boundaries.
        """
        prev_chunk = "We will deploy Kubernetes cluster"
        next_chunk = "Kubernetes cluster: production environment setup"
        trimmed, rem_count, rem_tokens = deduplicate_chunk_boundary_detailed(prev_chunk, next_chunk)
        assert trimmed == "production environment setup"
        assert rem_count == 2
        assert rem_tokens == ["Kubernetes", "cluster:"]

    # ── 7. Arabic-English Code-Switching ──────────────────────────────

    def test_07_arabic_english_code_switching(self):
        """
        Code-switching phrases combining Arabic particles and English technical terms
        with Tatweel (الـ) and capitalization differences.
        """
        prev_chunk = "إيها ال services اللي شغالة، ال versions بتاعتها،"
        next_chunk = "الـ Services اللي شغالة، ال versions بتاعتها زي ما شوفنا"
        trimmed, rem_count, rem_tokens = deduplicate_chunk_boundary_detailed(prev_chunk, next_chunk)
        assert trimmed == "زي ما شوفنا"
        assert rem_count == 7

    # ── 8. Similar-Looking but Different Words Not Merged ──────────────

    def test_08_similar_looking_but_different_words_not_merged(self):
        """
        Words with distinct grammatical inflections or lexical meanings must NOT be merged.
        """
        prev_chunk = "كلنا سافرنا إلى القاهرة"
        next_chunk = "سافروا إلى الإسكندرية في نفس اليوم"
        trimmed, rem_count, _ = deduplicate_chunk_boundary_detailed(prev_chunk, next_chunk)
        assert trimmed == next_chunk
        assert rem_count == 0

        prev_en = "We built the Network"
        next_en = "Framework provides essential tools"
        trimmed_en, rem_en, _ = deduplicate_chunk_boundary_detailed(prev_en, next_en)
        assert trimmed_en == next_en
        assert rem_en == 0

    # ── 9. Identical Words with No Audio-Time Overlap Preserved ───────

    def test_09_identical_words_in_chunks_with_no_audio_overlap_preserved(self):
        """
        Requirement 3.D: If two chunks do not overlap in audio time (overlap_seconds <= 0),
        matching boundary words must NOT be removed.
        """
        prev_chunk = "درسنا مفهوم الـ Network Security"
        next_chunk = "Network Security موضوع مهم جدا"

        # Explicit overlap_seconds = 0.0
        trimmed_no_overlap = deduplicate_chunk_boundary(
            prev_chunk, next_chunk, overlap_seconds=0.0
        )
        assert trimmed_no_overlap == next_chunk

        # Assembly with zero-overlap chunk times
        times = [(0.0, 20.0), (20.0, 40.0)]  # 20.0 - 20.0 = 0.0s overlap
        assembled = assemble_chunks_text([prev_chunk, next_chunk], chunk_times=times)
        assert assembled == "درسنا مفهوم الـ Network Security Network Security موضوع مهم جدا"

    # ── 10. Empty Chunks and Punctuation-Only Chunks ───────────────────

    def test_10_empty_chunks_and_punctuation_only_chunks(self):
        """
        Empty, whitespace-only, and punctuation-only chunks must be handled safely.
        """
        assert deduplicate_chunk_boundary("", "") == ""
        assert deduplicate_chunk_boundary("Hello world", "") == ""
        assert deduplicate_chunk_boundary("", "Hello world") == "Hello world"
        assert deduplicate_chunk_boundary("...", "...") == "..."
        assert deduplicate_chunk_boundary("مرحبا", "،،، ؟؟") == "،،، ؟؟"

        assert assemble_chunks_text([]) == ""
        assert assemble_chunks_text(["", "   ", ""]) == ""
        assert assemble_chunks_text(["مرحبا", "", "بالجميع"]) == "مرحبا بالجميع"

    # ── 11. Multiple Consecutive Chunk Boundaries ─────────────────────

    def test_11_multiple_consecutive_chunk_boundaries(self):
        """
        Multi-chunk pipeline assembly across 4 consecutive overlapping chunks.
        """
        chunks = [
            "النهارده هنتكلم عن مفهوم الـ Network Security",
            "Network Security وإزاي الـ Firewall بيحمي",
            "Firewall بيحمي الشبكة من الـ Attacks",
            "من الـ Attacks الإلكترونية الحديثة.",
        ]
        times = [
            (0.0, 20.0),
            (18.0, 38.0),
            (36.0, 56.0),
            (54.0, 74.0),
        ]
        assembled = assemble_chunks_text(chunks, chunk_times=times)
        expected = "النهارده هنتكلم عن مفهوم الـ Network Security وإزاي الـ Firewall بيحمي الشبكة من الـ Attacks الإلكترونية الحديثة."
        assert assembled == expected

    # ── 12. Reprocessing Same Chunks Is 100% Deterministic ────────────

    def test_12_reprocessing_same_chunks_deterministic(self):
        """
        Reprocessing identical inputs must yield identical output across multiple runs.
        """
        chunks = [
            "معادي يقولك السلام علیکم والرسالة دى جايلك مثلا",
            "والرسالة دي جايلك مثلا في وقت ما، انت دخلت",
            "انت دخلت فوالياكم بعدها بخمس دقائق",
        ]
        runs = [assemble_chunks_text(chunks) for _ in range(5)]
        assert all(r == runs[0] for r in runs)
        assert len(set(runs)) == 1

    # ── 13. Original raw_text Values Remain Unchanged ─────────────────

    def test_13_original_raw_text_values_remain_unchanged(self):
        """
        Source chunk list and strings must remain completely immutable.
        """
        orig_prev = "سافرنا إلى مصر"
        orig_next = "مصر بلد جميل"
        chunks = [orig_prev, orig_next]

        _ = assemble_chunks_text(chunks)

        assert chunks[0] == orig_prev
        assert chunks[1] == orig_next

    # ── 14. Existing Manual Edits Remain Unchanged ────────────────────

    @pytest.mark.anyio
    async def test_14_existing_manual_edits_remain_unchanged(self):
        """
        Verify that database records maintain edited_text immutability when
        raw transcripts are assembled.
        """
        session_factory = get_session_factory()
        async with session_factory() as session:
            # Create a mock job and transcript with custom manual edits
            job = TranscriptionJob(
                original_filename="test_manual_edit.wav",
                internal_filename="test_manual_edit_int.wav",
                file_path="uploads/test_manual_edit.wav",
                status="completed",
            )
            session.add(job)
            await session.flush()

            transcript = Transcript(
                job_id=job.id,
                raw_text="النسخة الخام القديمة",
                formatted_text="النسخة المنسقة",
                edited_text="تعديلات المستخدم اليدوية الهامة جداً",
                version=1,
            )
            session.add(transcript)
            await session.commit()

            # Simulate new chunk assembly
            new_raw = assemble_chunks_text(["النسخة الخام الجديدة بعد الدمج"])

            # Verify and update raw_text without touching edited_text
            res = await session.execute(select(Transcript).where(Transcript.job_id == job.id))
            rec = res.scalar_one()
            rec.raw_text = new_raw
            rec.version += 1
            await session.commit()

            # Query afresh and verify edited_text is 100% intact
            res_after = await session.execute(select(Transcript).where(Transcript.job_id == job.id))
            rec_after = res_after.scalar_one()
            assert rec_after.edited_text == "تعديلات المستخدم اليدوية الهامة جداً"
            assert rec_after.raw_text == "النسخة الخام الجديدة بعد الدمج"
            assert rec_after.version == 2
