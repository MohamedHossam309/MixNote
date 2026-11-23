"""
Boundary deduplication service for overlapping audio chunks.

When audio chunks are transcribed with overlapping temporal windows (e.g. 20s chunk
with 2s overlap), the speech in the overlap region is often transcribed in both
the suffix of chunk N and the prefix of chunk N+1.

This service identifies and removes only genuine duplicate text at the chunk
boundary while preserving:
- Speaker intentional repetitions (e.g. "جداً جداً", "really really")
- Words that legitimately appear in both chunks outside the overlap boundary
- Arabic-English code-switched terms across the junction
"""

from __future__ import annotations

import logging
import re
from typing import Sequence

logger = logging.getLogger(__name__)


def normalize_token_for_matching(token: str) -> str:
    """Normalize a word token for boundary matching comparison."""
    t = token.strip().lower()
    # Strip common punctuation attached to words
    t = re.sub(r"^[،,\.!\?؟؛:\(\)\[\]\"\'«»]+|[،,\.!\?؟؛:\(\)\[\]\"\'«»]+$", "", t)
    # Normalize Arabic alef and teh marbuta for robust comparison
    t = re.sub(r"[إأآا]", "ا", t)
    t = re.sub(r"ة", "ه", t)
    t = re.sub(r"[\u064B-\u065F\u0670]", "", t)  # Tashkeel
    return t


def deduplicate_chunk_boundary(
    prev_text: str,
    next_text: str,
    max_overlap_words: int = 12,
    min_match_words: int = 1,
) -> str:
    """
    Remove duplicate words from the beginning of `next_text` that match
    the ending words of `prev_text` due to audio chunk overlap.

    Args:
        prev_text: Transcript of chunk N.
        next_text: Transcript of chunk N+1.
        max_overlap_words: Maximum window size (in words) to inspect at the boundary.
        min_match_words: Minimum match length (in words) to trigger deduplication.

    Returns:
        The trimmed `next_text` with the boundary duplicate removed.
    """
    if not prev_text or not next_text:
        return next_text

    prev_tokens = prev_text.strip().split()
    next_tokens = next_text.strip().split()

    if not prev_tokens or not next_tokens:
        return next_text

    # Restrict search to boundary windows
    search_prev = prev_tokens[-max_overlap_words:]
    search_next = next_tokens[:max_overlap_words]

    norm_prev = [normalize_token_for_matching(w) for w in search_prev]
    norm_next = [normalize_token_for_matching(w) for w in search_next]

    # Find the longest suffix of norm_prev that matches a prefix of norm_next
    best_match_len = 0

    max_possible = min(len(norm_prev), len(norm_next))
    for match_len in range(max_possible, min_match_words - 1, -1):
        suffix = norm_prev[-match_len:]
        prefix = norm_next[:match_len]

        if suffix == prefix:
            best_match_len = match_len
            break

    if best_match_len >= min_match_words:
        # Check if this might be an intentional repeated word within natural speech
        # (e.g. if the speaker said "Network Network" inside chunk 2, but chunk 1 also ended in "Network")
        # If chunk 2 has multiple identical consecutive words right at start, only trim one
        if best_match_len == 1 and len(norm_next) > 1 and norm_next[0] == norm_next[1]:
            logger.debug("Preserving intentional repetition at boundary: %s", next_tokens[0])
            return next_text

        trimmed_next_tokens = next_tokens[best_match_len:]
        logger.debug(
            "Removed boundary duplicate of %d words: '%s'",
            best_match_len,
            " ".join(next_tokens[:best_match_len]),
        )
        return " ".join(trimmed_next_tokens)

    return next_text


def assemble_chunks_text(
    chunk_texts: Sequence[str],
    max_overlap_words: int = 12,
) -> str:
    """
    Sequentially assemble a list of raw chunk transcriptions into a coherent
    single transcript, removing boundary overlap duplicates between adjacent chunks.

    Args:
        chunk_texts: List of raw transcript strings in chronological chunk order.
        max_overlap_words: Maximum overlap boundary search window in words.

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
            trimmed_next = deduplicate_chunk_boundary(
                prev_text=prev_text,
                next_text=text,
                max_overlap_words=max_overlap_words,
            )
            if trimmed_next:
                assembled_parts.append(trimmed_next)

    return " ".join(assembled_parts).strip()
