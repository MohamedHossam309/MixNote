"""
Language and script detection utilities.

Provides functions to detect whether text is Arabic, Latin,
or mixed, and to split text into bidi (bidirectional) runs
for proper RTL/LTR rendering.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass


@dataclass
class TextRun:
    """A contiguous run of text with a consistent script direction."""
    script: str  # "arabic", "latin", "neutral"
    text: str
    direction: str  # "rtl" or "ltr"


def detect_primary_script(text: str) -> str:
    """
    Detect the dominant script in a text string.

    Returns "arabic", "latin", or "mixed".
    """
    arabic_count = 0
    latin_count = 0

    for char in text:
        bidi = unicodedata.bidirectional(char)
        if bidi in ("AL", "AN"):
            arabic_count += 1
        elif bidi in ("L",):
            latin_count += 1

    total = arabic_count + latin_count
    if total == 0:
        return "neutral"
    if arabic_count > 0 and latin_count > 0:
        return "mixed"
    if arabic_count > latin_count:
        return "arabic"
    return "latin"


def split_into_bidi_runs(text: str) -> list[TextRun]:
    """
    Split text into bidirectional runs.

    Each run contains text of a single script direction (RTL for Arabic,
    LTR for Latin). Neutral characters (spaces, punctuation, digits)
    are attached to the surrounding script context.

    Example:
        "النهارده هنتكلم عن Network Security وإزاي"
        →  [TextRun(arabic, "النهارده هنتكلم عن ", rtl),
            TextRun(latin, "Network Security ", ltr),
            TextRun(arabic, "وإزاي", rtl)]
    """
    if not text:
        return []

    runs: list[TextRun] = []
    current_script: str | None = None
    current_chars: list[str] = []

    def _flush():
        nonlocal current_chars, current_script
        if current_chars:
            joined = "".join(current_chars)
            direction = "rtl" if current_script == "arabic" else "ltr"
            runs.append(TextRun(
                script=current_script or "neutral",
                text=joined,
                direction=direction,
            ))
            current_chars = []

    for char in text:
        bidi = unicodedata.bidirectional(char)

        if bidi in ("AL", "AN"):
            script = "arabic"
        elif bidi == "L":
            script = "latin"
        else:
            # Neutral character: accumulate with current script
            current_chars.append(char)
            continue

        if script != current_script and current_script is not None:
            _flush()

        current_script = script
        current_chars.append(char)

    _flush()

    return runs


def is_arabic_text(text: str) -> bool:
    """Check if text is predominantly Arabic."""
    return detect_primary_script(text) == "arabic"


def is_mixed_text(text: str) -> bool:
    """Check if text contains both Arabic and Latin characters."""
    return detect_primary_script(text) == "mixed"


def detect_paragraph_direction(text: str) -> str:
    """
    Detect the base direction for a paragraph.

    Returns "rtl" if the first strong character is Arabic,
    "ltr" otherwise. This follows the Unicode Bidi Algorithm's
    "first strong" heuristic.
    """
    for char in text:
        bidi = unicodedata.bidirectional(char)
        if bidi in ("AL", "AN"):
            return "rtl"
        elif bidi == "L":
            return "ltr"
    return "rtl"  # Default to RTL for this application


# Pre-compiled patterns for common Arabic punctuation normalization
_ARABIC_COMMA = "،"
_ARABIC_SEMICOLON = "؛"
_ARABIC_QUESTION = "؟"

_LATIN_PUNCTUATION_IN_ARABIC = re.compile(
    r'(?<=[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF])\s*([,;?])\s*(?=[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF])'
)


def normalize_arabic_punctuation(text: str) -> str:
    """
    Replace Latin punctuation with Arabic equivalents
    when surrounded by Arabic text.
    """
    def _replace_punct(match: re.Match) -> str:
        punct = match.group(1)
        if punct == ",":
            return f" {_ARABIC_COMMA} "
        elif punct == ";":
            return f" {_ARABIC_SEMICOLON} "
        elif punct == "?":
            return f" {_ARABIC_QUESTION} "
        return match.group(0)

    return _LATIN_PUNCTUATION_IN_ARABIC.sub(_replace_punct, text)
