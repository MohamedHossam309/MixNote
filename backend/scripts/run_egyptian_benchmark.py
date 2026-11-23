"""
Comparative benchmark script: Faster-Whisper Base vs. Fine-Tuned Egyptian Whisper Large-v3 Turbo.
Runs real CPU inference on user audio 7f1f84c6-b11c-4938-b667-7f4bd19c5519.mp4 (75.84s).
"""

from __future__ import annotations

import json
import logging
import os
import sqlite3
import sys
import time
from pathlib import Path

# Add backend to sys.path
backend_dir = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(backend_dir))

import ctypes
from ctypes import wintypes

from app.engines.transformers_whisper_engine import TransformersWhisperEngine
from app.services.model_downloader import get_model_download_manager

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("benchmark")


def get_process_memory_mb() -> float:
    try:
        class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]
        pmc = PROCESS_MEMORY_COUNTERS()
        pmc.cb = ctypes.sizeof(PROCESS_MEMORY_COUNTERS)
        handle = ctypes.windll.kernel32.GetCurrentProcess()
        if ctypes.windll.psapi.GetProcessMemoryInfo(handle, ctypes.byref(pmc), pmc.cb):
            return pmc.WorkingSetSize / (1024 * 1024)
    except Exception:
        pass
    return 0.0


def get_faster_whisper_base_transcript(db_path: Path) -> dict | None:
    if not db_path.exists():
        return None
    try:
        conn = sqlite3.connect(str(db_path))
        cur = conn.cursor()
        # Find transcript for the user job or recording
        cur.execute(
            """
            SELECT j.id, j.status, j.selected_engine, j.selected_model, t.raw_text, t.formatted_text, t.total_segments, t.audio_duration_seconds
            FROM transcription_jobs j
            JOIN transcripts t ON j.id = t.job_id
            WHERE j.file_path LIKE '%7f1f84c6-b11c-4938-b667-7f4bd19c5519%'
            ORDER BY j.created_at DESC LIMIT 1
            """
        )
        row = cur.fetchone()
        conn.close()
        if row:
            return {
                "job_id": row[0],
                "status": row[1],
                "engine": row[2],
                "model": row[3],
                "raw_text": row[4],
                "formatted_text": row[5],
                "total_segments": row[6],
                "audio_duration_seconds": row[7],
            }
    except Exception as e:
        logger.warning("Could not query DB for faster-whisper transcript: %s", e)
    return None


def main():
    print("=" * 80)
    print("MIXNOTE ASR COMPARATIVE BENCHMARK")
    print("Faster-Whisper Base vs. Fine-Tuned Egyptian Whisper Large-v3 Turbo")
    print("=" * 80)

    downloader = get_model_download_manager()
    model_id = "mohammedaly22/whisper-large-v3-turbo-egyptian-code-switching"

    is_downloaded = downloader.is_model_downloaded(model_id)
    print(f"Model ID: {model_id}")
    print(f"Verified Locally Downloaded: {is_downloaded}")
    if not is_downloaded:
        print("ERROR: Model is not completely downloaded!")
        sys.exit(1)

    local_dir = downloader.get_model_local_dir(model_id)
    weights_path = local_dir / "model.safetensors"
    print(f"Local Weights Path: {weights_path}")
    print(f"Weights Size: {weights_path.stat().st_size / (1024*1024):.2f} MB")

    db_path = backend_dir / "data" / "mixnote.db"
    base_record = get_faster_whisper_base_transcript(db_path)
    if base_record:
        print(f"\n[Baseline] Faster-Whisper Base Recording Found (Job: {base_record['job_id']}):")
        print(f"  Duration: {base_record['audio_duration_seconds']}s")
        print(f"  Segments: {base_record['total_segments']}")
        print(f"  Transcript preview: {base_record['raw_text'][:200]}...")
    else:
        print("\n[Baseline] No previous Faster-Whisper DB record found.")

    # 1. Benchmark audio test
    bench_wav = backend_dir / "data" / "benchmark" / "bench_sample.wav"
    user_audio = backend_dir / "data" / "uploads" / "7f1f84c6-b11c-4938-b667-7f4bd19c5519.mp4"

    engine = TransformersWhisperEngine()

    print("\n" + "-" * 60)
    print("1. Loading Transformers Whisper Engine on CPU (FP32)...")
    print("-" * 60)
    mem_before = get_process_memory_mb()
    t0_load = time.time()
    engine.load(model_id=model_id, device="cpu", precision="float32")
    t_load = time.time() - t0_load
    mem_after = get_process_memory_mb()
    mem_load_delta = mem_after - mem_before

    print(f"Model Loaded Successfully!")
    print(f"Load Time: {t_load:.2f} seconds")
    print(f"Memory Footprint Delta: {mem_load_delta:.2f} MB (Current RSS: {mem_after:.2f} MB)")

    # Test bench_sample.wav if exists
    if bench_wav.exists():
        print("\n" + "-" * 60)
        print(f"2. Running sanity check on bench_sample.wav...")
        print("-" * 60)
        t0_bench = time.time()
        bench_segs = engine.transcribe(bench_wav)
        t_bench = time.time() - t0_bench
        print(f"Sanity Inference Duration: {t_bench:.2f}s")
        for s in bench_segs:
            print(f"  [{s.start_time:.2f}s -> {s.end_time:.2f}s] {s.text}")

    # 2. Benchmark user audio
    if not user_audio.exists():
        print(f"ERROR: User audio file not found at {user_audio}")
        sys.exit(1)

    print("\n" + "-" * 60)
    print(f"3. Running Real Inference on User Audio (75.84s MP4)...")
    print(f"Target: {user_audio}")
    print("-" * 60)

    t0_infer = time.time()
    segments = engine.transcribe(user_audio, language="arabic")
    t_infer = time.time() - t0_infer

    audio_dur = 75.84
    rtf = t_infer / audio_dur if audio_dur > 0 else 0.0
    speed_factor = audio_dur / t_infer if t_infer > 0 else 0.0

    print(f"\nInference Completed!")
    print(f"Audio Duration: {audio_dur:.2f} seconds")
    print(f"Inference Time: {t_infer:.2f} seconds")
    print(f"Real-Time Factor (RTF): {rtf:.3f}")
    print(f"Speed: {speed_factor:.2f}x real-time")
    print(f"Total Segments: {len(segments)}")

    full_egyptian_text = " ".join(s.text for s in segments)
    print("\n" + "=" * 80)
    print("FINE-TUNED EGYPTIAN WHISPER FULL TRANSCRIPT:")
    print("=" * 80)
    print(full_egyptian_text)

    print("\n" + "=" * 80)
    print("SEGMENT BREAKDOWN:")
    print("=" * 80)
    for idx, seg in enumerate(segments, 1):
        print(f"Segment {idx:02d} [{seg.start_time:6.2f}s -> {seg.end_time:6.2f}s]: {seg.text}")

    # Comparison
    print("\n" + "=" * 80)
    print("SIDE-BY-SIDE COMPARISON")
    print("=" * 80)
    base_text = base_record["raw_text"] if base_record else "N/A"
    print(f"[Faster-Whisper Base]:\n{base_text}\n")
    print(f"[Egyptian Whisper Large-v3 Turbo]:\n{full_egyptian_text}\n")

    results_data = {
        "audio_file": str(user_audio),
        "audio_duration_seconds": audio_dur,
        "model_id": model_id,
        "device": "cpu",
        "precision": "float32",
        "load_time_seconds": round(t_load, 2),
        "memory_rss_mb": round(mem_after, 2),
        "memory_delta_mb": round(mem_load_delta, 2),
        "inference_time_seconds": round(t_infer, 2),
        "rtf": round(rtf, 3),
        "speed_factor": round(speed_factor, 2),
        "total_segments": len(segments),
        "egyptian_whisper_transcript": full_egyptian_text,
        "faster_whisper_base_transcript": base_text,
        "segments": [
            {"start": s.start_time, "end": s.end_time, "text": s.text} for s in segments
        ],
    }

    out_json = backend_dir / "data" / "benchmark" / "egyptian_whisper_benchmark_results.json"
    out_json.parent.mkdir(parents=True, exist_ok=True)
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(results_data, f, ensure_ascii=False, indent=2)

    print(f"Benchmark results saved to: {out_json}")


if __name__ == "__main__":
    main()
