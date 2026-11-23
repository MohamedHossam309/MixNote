"""
Deterministic text formatting service for transcripts.

Supports two distinct modes:
1. Verbatim Mode: Preserves exact spoken words, repetitions, and terminology without alteration.
2. Clean Formatting Mode: Deterministically adjusts punctuation, spaces, numbers, and paragraph breaks
   without rewriting, deleting spoken content, translating, or hallucinating.
"""

from __future__ import annotations

import logging
import re

logger = logging.getLogger(__name__)


def format_verbatim(raw_text: str) -> str:
    """
    Verbatim Mode:
    Preserves exact spoken content as received from the ASR engine,
    normalizing only erratic multi-spaces and trailing whitespace.
    """
    if not raw_text:
        return ""
    # Normalize multiple whitespace into single spaces while preserving line breaks
    lines = raw_text.splitlines()
    cleaned_lines = [" ".join(line.split()) for line in lines]
    return "\n".join([line for line in cleaned_lines if line])


def format_clean(raw_text: str, max_words_per_paragraph: int = 70) -> str:
    """
    Clean Formatting Mode:
    Applies deterministic presentation formatting to improve readability:
    - Normalizes spacing around punctuation (Arabic and English)
    - Fixes spacing between Arabic prefixes (e.g. 'الـ') and English terms
    - Breaks overly long uninterrupted speech into logical paragraphs
    - Does NOT delete words, rewrite sentences, or translate terms.
    """
    if not raw_text:
        return ""

    text = " ".join(raw_text.split())

    # 1. Punctuation spacing corrections:
    # Remove space before punctuation: "word , next" -> "word, next"
    text = re.sub(r"\s+([،,\.!\?؟؛:])", r"\1", text)
    # Ensure space after punctuation if followed by a word: "word,next" -> "word, next"
    text = re.sub(r"([،,\.!\?؟؛:])([^\s،,\.!\?؟؛:\d])", r"\1 \2", text)

    # 2. Fix code-switching prefix spacing:
    # Ensure consistent single space between Arabic prefix "الـ" and English technical terms:
    # "الـFirewall" or "ال ـ Firewall" or "الـ   Firewall" -> "الـ Firewall"
    text = re.sub(r"ال\s*ـ\s*([a-zA-Z])", r"الـ \1", text)
    text = re.sub(r"الـ\s+([a-zA-Z])", r"الـ \1", text)

    # 3. Fix parentheses spacing:
    text = re.sub(r"\(\s+", "(", text)
    text = re.sub(r"\s+\)", ")", text)

    # 4. Paragraph breaking based on sentence terminators (. ! ؟ ?)
    # If the text is a single giant continuous block (common in long lectures),
    # break after sentence-ending punctuation into readable paragraphs
    sentence_endings = re.compile(r"([\.\!؟\?]+)\s+")
    tokens = sentence_endings.split(text)

    paragraphs: list[str] = []
    current_para: list[str] = []
    current_word_count = 0

    i = 0
    while i < len(tokens):
        sentence_part = tokens[i].strip()
        terminator = tokens[i + 1].strip() if (i + 1) < len(tokens) else ""
        i += 2

        if not sentence_part:
            continue

        full_sentence = f"{sentence_part}{terminator}" if terminator else sentence_part
        sentence_words = len(full_sentence.split())

        current_para.append(full_sentence)
        current_word_count += sentence_words

        if current_word_count >= max_words_per_paragraph:
            paragraphs.append(" ".join(current_para))
            current_para = []
            current_word_count = 0

    if current_para:
        paragraphs.append(" ".join(current_para))

    if not paragraphs:
        paragraphs = [text]

    return "\n\n".join(paragraphs)


def format_transcript(raw_text: str, mode: str = "clean") -> str:
    """
    Format transcript according to requested presentation mode:
    'verbatim' or 'clean'.
    """
    if mode == "verbatim":
        return format_verbatim(raw_text)
    return format_clean(raw_text)
