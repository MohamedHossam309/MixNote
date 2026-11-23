"""
Plain text (TXT) transcript exporter with strict UTF-8 encoding.
"""

from __future__ import annotations

import logging
from pathlib import Path

logger = logging.getLogger(__name__)


def export_to_txt(
    output_path: Path,
    title: str,
    text_content: str,
    metadata: dict | None = None,
) -> Path:
    """
    Export transcript as a clean UTF-8 text file.
    """
    output_path.parent.mkdir(parents=True, exist_ok=True)

    header_lines: list[str] = [
        f"MixNote Transcription – {title}",
        "=" * 60,
    ]

    if metadata:
        if "filename" in metadata:
            header_lines.append(f"Source: {metadata['filename']}")
        if "duration" in metadata:
            header_lines.append(f"Duration: {metadata['duration']}")
        if "engine" in metadata:
            header_lines.append(f"Engine: {metadata['engine']}")
        header_lines.append("-" * 60)

    header_lines.append("")
    full_body = "\n".join(header_lines) + text_content + "\n"

    output_path.write_text(full_body, encoding="utf-8")
    logger.info("Exported TXT transcript to %s", output_path)
    return output_path
