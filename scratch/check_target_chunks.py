import sys
import sqlite3
from pathlib import Path
sys.path.insert(0, str(Path("backend").resolve()))
from app.services.chunk_dedup import deduplicate_chunk_boundary, normalize_token_for_matching

conn = sqlite3.connect("backend/data/mixnote.db")
cur = conn.cursor()
job_id = "35b5b3ab-5895-42ff-93aa-19350c23a839"

pairs = [(8, 9), (44, 45), (45, 46), (49, 50), (50, 51), (97, 98), (98, 99)]

for c1_i, c2_i in pairs:
    cur.execute("SELECT chunk_index, start_time, end_time, raw_text FROM audio_chunks WHERE job_id = ? AND chunk_index = ?", (job_id, c1_i))
    r1 = cur.fetchone()
    cur.execute("SELECT chunk_index, start_time, end_time, raw_text FROM audio_chunks WHERE job_id = ? AND chunk_index = ?", (job_id, c2_i))
    r2 = cur.fetchone()

    t1 = r1[3] or ""
    t2 = r2[3] or ""
    deduped = deduplicate_chunk_boundary(t1, t2, max_overlap_words=12)

    print("=" * 60)
    print(f"PAIR: Chunk {c1_i} -> Chunk {c2_i} (Overlap: {r1[2]:.2f}s - {r2[1]:.2f}s = {r1[2]-r2[1]:.2f}s)")
    print(f"Chunk {c1_i} tail: ...{' '.join(t1.split()[-6:])}")
    print(f"Chunk {c2_i} head: {' '.join(t2.split()[:6])}...")
    print(f"Deduplication triggered: {t2 != deduped}")
    if t2 != deduped:
        print(f"  Deduped Chunk {c2_i} head: {' '.join(deduped.split()[:6])}...")
    else:
        print("  Tokens in tail:", [normalize_token_for_matching(w) for w in t1.split()[-4:]])
        print("  Tokens in head:", [normalize_token_for_matching(w) for w in t2.split()[:4]])

