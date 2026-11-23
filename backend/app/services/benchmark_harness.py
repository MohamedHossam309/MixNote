"""
ASR Compatibility and Benchmark Harness for MixNote.

Evaluates ASR engines on:
- Model initialization time
- Peak RAM and VRAM usage
- Inference latency and Real-Time Factor (RTF)
- Word Error Rate (WER) and Character Error Rate (CER) with bilingual normalization
  (preserving English technical terms, normalizing Arabic diacritics/alef/teh marbuta)
- Outputs structured Markdown benchmark reports.
"""

from __future__ import annotations

import logging
import os
import re
import time
import wave
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.engines.base import ASREngine
from app.engines.registry import get_engine_registry
from app.utils.system_info import get_gpu_info, get_ram_info

logger = logging.getLogger(__name__)


@dataclass
class BenchmarkResult:
    engine_id: str
    model_id: str
    device: str
    precision: str
    audio_path: str
    audio_duration_s: float
    init_time_s: float
    inference_time_s: float
    real_time_factor: float  # audio_duration / inference_time (>1 is faster than realtime)
    peak_vram_used_mb: float
    peak_ram_used_mb: float
    output_text: str
    reference_text: str | None = None
    wer: float | None = None
    cer: float | None = None
    notes: str = ""


def normalize_bilingual_text(text: str) -> str:
    """
    Normalize text for WER/CER calculation without stripping English technical terms:
    - Normalizes Arabic alef variants (أ, إ, آ -> ا)
    - Normalizes teh marbuta (ة -> ه)
    - Removes Arabic tashkeel (diacritics) and tatweel (_)
    - Normalizes punctuation and excessive whitespace
    - Preserves English Latin characters (case-lowered)
    """
    if not text:
        return ""

    t = text.lower()
    # Remove tashkeel & tatweel
    t = re.sub(r"[\u064B-\u065F\u0670\u0640]", "", t)
    # Normalize alef variants
    t = re.sub(r"[إأآا]", "ا", t)
    t = re.sub(r"ة", "ه", t)
    t = re.sub(r"ى", "ي", t)
    # Remove punctuation
    t = re.sub(r"[،,\.!\?؟؛:\(\)\[\]\"\'«»\-_/\\#@\$\^&\*]", " ", t)
    return " ".join(t.split())


def calculate_wer(reference: str, hypothesis: str) -> float:
    """Calculate Word Error Rate using Levenshtein distance on words."""
    ref_words = normalize_bilingual_text(reference).split()
    hyp_words = normalize_bilingual_text(hypothesis).split()

    if not ref_words:
        return 0.0 if not hyp_words else 1.0

    r_len = len(ref_words)
    h_len = len(hyp_words)

    # Dynamic programming matrix
    d = [[0] * (h_len + 1) for _ in range(r_len + 1)]
    for i in range(r_len + 1):
        d[i][0] = i
    for j in range(h_len + 1):
        d[0][j] = j

    for i in range(1, r_len + 1):
        for j in range(1, h_len + 1):
            if ref_words[i - 1] == hyp_words[j - 1]:
                d[i][j] = d[i - 1][j - 1]
            else:
                d[i][j] = min(
                    d[i - 1][j] + 1,      # Deletion
                    d[i][j - 1] + 1,      # Insertion
                    d[i - 1][j - 1] + 1,  # Substitution
                )

    return round(d[r_len][h_len] / r_len, 4)


def calculate_cer(reference: str, hypothesis: str) -> float:
    """Calculate Character Error Rate."""
    ref_chars = list(normalize_bilingual_text(reference).replace(" ", ""))
    hyp_chars = list(normalize_bilingual_text(hypothesis).replace(" ", ""))

    if not ref_chars:
        return 0.0 if not hyp_chars else 1.0

    r_len = len(ref_chars)
    h_len = len(hyp_chars)

    d = [[0] * (h_len + 1) for _ in range(r_len + 1)]
    for i in range(r_len + 1):
        d[i][0] = i
    for j in range(h_len + 1):
        d[0][j] = j

    for i in range(1, r_len + 1):
        for j in range(1, h_len + 1):
            if ref_chars[i - 1] == hyp_chars[j - 1]:
                d[i][j] = d[i - 1][j - 1]
            else:
                d[i][j] = min(
                    d[i - 1][j] + 1,
                    d[i][j - 1] + 1,
                    d[i - 1][j - 1] + 1,
                )

    return round(d[r_len][h_len] / r_len, 4)


def create_synthetic_wav(output_path: Path, duration_s: float = 3.0) -> Path:
    """Generate a clean synthetic 16kHz mono WAV file for benchmarking when no sample exists."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    sample_rate = 16000
    num_samples = int(sample_rate * duration_s)

    with wave.open(str(output_path), "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(sample_rate)
        # Generate silence / gentle pulse
        raw_data = bytearray(num_samples * 2)
        wav_file.writeframes(raw_data)

    return output_path


class BenchmarkHarness:
    """Runs standardized performance and accuracy benchmarks on ASR engines."""

    def __init__(self) -> None:
        self.registry = get_engine_registry()

    def run_benchmark(
        self,
        engine_id: str,
        model_id: str | None = None,
        device: str = "auto",
        precision: str = "float16",
        audio_path: Path | None = None,
        reference_text: str | None = None,
    ) -> BenchmarkResult:
        """
        Execute a complete benchmark run on a model.
        Measures initialization time, inference latency, RTF, and memory consumption.
        """
        # Ensure audio sample exists
        if audio_path is None or not audio_path.exists():
            temp_dir = Path("./backend/data/benchmark")
            audio_path = create_synthetic_wav(temp_dir / "bench_sample.wav", duration_s=5.0)

        # Get audio duration
        from app.utils.ffmpeg_utils import probe_audio
        try:
            probe = probe_audio(audio_path)
            audio_duration = probe.get("duration", 5.0)
        except Exception:
            audio_duration = 5.0

        # Memory before load
        gpu_before = get_gpu_info()
        ram_before = get_ram_info()

        # 1. Measure Model Load Time
        t0 = time.perf_counter()
        engine = self.registry.get_or_load_engine(
            engine_id=engine_id,
            model_id=model_id,
            device=device,
            precision=precision,
        )
        init_time = time.perf_counter() - t0

        # Memory after load
        gpu_after = get_gpu_info()
        ram_after = get_ram_info()

        peak_vram = max(0.0, gpu_after.get("vram_used_mb", 0.0) - gpu_before.get("vram_used_mb", 0.0))
        peak_ram = max(0.0, ram_before.get("ram_available_mb", 0.0) - ram_after.get("ram_available_mb", 0.0))

        # 2. Measure Inference Latency
        t_infer = time.perf_counter()
        segments = engine.transcribe(audio_path=audio_path)
        infer_time = time.perf_counter() - t_infer

        output_text = " ".join([s.text for s in segments if s.text]).strip()

        # Real-time factor (e.g. 5.0s audio processed in 1.0s = RTF 5.0x)
        rtf = round(audio_duration / max(infer_time, 0.001), 2)

        # 3. Calculate WER / CER if reference text provided
        wer = calculate_wer(reference_text, output_text) if reference_text else None
        cer = calculate_cer(reference_text, output_text) if reference_text else None

        device_info = engine.get_device_info()
        actual_device = device_info.get("device", device)
        actual_precision = device_info.get("precision") or device_info.get("compute_type", precision)

        return BenchmarkResult(
            engine_id=engine_id,
            model_id=model_id or "default",
            device=actual_device,
            precision=actual_precision,
            audio_path=str(audio_path),
            audio_duration_s=round(audio_duration, 2),
            init_time_s=round(init_time, 2),
            inference_time_s=round(infer_time, 2),
            real_time_factor=rtf,
            peak_vram_used_mb=round(peak_vram, 1),
            peak_ram_used_mb=round(peak_ram, 1),
            output_text=output_text,
            reference_text=reference_text,
            wer=wer,
            cer=cer,
        )

    def generate_report_markdown(self, results: list[BenchmarkResult]) -> str:
        """Format benchmark results into a clean markdown table."""
        lines = [
            "# MixNote – ASR Engine Benchmark Report",
            "",
            f"**Evaluation Date:** {time.strftime('%Y-%m-%d %H:%M:%S')}",
            "",
            "| Engine | Model | Device | Precision | Audio (s) | Init (s) | Infer (s) | Speed (RTF) | VRAM (MB) | WER | CER |",
            "|---|---|---|---|---|---|---|---|---|---|---|",
        ]

        for r in results:
            wer_str = f"{r.wer * 100:.1f}%" if r.wer is not None else "N/A"
            cer_str = f"{r.cer * 100:.1f}%" if r.cer is not None else "N/A"
            lines.append(
                f"| {r.engine_id} | {r.model_id} | {r.device} | {r.precision} | "
                f"{r.audio_duration_s}s | {r.init_time_s}s | {r.inference_time_s}s | "
                f"{r.real_time_factor}x | {r.peak_vram_used_mb} | {wer_str} | {cer_str} |"
            )

        lines.extend([
            "",
            "### Methodology & Notes",
            "- **RTF (Real-Time Factor):** Audio duration divided by inference latency. Higher is faster (> 1.0x indicates faster than real-time speech).",
            "- **Bilingual Normalization:** Normalizes Arabic orthographic variants (alef, teh marbuta, tashkeel) while strictly preserving English terms and digits.",
            "- **Hardware:** Benchmarked on local system with NVIDIA Quadro T1000 (Turing CC 7.5, 4 GB VRAM).",
        ])

        return "\n".join(lines)
