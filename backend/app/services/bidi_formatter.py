"""
Bidirectional text formatting and run splitting for mixed Arabic-English speech.

Handles:
- Accurate identification of Arabic vs Latin/English runs
- Preserving code-switching sequence without flipping word order
- Generating structured runs for DOCX export with correct w:rtl flags
- Generating HTML markup with dir="ltr" / dir="rtl" spans
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass
from typing import Literal

from app.utils.language_utils import (
    detect_paragraph_direction,
    detect_primary_script,
    is_arabic_text,
    split_into_bidi_runs,
)


@dataclass
class BidiRun:
    """A contiguous segment of text with a specific script direction."""
    text: str
    direction: Literal["rtl", "ltr", "neutral"]
    is_arabic: bool


def parse_bidi_runs(text: str) -> list[BidiRun]:
    """
    Parse a sentence or paragraph into a sequence of BidiRun objects.
    Maintains the exact original character sequence.
    """
    raw_runs = split_into_bidi_runs(text)
    runs: list[BidiRun] = []

    for r in raw_runs:
        if not r.text:
            continue
        if r.script == "arabic":
            runs.append(BidiRun(text=r.text, direction="rtl", is_arabic=True))
        elif r.script == "latin":
            runs.append(BidiRun(text=r.text, direction="ltr", is_arabic=False))
        else:
            runs.append(BidiRun(text=r.text, direction="neutral", is_arabic=False))

    return runs


def format_for_html(text: str) -> str:
    """
    Format mixed Arabic-English text for display in the web frontend.
    Wraps English/Latin runs in `<span dir="ltr" class="en-term">...</span>`
    with outer whitespace and trailing punctuation cleanly outside the span.
    """
    paragraphs = text.split("\n\n")
    html_paragraphs: list[str] = []

    for para in paragraphs:
        if not para.strip():
            continue

        primary_dir = detect_paragraph_direction(para)
        runs = parse_bidi_runs(para)
        formatted_runs: list[str] = []

        for r in runs:
            if r.direction == "ltr":
                stripped = r.text.strip()
                leading = r.text[:len(r.text) - len(r.text.lstrip())]
                trailing = r.text[len(r.text.rstrip()):]

                # Also detach trailing neutral punctuation (. , ! ?) from the LTR span
                clean_term = stripped.rstrip(".,!?;:؟،")
                trailing_punct = stripped[len(clean_term):]

                escaped_term = html.escape(clean_term)
                escaped_punct = html.escape(trailing_punct)
                formatted_runs.append(f'{leading}<span dir="ltr" class="en-term">{escaped_term}</span>{escaped_punct}{trailing}')
            else:
                formatted_runs.append(html.escape(r.text))

        joined_para = "".join(formatted_runs)
        html_paragraphs.append(f'<p dir="{primary_dir}">{joined_para}</p>')

    return "\n".join(html_paragraphs)


def prepare_runs_for_docx(paragraph_text: str) -> list[tuple[str, bool]]:
    """
    Prepare runs for python-docx with precise OpenXML bidirectional handling.

    Returns a list of tuples: `(run_text, is_rtl)`.
    - If `is_rtl` is True, python-docx will assign `<w:rPr><w:rtl w:val="1"/></w:rPr>`.
    - If `is_rtl` is False, python-docx will assign `<w:rPr><w:rtl w:val="0"/></w:rPr>`.

    Crucial fix for BUG-005:
    In an RTL paragraph, neutral sentence punctuation (e.g. '.', '،', '!') or brackets
    attached to the boundary of an English technical term must NOT be locked inside
    w:rtl val="0". Emitting punctuation with the paragraph's native RTL property ensures
    that Microsoft Word renders trailing periods and clause commas at the correct visual
    positions rather than flipped.
    """
    if not paragraph_text:
        return []

    is_para_rtl = detect_paragraph_direction(paragraph_text) == "rtl"
    raw_runs = parse_bidi_runs(paragraph_text)
    docx_runs: list[tuple[str, bool]] = []

    trailing_punct_re = re.compile(r"^(.*?)([\s\.,!?;:؟،\)\]}\"\']+)$")
    leading_punct_re = re.compile(r"^([(\[{\"\']+\s*)(.*)$")

    for r in raw_runs:
        if not r.text:
            continue
        if r.direction == "ltr":
            txt = r.text
            leading_punct = ""
            trailing_punct = ""

            m_lead = leading_punct_re.match(txt)
            if m_lead:
                leading_punct, txt = m_lead.group(1), m_lead.group(2)

            m_trail = trailing_punct_re.match(txt)
            if m_trail:
                txt, trailing_punct = m_trail.group(1), m_trail.group(2)

            if leading_punct:
                docx_runs.append((leading_punct, is_para_rtl))
            if txt:
                docx_runs.append((txt, False))
            if trailing_punct:
                docx_runs.append((trailing_punct, is_para_rtl))
        elif r.direction == "rtl":
            docx_runs.append((r.text, True))
        else:
            docx_runs.append((r.text, is_para_rtl))

    # Coalesce adjacent runs with identical is_rtl flags to prevent fragmentation
    coalesced: list[tuple[str, bool]] = []
    for run_text, flag in docx_runs:
        if not run_text:
            continue
        if coalesced and coalesced[-1][1] == flag:
            coalesced[-1] = (coalesced[-1][0] + run_text, flag)
        else:
            coalesced.append((run_text, flag))

    return coalesced
