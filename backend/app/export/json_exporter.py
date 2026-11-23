"""
JSON exporter providing structured transcript and chunk metadata.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


def export_to_json(
    output_path: Path,
    job_data: dict[str, Any],
) -> Path:
    """
    Export full transcription data as structured JSON.
    """
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(job_data, f, ensure_ascii=False, indent=2, default=str)
    logger.info("Exported JSON transcript to %s", output_path)
    return output_path
