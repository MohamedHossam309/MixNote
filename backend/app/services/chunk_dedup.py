"""
Boundary deduplication service for overlapping audio chunks (Prompt 5.2C).

When audio chunks are transcribed with overlapping temporal windows (e.g. 20s chunk
with 2s overlap), speech in the overlap region is often transcribed in both
the suffix of chunk N and the prefix of chunk N+1.

This service identifies and removes only genuine duplicate text at the chunk
boundary while strictly preserving:
- P0-04: Legitimate single-word repetitions across boundaries (e.g. "سافرنا إلى مصر / مصر بلد جميل")
- Ambiguous two-word grammatical phrases (e.g. "في ال", "من ال")
- Speaker intentional repetitions (e.g. "جداً جداً", "really really")
- Words that legitimately appear in both chunks outside the overlap boundary
- Arabic-English code-switched terms across the junction
- Chunks with zero audio-time overlap
"""

from __future__ import annotations

import logging
import re
import unicodedata
from typing import Sequence

logger = logging.getLogger(__name__)

# Common grammatical functional words / particles that are ambiguous when matching as 2-word phrases
ARABIC_GRAMMATICAL_STOPWORDS = {
    "في", "من", "على", "الى", "الي", "عن", "مع", "حتى", "إلى", "إلي",
    "ان", "أن", "إن", "انها", "انه", "انهم", "كان", "كانت", "يكون",
    "هو", "هي", "هم", "هن", "انت", "أنت", "انا", "أنا", "نحن",
    "هذا", "هذه", "هؤلاء", "ذلك", "تلك", "ده", "دي", "دول",
    "الذي", "التي", "الذين", "اللي", "ال",
    "ما", "لا", "لم", "لن", "ليس", "مش", "غير",
    "او", "أو", "ثم", "بل", "لكن", "بس",
    "قد", "لقد", "سوف", "س",
    "يعني", "كدا", "كده", "برضه", "برضو", "كمان", "فقط",
}

ENGLISH_GRAMMATICAL_STOPWORDS = {
    "a", "an", "the", "in", "on", "at", "to", "for", "of", "with", "by", "from",
    "is", "are", "was", "were", "be", "been", "being",
    "have", "has", "had", "do", "does", "did",
    "and", "or", "but", "if", "so", "as", "than",
    "it", "its", "this", "that", "these", "those",
    "i", "you", "he", "she", "we", "they", "me", "him", "her", "us", "them",
    "my", "your", "his", "their", "our",
}

ALL_GRAMMATICAL_STOPWORDS = ARABIC_GRAMMATICAL_STOPWORDS | ENGLISH_GRAMMATICAL_STOPWORDS


def normalize_text_unicode(text: str) -> str:
    """Normalize unicode to NFC and strip zero-width and directional formatting marks."""
    if not text:
        return ""
    t = unicodedata.normalize("NFC", text)
    t = re.sub(r"[\u200B-\u200F\uFEFF\u00AD]", "", t)
    return t


def normalize_token_for_matching(token: str) -> str:
    """
    Conservative token normalization for chunk boundary overlap matching (Prompt 5.2C).
    
    Normalizes only characters and marks that represent identical phonemes or formatting
    artifacts while preserving distinct lexical roots.
    """
    t = normalize_text_unicode(token).strip().lower()
    # Strip tatweel / kashida (ـ)
    t = t.replace("\u0640", "")
    # Strip attached boundary punctuation
    t = re.sub(r"^[،,\.!\?؟؛:\(\)\[\]\"\'«»…—\-_]+|[،,\.!\?؟؛:\(\)\[\]\"\'«»…—\-_]+$", "", t)
    # Strip Arabic tashkeel / harakat and Quranic marks
    t = re.sub(r"[\u064B-\u065F\u0670]", "", t)
    # Normalize Alef variants (أ, إ, آ, ٱ -> ا)
    t = re.sub(r"[إأآٱا]", "ا", t)
    # Normalize Teh Marbuta (ة -> ه)
    t = re.sub(r"ة", "ه", t)
    # Normalize Alef Maksura (ى -> ي) for Egyptian / Modern Standard Arabic consistency
    t = re.sub(r"[ىي]", "ي", t)
    return t


def token_similarity(t1: str, t2: str) -> float:
    """
    Conservative similarity between two normalized word tokens.
    Requires phonological / lexical equivalence evidence without semantic blurring.
    """
    if t1 == t2:
        return 1.0
    if not t1 or not t2:
        return 0.0

    # Check leading Arabic conjunction prefix (waw or fa)
    if (t1.startswith(('و', 'ف')) and t1[1:] == t2) or (t2.startswith(('و', 'ف')) and t2[1:] == t1):
        return 0.90

    # Single-character edit distance for substantive words (len >= 4)
    if len(t1) >= 4 and len(t2) >= 4:
        if abs(len(t1) - len(t2)) <= 1:
            diffs = sum(c1 != c2 for c1, c2 in zip(t1, t2)) + abs(len(t1) - len(t2))
            if diffs <= 1:
                return 0.85

    return 0.0


def is_ambiguous_two_word_phrase(t1: str, t2: str) -> bool:
    """
    Check if a two-word overlap candidate is ambiguous.
    A phrase is ambiguous if both words are short grammatical stopwords/particles.
    """
    return (t1 in ALL_GRAMMATICAL_STOPWORDS) and (t2 in ALL_GRAMMATICAL_STOPWORDS)


def deduplicate_chunk_boundary_detailed(
    prev_text: str,
    next_text: str,
    max_overlap_words: int = 12,
    min_match_words: int = 2,
    overlap_seconds: float | None = None,
) -> tuple[str, int, list[str]]:
    """
    Detailed chunk boundary deduplication returning trimmed text, number of removed tokens,
    and the list of removed duplicate tokens.
    
    Guarantees:
    - If overlap_seconds is <= 0.0, zero tokens are removed (audio time boundary check).
    - Single matching words (min_match_words default = 2) are NEVER removed (P0-04 fix).
    - Ambiguous two-word stopword phrases are preserved.
    - Multi-word overlaps with minor spelling/punctuation differences are removed (P1-20 fix).
    """
    if not prev_text or not next_text:
        return next_text, 0, []

    # If audio timing is known and there is NO overlap between chunks, do not deduplicate!
    if overlap_seconds is not None and overlap_seconds <= 0.0:
        return next_text, 0, []

    prev_tokens = prev_text.strip().split()
    next_tokens = next_text.strip().split()

    if not prev_tokens or not next_tokens:
        return next_text, 0, []

    search_prev = prev_tokens[-max_overlap_words:]
    search_next = next_tokens[:max_overlap_words]

    norm_prev = [normalize_token_for_matching(w) for w in search_prev]
    norm_next = [normalize_token_for_matching(w) for w in search_next]

    # If either token list has no alphanumeric content, abort safely
    if not any(norm_prev) or not any(norm_next):
        return next_text, 0, []

    best_match_len = 0
    max_possible = min(len(norm_prev), len(norm_next))

    # Phase 1: Exact normalized suffix-to-prefix matches
    for match_len in range(max_possible, min_match_words - 1, -1):
        suffix = norm_prev[-match_len:]
        prefix = norm_next[:match_len]

        if suffix == prefix:
            # For 2-word matches, reject if ambiguous (consisting solely of common stopwords)
            if match_len == 2 and is_ambiguous_two_word_phrase(suffix[0], suffix[1]):
                continue
            best_match_len = match_len
            break

    # Phase 2: Conservative approximate / fuzzy match for multi-word sequences (>= 3 words)
    if best_match_len == 0 and max_possible >= 3:
        for match_len in range(max_possible, 2, -1):
            suffix = norm_prev[-match_len:]
            prefix = norm_next[:match_len]

            sims = [token_similarity(s, p) for s, p in zip(suffix, prefix)]
            exact_count = sum(s == 1.0 for s in sims)
            avg_sim = sum(sims) / match_len

            # Require high confidence: average similarity >= 0.88, at least 2 exact tokens,
            # and every token must have non-zero similarity
            if avg_sim >= 0.88 and exact_count >= 2 and all(s > 0 for s in sims):
                best_match_len = match_len
                break

    if best_match_len >= min_match_words:
        # Check intentional speaker repetition inside next chunk (e.g. "جداً جداً")
        if best_match_len == 1 and len(norm_next) > 1 and norm_next[0] == norm_next[1]:
            logger.debug("Preserving intentional repetition at boundary: %s", next_tokens[0])
            return next_text, 0, []

        removed_tokens = next_tokens[:best_match_len]
        trimmed_next_tokens = next_tokens[best_match_len:]
        logger.debug(
            "Removed boundary duplicate of %d words: '%s'",
            best_match_len,
            " ".join(removed_tokens),
        )
        return " ".join(trimmed_next_tokens), best_match_len, removed_tokens

    return next_text, 0, []


def deduplicate_chunk_boundary(
    prev_text: str,
    next_text: str,
    max_overlap_words: int = 12,
    min_match_words: int = 2,
    overlap_seconds: float | None = None,
) -> str:
    """
    Remove duplicate words from the beginning of `next_text` that match
    the ending words of `prev_text` due to audio chunk overlap.
    
    Default `min_match_words` is set to 2 to eliminate P0-04 single-word deletion defect.
    """
    trimmed, _, _ = deduplicate_chunk_boundary_detailed(
        prev_text=prev_text,
        next_text=next_text,
        max_overlap_words=max_overlap_words,
        min_match_words=min_match_words,
        overlap_seconds=overlap_seconds,
    )
    return trimmed


def assemble_chunks_text(
    chunk_texts: Sequence[str],
    max_overlap_words: int = 12,
    chunk_times: Sequence[tuple[float, float]] | None = None,
) -> str:
    """
    Sequentially assemble a list of raw chunk transcriptions into a coherent
    single transcript, removing boundary overlap duplicates between adjacent chunks.

    Args:
        chunk_texts: List of raw transcript strings in chronological chunk order.
        max_overlap_words: Maximum overlap boundary search window in words.
        chunk_times: Optional list of (start_time, end_time) tuples for each chunk.

    Returns:
        Full concatenated transcript text.
    """
    assembled_parts: list[str] = []

    for i, chunk_text in enumerate(chunk_texts):
        text = (chunk_text or "").strip()
        if not text:
            continue

        if not assembled_parts:
            assembled_parts.append(text)
        else:
            prev_text = assembled_parts[-1]
            overlap_s: float | None = None
            if chunk_times and i > 0 and i < len(chunk_times):
                prev_end = chunk_times[i - 1][1]
                next_start = chunk_times[i][0]
                overlap_s = max(0.0, prev_end - next_start)

            trimmed_next = deduplicate_chunk_boundary(
                prev_text=prev_text,
                next_text=text,
                max_overlap_words=max_overlap_words,
                overlap_seconds=overlap_s,
            )
            if trimmed_next:
                assembled_parts.append(trimmed_next)

    return " ".join(assembled_parts).strip()
