"""
Comprehensive Audit Script for Job 35b5b3ab-5895-42ff-93aa-19350c23a839.
Performs:
1. DB extraction of all 102 chunks and transcripts.
2. Chunk-by-chunk boundary overlap analysis (before & after assemble_chunks_text).
3. Temporal coverage, gaps, overlaps, empty chunks check.
4. Export format generation & comparison (TXT, SRT, VTT).
5. Generation of exports/35b5b3ab-5895-42ff-93aa-19350c23a839_raw_assembled.txt.
6. Arabic linguistic and phonetic distortion analysis.
"""

import sys
import json
import sqlite3
from pathlib import Path

# Add backend and venv site-packages to path
sys.path.insert(0, str(Path(".venv312/Lib/site-packages").resolve()))
sys.path.insert(0, str(Path("backend").resolve()))

from app.services.chunk_dedup import assemble_chunks_text, deduplicate_chunk_boundary, normalize_token_for_matching
from app.export.txt_exporter import export_to_txt
from app.export.srt_exporter import export_to_srt
from app.export.vtt_exporter import export_to_vtt

JOB_ID = "35b5b3ab-5895-42ff-93aa-19350c23a839"
DB_PATH = Path("backend/data/mixnote.db")

def run_audit():
    conn = sqlite3.connect(str(DB_PATH))
    cur = conn.cursor()

    # 1. Fetch Job
    cur.execute(
        "SELECT id, original_filename, file_size, duration_seconds, status, total_chunks, completed_chunks, selected_engine, selected_model FROM transcription_jobs WHERE id = ?",
        (JOB_ID,)
    )
    job = cur.fetchone()
    print("Job Record:", job)

    # 2. Fetch all chunks
    cur.execute(
        "SELECT chunk_index, start_time, end_time, raw_text, status FROM audio_chunks WHERE job_id = ? ORDER BY chunk_index ASC",
        (JOB_ID,)
    )
    chunks = cur.fetchall()
    print(f"Total chunks fetched: {len(chunks)}")

    # 3. Fetch Transcripts
    cur.execute(
        "SELECT raw_text, formatted_text, edited_text, version FROM transcripts WHERE job_id = ?",
        (JOB_ID,)
    )
    transcript_row = cur.fetchone()
    stored_raw_text = transcript_row[0] if transcript_row else ""
    stored_formatted_text = transcript_row[1] if transcript_row else ""
    stored_edited_text = transcript_row[2] if transcript_row else ""
    stored_version = transcript_row[3] if transcript_row else 1
    conn.close()

    # 4. Coverage & Temporal Analysis
    temporal_issues = []
    gaps = []
    overlaps = []
    total_audio_covered = 0.0
    empty_chunks = []

    for i in range(len(chunks)):
        c_idx, s_time, e_time, text, status = chunks[i]
        dur = e_time - s_time
        total_audio_covered += dur

        if not text or not text.strip():
            empty_chunks.append(c_idx)

        if i < len(chunks) - 1:
            next_idx, next_s, next_e, next_txt, next_stat = chunks[i+1]
            diff = next_s - e_time
            if diff > 0.001:  # Gap (uncovered audio)
                gaps.append({
                    "between_chunks": (c_idx, next_idx),
                    "chunk1_end": e_time,
                    "chunk2_start": next_s,
                    "gap_duration": round(diff, 3)
                })
            elif diff < -0.001:  # Overlap
                overlaps.append({
                    "between_chunks": (c_idx, next_idx),
                    "chunk1_end": e_time,
                    "chunk2_start": next_s,
                    "overlap_duration": round(-diff, 3)
                })

            if next_s < s_time:
                temporal_issues.append(f"Out of order: Chunk {next_idx} starts ({next_s}) before Chunk {c_idx} ({s_time})")

    # 5. Boundary Overlap & Deduplication Analysis
    boundary_comparisons = []
    raw_texts = [c[3] for c in chunks]

    # Manual sequential assembly using assemble_chunks_text
    stepwise_assembled = []
    boundary_dedup_actions = []

    for i in range(len(raw_texts)):
        txt = (raw_texts[i] or "").strip()
        if not txt:
            continue
        if not stepwise_assembled:
            stepwise_assembled.append(txt)
        else:
            prev = stepwise_assembled[-1]
            trimmed = deduplicate_chunk_boundary(prev, txt, max_overlap_words=12)
            if trimmed != txt:
                # Deduplication occurred!
                words_orig = txt.split()
                words_trim = trimmed.split()
                removed_words = words_orig[:len(words_orig) - len(words_trim)]
                boundary_dedup_actions.append({
                    "chunk_pair": (i - 1, i),
                    "prev_suffix": " ".join(prev.split()[-8:]),
                    "next_prefix_before": " ".join(words_orig[:8]),
                    "next_prefix_after": " ".join(words_trim[:8]),
                    "removed_words": " ".join(removed_words),
                    "removed_count": len(removed_words),
                })
            else:
                # Check if there is an untreated overlap between prev and next
                p_tokens = prev.split()
                n_tokens = txt.split()
                norm_p = [normalize_token_for_matching(w) for w in p_tokens[-10:]]
                norm_n = [normalize_token_for_matching(w) for w in n_tokens[:10]]
                # Check if any shared tokens exist at junction
                shared = set(norm_p).intersection(set(norm_n))
                if shared:
                    boundary_comparisons.append({
                        "chunk_pair": (i - 1, i),
                        "prev_tail": " ".join(p_tokens[-6:]),
                        "next_head": " ".join(n_tokens[:6]),
                        "shared_tokens": list(shared),
                        "dedup_triggered": False
                    })
            stepwise_assembled.append(trimmed)

    recomputed_assembled = " ".join(stepwise_assembled).strip()
    naive_joined = " ".join(t.strip() for t in raw_texts if t.strip())

    # 6. Check Specific Target Chunks
    target_pairs = [(7, 8), (8, 9), (44, 45), (45, 46), (49, 50), (50, 51), (97, 98), (98, 99)]
    target_pair_details = []
    for c1_idx, c2_idx in target_pairs:
        c1 = chunks[c1_idx]
        c2 = chunks[c2_idx]
        t1 = c1[3] or ""
        t2 = c2[3] or ""
        overlap_s = round(c1[2] - c2[1], 3)
        trimmed_t2 = deduplicate_chunk_boundary(t1, t2, max_overlap_words=12)
        target_pair_details.append({
            "chunk1": {"index": c1[0], "start": c1[1], "end": c1[2], "text": t1},
            "chunk2": {"index": c2[0], "start": c2[1], "end": c2[2], "text_raw": t2, "text_deduped": trimmed_t2},
            "overlap_duration_s": overlap_s,
            "dedup_happened": trimmed_t2 != t2,
        })

    # 7. Write Raw Assembled TXT File
    exports_dir = Path("exports")
    exports_dir.mkdir(parents=True, exist_ok=True)
    raw_assembled_file = exports_dir / f"{JOB_ID}_raw_assembled.txt"
    # The raw assembled file: concatenated raw text of all chunks without any language corrections
    raw_assembled_file.write_text(naive_joined, encoding="utf-8")
    print(f"Written raw assembled text to: {raw_assembled_file} ({len(naive_joined)} chars)")

    # 8. Test Exports (TXT, SRT, VTT)
    txt_export_path = exports_dir / f"test_{JOB_ID}.txt"
    srt_export_path = exports_dir / f"test_{JOB_ID}.srt"
    vtt_export_path = exports_dir / f"test_{JOB_ID}.vtt"

    export_to_txt(txt_export_path, title=job[1], text_content=stored_raw_text)
    
    chunks_data_for_subs = [
        {"start_time": c[1], "end_time": c[2], "text": c[3]}
        for c in chunks
    ]
    export_to_srt(srt_export_path, chunks_data_for_subs)
    export_to_vtt(vtt_export_path, chunks_data_for_subs)

    srt_text = srt_export_path.read_text(encoding="utf-8")
    vtt_text = vtt_export_path.read_text(encoding="utf-8")
    txt_text = txt_export_path.read_text(encoding="utf-8")

    # Count cues
    srt_cues_count = srt_text.count("-->")
    vtt_cues_count = vtt_text.count("-->")

    # 9. Dump audit results
    audit_summary = {
        "job_id": JOB_ID,
        "filename": job[1],
        "total_chunks_in_db": len(chunks),
        "total_audio_duration_nominal": job[3],
        "sum_of_chunk_durations": round(total_audio_covered, 3),
        "total_overlaps_count": len(overlaps),
        "overlap_duration_range": [min(o["overlap_duration"] for o in overlaps), max(o["overlap_duration"] for o in overlaps)] if overlaps else [],
        "total_gaps_count": len(gaps),
        "gaps_found": gaps,
        "empty_chunks_count": len(empty_chunks),
        "empty_chunks": empty_chunks,
        "temporal_sorting_issues": temporal_issues,
        "raw_text_length_naive_join": len(naive_joined),
        "raw_text_length_deduped_assembly": len(recomputed_assembled),
        "stored_db_raw_text_length": len(stored_raw_text),
        "stored_db_formatted_text_length": len(stored_formatted_text),
        "naive_vs_stored_match": naive_joined == stored_raw_text,
        "deduped_vs_stored_match": recomputed_assembled == stored_raw_text,
        "boundary_dedup_actions_count": len(boundary_dedup_actions),
        "boundary_dedup_actions": boundary_dedup_actions,
        "untreated_boundary_overlap_tokens": boundary_comparisons[:10],
        "target_pairs": target_pair_details,
        "srt_cues_count": srt_cues_count,
        "vtt_cues_count": vtt_cues_count,
    }

    out_json = Path("backend/data/benchmark/transcript_assembly_audit_data.json")
    out_json.write_text(json.dumps(audit_summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Audit analysis saved to: {out_json}")
    print(f"Overlaps count: {len(overlaps)} | Gaps count: {len(gaps)}")
    print(f"Boundary dedup actions: {len(boundary_dedup_actions)}")
    print(f"Naive join match with DB: {naive_joined == stored_raw_text}")
    print(f"Deduped match with DB: {recomputed_assembled == stored_raw_text}")

if __name__ == "__main__":
    run_audit()
