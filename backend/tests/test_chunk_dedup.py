"""
Unit tests for chunk boundary deduplication.

Covers all test requirements from Prompt 02 Section 10:
- Repeated words at a chunk boundary
- Repeated phrases intentionally spoken twice
- Partial sentence overlap
- No overlap
- Very short chunks
- Empty transcription results
- Arabic-English code-switching term preservation across boundaries
"""

from __future__ import annotations

import pytest

from app.services.chunk_dedup import assemble_chunks_text, deduplicate_chunk_boundary


class TestChunkBoundaryDeduplication:

    def test_empty_transcription_results(self):
        """Test with empty strings or whitespace."""
        assert deduplicate_chunk_boundary("", "") == ""
        assert deduplicate_chunk_boundary("Hello world", "") == ""
        assert deduplicate_chunk_boundary("", "Hello world") == "Hello world"
        assert assemble_chunks_text([]) == ""
        assert assemble_chunks_text(["", "   ", ""]) == ""

    def test_no_overlap(self):
        """Test chunks that have distinct non-overlapping boundaries."""
        chunk1 = "النهارده هنتكلم عن مفهوم الـ Network Security"
        chunk2 = "وإزاي الـ Firewall بيحمي الشبكة"
        result = deduplicate_chunk_boundary(chunk1, chunk2)
        assert result == chunk2

    def test_single_word_boundary_overlap(self):
        """Test single duplicate word at chunk boundary."""
        chunk1 = "النهارده هنتكلم عن مفهوم الـ Network Security"
        chunk2 = "Security وإزاي الـ Firewall بيحمي الشبكة"
        result = deduplicate_chunk_boundary(chunk1, chunk2)
        assert result == "وإزاي الـ Firewall بيحمي الشبكة"

    def test_multi_word_phrase_overlap(self):
        """Test multi-word phrase overlap across chunks."""
        chunk1 = "النهارده هنتكلم عن مفهوم الـ Network Security"
        chunk2 = "Network Security وإزاي الـ Firewall بيحمي الشبكة من الـ Attacks"
        result = deduplicate_chunk_boundary(chunk1, chunk2)
        assert result == "وإزاي الـ Firewall بيحمي الشبكة من الـ Attacks"

    def test_arabic_term_overlap(self):
        """Test Arabic words overlapping at boundary."""
        chunk1 = "وفي هذه المحاضرة سنتناول أمن المعلومات"
        chunk2 = "أمن المعلومات بشكل مفصل للطلاب"
        result = deduplicate_chunk_boundary(chunk1, chunk2)
        assert result == "بشكل مفصل للطلاب"

    def test_intentional_speaker_repetition_preserved(self):
        """
        When speaker intentionally repeats a word consecutively (e.g. 'really really',
        'جداً جداً'), do not eliminate both.
        """
        chunk1 = "هذا الموضوع مهم"
        chunk2 = "جداً جداً في هندسة البرمجيات"
        result = deduplicate_chunk_boundary(chunk1, chunk2)
        # The repetition 'جداً جداً' is inside chunk 2 and must be preserved
        assert result == "جداً جداً في هندسة البرمجيات"

    def test_partial_sentence_overlap(self):
        """Test partial overlapping sentences."""
        chunk1 = "The first step in setting up the Firewall is configuring the rules."
        chunk2 = "configuring the rules. After that, we check incoming packets."
        result = deduplicate_chunk_boundary(chunk1, chunk2)
        assert result == "After that, we check incoming packets."

    def test_very_short_chunks(self):
        """Test single-word or very short chunks."""
        assert deduplicate_chunk_boundary("Security", "Security") == ""
        assert deduplicate_chunk_boundary("Security", "Testing") == "Testing"
        assert deduplicate_chunk_boundary("الـ Firewall", "الـ Firewall") == ""

    def test_assemble_chunks_pipeline(self):
        """Full pipeline assembly across multiple overlapping chunks."""
        chunks = [
            "النهارده هنتكلم عن مفهوم الـ Network",
            "Network Security وإزاي الـ Firewall",
            "Firewall بيحمي الـ Network من المخاطر.",
        ]
        assembled = assemble_chunks_text(chunks)
        expected = "النهارده هنتكلم عن مفهوم الـ Network Security وإزاي الـ Firewall بيحمي الـ Network من المخاطر."
        assert assembled == expected
