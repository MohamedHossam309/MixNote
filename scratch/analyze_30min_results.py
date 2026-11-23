"""
Detailed Analysis & Linguistic Audit of 30-Minute Real Lecture Benchmark.
Job ID: 35b5b3ab-5895-42ff-93aa-19350c23a839
"""

import sys
import json
import sqlite3
from pathlib import Path
from collections import Counter
from datetime import datetime

# Setup paths
backend_dir = Path("backend").resolve()
sys.path.insert(0, str(backend_dir))

from app.services.technical_glossary import TechnicalGlossaryService

JOB_ID = "35b5b3ab-5895-42ff-93aa-19350c23a839"
DB_PATH = Path("backend/data/mixnote.db")

def main():
    conn = sqlite3.connect(str(DB_PATH))
    cur = conn.cursor()

    # 1. Job metadata
    cur.execute(
        "SELECT id, original_filename, file_size, duration_seconds, status, started_at, completed_at, total_chunks, completed_chunks, failed_chunks, resource_profile FROM transcription_jobs WHERE id = ?",
        (JOB_ID,),
    )
    job_row = cur.fetchone()
    started_at = datetime.fromisoformat(job_row[5])
    completed_at = datetime.fromisoformat(job_row[6])
    wall_duration = (completed_at - started_at).total_seconds()
    audio_duration = job_row[3]
    rtf = round(wall_duration / audio_duration, 3)

    # 2. Chunks data
    cur.execute(
        "SELECT chunk_index, start_time, end_time, raw_text, status FROM audio_chunks WHERE job_id = ? ORDER BY chunk_index",
        (JOB_ID,),
    )
    chunk_rows = cur.fetchall()

    chunks_data = []
    suspicious_chunks = []
    total_words = 0
    all_words = []

    for c_idx, s_time, e_time, text, status in chunk_rows:
        dur = e_time - s_time
        words = text.split() if text else []
        total_words += len(words)
        all_words.extend(words)

        c_info = {
            "chunk_index": c_idx,
            "start_time": round(s_time, 3),
            "end_time": round(e_time, 3),
            "duration": round(dur, 3),
            "word_count": len(words),
            "text": text or "",
        }
        chunks_data.append(c_info)

        # Repetition & density checks
        if words:
            counts = Counter(words)
            top_w, top_c = counts.most_common(1)[0]
            ratio = top_c / len(words)
            if top_c >= 8 and ratio > 0.30:
                suspicious_chunks.append({
                    "chunk_index": c_idx,
                    "issue": f"Repetition loop: '{top_w}' repeated {top_c}x ({ratio*100:.1f}%)",
                    "text": text,
                })
            elif len(words) > max(90, int(dur * 5.5)):
                suspicious_chunks.append({
                    "chunk_index": c_idx,
                    "issue": f"Abnormal word density ({len(words)} words in {dur:.1f}s)",
                    "text": text,
                })

    # 3. Full transcript
    cur.execute("SELECT raw_text, formatted_text FROM transcripts WHERE job_id = ?", (JOB_ID,))
    raw_text, formatted_text = cur.fetchone()
    conn.close()

    # 4. Global word frequencies
    global_counts = Counter(all_words)
    top_15_words = global_counts.most_common(15)
    top_word_ratio = round((top_15_words[0][1] / len(all_words) * 100.0), 2) if all_words else 0.0

    # 5. Technical glossary analysis
    glossary = TechnicalGlossaryService()
    suggestions = glossary.find_suggestions(raw_text)

    # 6. Detailed chunk samplings
    # Beginning (Chunks 0-9)
    beg_samples = [c for c in chunks_data if c["chunk_index"] in (0, 1, 2, 8)]
    # Middle (Chunks 45-55)
    mid_samples = [c for c in chunks_data if c["chunk_index"] in (45, 48, 50, 52)]
    # End (Chunks 90-101)
    end_samples = [c for c in chunks_data if c["chunk_index"] in (92, 95, 98, 101)]
    # Overlap analysis between chunk 8 and 9
    overlap_sample = {
        "chunk_08": chunks_data[8],
        "chunk_09": chunks_data[9],
        "overlap_duration": round(chunks_data[8]["end_time"] - chunks_data[9]["start_time"], 3),
    }

    report = {
        "job_id": JOB_ID,
        "filename": job_row[1],
        "audio_duration_seconds": audio_duration,
        "wall_duration_seconds": round(wall_duration, 2),
        "overall_rtf": rtf,
        "resource_profile": job_row[10],
        "total_chunks": len(chunks_data),
        "completed_chunks": job_row[8],
        "failed_chunks": job_row[9],
        "total_words_generated": len(all_words),
        "raw_text_character_length": len(raw_text),
        "suspicious_chunks_count": len(suspicious_chunks),
        "suspicious_chunks": suspicious_chunks,
        "top_word_frequencies": top_15_words,
        "max_single_word_freq_percentage": top_word_ratio,
        "glossary_suggestions_count": len(suggestions),
        "glossary_suggestions_found": [(s.original, s.canonical, s.category) for s in suggestions],
        "beginning_samples": beg_samples,
        "middle_samples": mid_samples,
        "end_samples": end_samples,
        "overlap_sample": overlap_sample,
    }

    out_path = Path("backend/data/benchmark/benchmark_30min_final_report.json")
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Analysis saved to: {out_path}")
    print(f"Total Words: {len(all_words)}")
    print(f"Suspicious Chunks: {len(suspicious_chunks)}")
    print(f"Top Words: {top_15_words[:5]}")
    print(f"Glossary terms found: {len(suggestions)}")

if __name__ == "__main__":
    main()

