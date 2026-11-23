"""
Independent 30-Minute Real Lecture Benchmark Monitor & Telemetry Collector.
Target Job: 35b5b3ab-5895-42ff-93aa-19350c23a839
Audio: 30 minutes (1800.0s) extracted from authentic lecture 2026-10-23 15-07-54.mkv
Profile: Balanced (4 threads, CPU FP32)
Model: mohammedaly22/whisper-large-v3-turbo-egyptian-code-switching
"""

import sys
import time
import json
import sqlite3
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

JOB_ID = "35b5b3ab-5895-42ff-93aa-19350c23a839"
PAUSED_JOB_ID = "9f9dd355-8883-4cf9-827f-ba8c3dbab70f"
BASE_URL = "http://127.0.0.1:8000/api/v1"
DB_PATH = Path("backend/data/mixnote.db")

def api_post(endpoint: str) -> dict:
    url = f"{BASE_URL}/{endpoint}"
    req = urllib.request.Request(url, data=b"", method="POST")
    with urllib.request.urlopen(req, timeout=10) as resp:
        return json.loads(resp.read().decode("utf-8"))

def api_get(endpoint: str) -> dict:
    url = f"{BASE_URL}/{endpoint}"
    req = urllib.request.Request(url, method="GET")
    with urllib.request.urlopen(req, timeout=10) as resp:
        return json.loads(resp.read().decode("utf-8"))

def run_monitor():
    print("==================================================")
    print(" MixNote 30-Minute Real Lecture Benchmark")
    print(f" Job ID: {JOB_ID}")
    print(" Engine: transformers-whisper | Profile: Balanced")
    print("==================================================")

    # 1. Enqueue job
    print("\n[1/4] Enqueuing job in FastAPI backend...")
    res = api_post(f"transcriptions/{JOB_ID}/resume")
    print("Enqueue response:", res)

    t_start = time.time()
    last_completed = 0
    sys_cpu_samples = []
    proc_cpu_samples = []
    ram_samples = []
    chunk_metrics = []

    print("\n[2/4] Live Processing & Telemetry Collection...")
    
    while True:
        time.sleep(3)
        wall_elapsed = time.time() - t_start

        # Query system monitor
        try:
            mon = api_get("system/monitor")
            sys_cpu = mon.get("system_cpu_percent", 0.0)
            proc_cpu = mon.get("process_cpu_percent", 0.0)
            proc_ram = mon.get("process_ram_mb", 0.0)
            sys_cpu_samples.append(sys_cpu)
            proc_cpu_samples.append(proc_cpu)
            ram_samples.append(proc_ram)
        except Exception:
            pass

        # Query database for job progress
        conn = sqlite3.connect(str(DB_PATH))
        cur = conn.cursor()
        cur.execute(
            "SELECT status, current_stage, progress_percentage, completed_chunks, total_chunks, error_message FROM transcription_jobs WHERE id = ?",
            (JOB_ID,),
        )
        job_row = cur.fetchone()
        if not job_row:
            print("Error: Job not found in database!")
            break

        status, stage, progress, completed, total, err_msg = job_row

        # Check newly completed chunks
        if completed > last_completed:
            cur.execute(
                "SELECT chunk_index, start_time, end_time, raw_text, status FROM audio_chunks WHERE job_id = ? AND chunk_index >= ? AND chunk_index < ? ORDER BY chunk_index",
                (JOB_ID, last_completed, completed),
            )
            for c_idx, s_time, e_time, text, c_status in cur.fetchall():
                dur = e_time - s_time
                words = text.split() if text else []
                chunk_metrics.append({
                    "chunk_index": c_idx,
                    "start_time": s_time,
                    "end_time": e_time,
                    "duration": round(dur, 2),
                    "words_count": len(words),
                    "text": text or "",
                })
                snippet = text[:45] if text else "[EMPTY]"
                print(f"[{wall_elapsed:5.1f}s] Chunk {c_idx:03d}/{total:03d} ({dur:4.1f}s audio) [{s_time:6.1f}s -> {e_time:6.1f}s] -> {len(words):3d} words | '{snippet}...'")
            last_completed = completed

        conn.close()

        if status in ("completed", "failed", "cancelled"):
            print(f"\nJob reached terminal state: {status.upper()} (Stage: {stage})")
            if err_msg:
                print(f"Error message: {err_msg}")
            break

    total_proc_time = time.time() - t_start
    total_audio_s = 1800.0
    overall_rtf = round(total_proc_time / total_audio_s, 3)

    print("\n[3/4] Analyzing Completed 30-Minute Transcript...")

    # Fetch full transcript from DB
    conn = sqlite3.connect(str(DB_PATH))
    cur = conn.cursor()
    cur.execute("SELECT raw_text, formatted_text FROM transcripts WHERE job_id = ?", (JOB_ID,))
    trans_row = cur.fetchone()
    full_raw_text = trans_row[0] if trans_row and trans_row[0] else " ".join(c["text"] for c in chunk_metrics)
    conn.close()

    # Word frequency analysis
    all_words = full_raw_text.split()
    word_counts = {}
    for w in all_words:
        word_counts[w] = word_counts.get(w, 0) + 1
    top_words = sorted(word_counts.items(), key=lambda x: x[1], reverse=True)[:15]
    top_freq_pct = round((top_words[0][1] / len(all_words) * 100.0), 2) if all_words else 0.0

    # Suspicious chunk check
    suspicious_chunks = []
    for c in chunk_metrics:
        c_words = c["text"].split()
        if not c_words:
            continue
        c_counts = {}
        for cw in c_words:
            c_counts[cw] = c_counts.get(cw, 0) + 1
        top_w, top_c = max(c_counts.items(), key=lambda x: x[1])
        c_ratio = top_c / len(c_words)
        if top_c >= 8 and c_ratio > 0.30:
            suspicious_chunks.append({
                "chunk_index": c["chunk_index"],
                "reason": f"Top word '{top_w}' repeated {top_c}x ({c_ratio*100:.1f}%)",
            })
        elif len(c_words) > max(90, int(c["duration"] * 5.5)):
            suspicious_chunks.append({
                "chunk_index": c["chunk_index"],
                "reason": f"Abnormal word density ({len(c_words)} words in {c['duration']}s)",
            })

    # Glossary Analysis
    sys.path.insert(0, str(Path("backend").resolve()))
    from app.services.technical_glossary import TechnicalGlossaryService
    glossary = TechnicalGlossaryService()
    suggestions = glossary.find_suggestions(full_raw_text)

    # Compile Benchmark Report
    report = {
        "job_id": JOB_ID,
        "audio_source": "2026-10-23 15-07-54.mkv (Seconds 0 - 1800)",
        "audio_duration_seconds": total_audio_s,
        "total_processing_seconds": round(total_proc_time, 2),
        "overall_rtf": overall_rtf,
        "total_chunks": len(chunk_metrics),
        "completed_chunks": last_completed,
        "failed_chunks": 0 if status == "completed" else 1,
        "suspicious_chunks_count": len(suspicious_chunks),
        "suspicious_chunks": suspicious_chunks,
        "total_words": len(all_words),
        "top_word_frequencies": top_words,
        "max_single_word_freq_pct": top_freq_pct,
        "glossary_suggestions_count": len(suggestions),
        "glossary_samples": [(s.original, s.canonical) for s in suggestions[:15]],
        "avg_system_cpu_percent": round(sum(sys_cpu_samples) / len(sys_cpu_samples), 1) if sys_cpu_samples else 0.0,
        "avg_process_cpu_percent": round(sum(proc_cpu_samples) / len(proc_cpu_samples), 1) if proc_cpu_samples else 0.0,
        "peak_ram_mb": round(max(ram_samples), 2) if ram_samples else 0.0,
        "beginning_sample (0-5m)": " ".join(c["text"] for c in chunk_metrics[:10])[:300],
        "middle_sample (12-18m)": " ".join(c["text"] for c in chunk_metrics[40:55])[:300] if len(chunk_metrics) >= 55 else "",
        "end_sample (25-30m)": " ".join(c["text"] for c in chunk_metrics[-10:])[:300] if len(chunk_metrics) >= 10 else "",
    }

    out_file = Path("backend/data/benchmark/benchmark_30min_results.json")
    out_file.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nBenchmark report saved to: {out_file}")

    # 4. Resume previously paused user job
    print("\n[4/4] Resuming previously paused user job...")
    try:
        api_post(f"transcriptions/{PAUSED_JOB_ID}/resume")
        print(f"Resumed user job {PAUSED_JOB_ID} successfully!")
    except Exception as exc:
        print(f"Notice: Could not resume {PAUSED_JOB_ID}: {exc}")

    print("\n==================================================")
    print(" 30-MINUTE BENCHMARK COMPLETE")
    print(f" Total Audio: {total_audio_s:.1f}s | Proc Time: {total_proc_time:.1f}s | RTF: {overall_rtf:.3f}")
    print(f" Total Chunks: {len(chunk_metrics)} | Suspicious: {len(suspicious_chunks)} | Failed: {report['failed_chunks']}")
    print(f" Total Words: {len(all_words)} | Top Word: {top_words[0] if top_words else 'None'}")
    print(f" Peak RAM: {report['peak_ram_mb']} MB | Avg Sys CPU: {report['avg_system_cpu_percent']}% | Avg Proc CPU: {report['avg_process_cpu_percent']}%")
    print("==================================================")

if __name__ == "__main__":
    run_monitor()

