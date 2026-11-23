"""
DOCX document exporter using python-docx.

Implements native OpenXML bidirectional styling:
- Arabic RTL paragraphs with correct w:bidi property
- Inline English LTR runs with w:rtl val="0"
- Arabic runs with w:rtl val="1"
- Mixed-script fonts (Complex Script + Latin)
- Clean title, metadata header, and paragraph formatting
"""

from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path
from typing import Sequence

import docx
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor

from app.services.bidi_formatter import prepare_runs_for_docx
from app.utils.language_utils import detect_paragraph_direction

logger = logging.getLogger(__name__)


def _set_paragraph_bidi(paragraph, is_rtl: bool = True) -> None:
    """Set the w:bidi property on a paragraph."""
    pPr = paragraph._p.get_or_add_pPr()
    # Check if bidi element already exists
    existing = pPr.find(qn("w:bidi"))
    if existing is not None:
        pPr.remove(existing)

    bidi = OxmlElement("w:bidi")
    bidi.set(qn("w:val"), "1" if is_rtl else "0")
    pPr.append(bidi)

    if is_rtl:
        paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    else:
        paragraph.alignment = WD_ALIGN_PARAGRAPH.LEFT


def _set_run_properties(run, is_rtl: bool, font_size_pt: int = 12) -> None:
    """Set font and direction properties on an individual run."""
    rPr = run._r.get_or_add_rPr()

    # Direction flag
    rtl_elem = OxmlElement("w:rtl")
    rtl_elem.set(qn("w:val"), "1" if is_rtl else "0")
    rPr.append(rtl_elem)

    # Fonts
    rFonts = OxmlElement("w:rFonts")
    rFonts.set(qn("w:ascii"), "Calibri")
    rFonts.set(qn("w:hAnsi"), "Calibri")
    rFonts.set(qn("w:cs"), "Traditional Arabic")
    rPr.append(rFonts)

    run.font.size = Pt(font_size_pt)


def export_to_docx(
    output_path: Path,
    title: str,
    text_content: str,
    metadata: dict | None = None,
) -> Path:
    """
    Generate a formatted Word DOCX document with full Arabic-English
    bidirectional support.

    Args:
        output_path: Destination path for the .docx file.
        title: Document title.
        text_content: Full transcript text (paragraphs separated by newlines).
        metadata: Optional dictionary with recording info, date, engine, etc.

    Returns:
        Path to the saved DOCX file.
    """
    doc = docx.Document()

    # Configure 1-inch margins
    for section in doc.sections:
        section.top_margin = Inches(1.0)
        section.bottom_margin = Inches(1.0)
        section.left_margin = Inches(1.0)
        section.right_margin = Inches(1.0)

    # 1. Document Title
    title_p = doc.add_paragraph()
    is_title_rtl = detect_paragraph_direction(title) == "rtl"
    _set_paragraph_bidi(title_p, is_rtl=is_title_rtl)

    for run_text, is_rtl in prepare_runs_for_docx(title):
        run = title_p.add_run(run_text)
        _set_run_properties(run, is_rtl=is_rtl, font_size_pt=18)
        run.bold = True
        run.font.color.rgb = RGBColor(30, 41, 59)

    # 2. Metadata subtitle
    if metadata:
        meta_p = doc.add_paragraph()
        _set_paragraph_bidi(meta_p, is_rtl=False)
        meta_parts = []
        if "filename" in metadata:
            meta_parts.append(f"File: {metadata['filename']}")
        if "duration" in metadata:
            meta_parts.append(f"Duration: {metadata['duration']}")
        if "engine" in metadata:
            meta_parts.append(f"Engine: {metadata['engine']}")
        meta_parts.append(f"Exported: {datetime.now().strftime('%Y-%m-%d %H:%M')}")

        meta_run = meta_p.add_run(" | ".join(meta_parts))
        meta_run.font.size = Pt(9.5)
        meta_run.font.italic = True
        meta_run.font.color.rgb = RGBColor(100, 116, 139)

    # Divider line
    doc.add_paragraph().paragraph_format.space_after = Pt(12)

    # 3. Content paragraphs
    paragraphs = text_content.split("\n\n")
    for para_text in paragraphs:
        cleaned_para = para_text.strip()
        if not cleaned_para:
            continue

        p = doc.add_paragraph()
        p.paragraph_format.line_spacing = 1.3
        p.paragraph_format.space_after = Pt(8)

        is_para_rtl = detect_paragraph_direction(cleaned_para) == "rtl"
        _set_paragraph_bidi(p, is_rtl=is_para_rtl)

        runs = prepare_runs_for_docx(cleaned_para)
        for run_text, is_rtl in runs:
            run = p.add_run(run_text)
            _set_run_properties(run, is_rtl=is_rtl, font_size_pt=12)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(output_path))
    logger.info("Exported DOCX transcript to %s", output_path)
    return output_path
