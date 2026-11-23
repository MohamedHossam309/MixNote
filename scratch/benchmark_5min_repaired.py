"""
Controlled End-to-End Benchmark on sample_5min.wav with Repaired Whisper Engine.
Measures:
- Processing time & RTF
- Token count & Word count
- Loop / Hallucination detection
- Domain terminology recognition (Burp Suite, Scanning, Enumeration, Shodan, etc.)
- Resource metrics (System CPU vs Process CPU)
"""

import sys
import time
import json
from pathlib import Path

# Add backend to path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from app.engines.transformers_whisper_engine import TransformersWhisperEngine
from app.services.segmenter import AudioSegmenter
from app.services.technical_glossary import TechnicalGlossaryService
from app.utils.system_info import get_system_cpu_percent, get_process_resource_metrics

def run_benchmark():
    clip_path = Path("backend/data/benchmark/diagnostic_clips/sample_5min.wav")
    if not clip_path.exists():
        print(f"Error: {clip_path} does not exist.")
        return

    print("==================================================")
    print(" Running Repaired Long-Form Whisper Benchmark")
    print(" Audio: sample_5min.wav (300 seconds)")
    print("==================================================")

    # 1. Segment with speech-aware VAD & silence snapping
    segmenter = AudioSegmenter(default_chunk_duration_s=20.0, min_chunk_duration_s=4.0, max_chunk_duration_s=30.0)
    t_seg_start = time.time()
    segments = segmenter.plan_segments(clip_path)
    seg_time = time.time() - t_seg_start
    print(f"1. VAD Silence-Snapped Segments: {len(segments)} chunks (planned in {seg_time:.2f}s)")

    # 2. Transcribe using repaired Transformers Whisper Engine
    context_prompt = (
        "محاضرة جامعية باللغة العربية لشرح اختبار الاختراق والأمن السيبراني. "
        "Cybersecurity, Penetration Testing, CVE, CVSS, Burp Suite, Nmap, Shodan, "
        "RCE, HTTP, HTTPS, PHP, Web Shell, Reverse Shell, Metasploit, Scanning, Enumeration"
    )

    engine = TransformersWhisperEngine()

    print("\n2. Initializing Whisper Engine (CPU FP32, Balanced: 4 threads)...")
    engine.load(
        device="cpu",
        precision="float32",
    )

    print("\n3. Processing Chunks with Context Prompt & Anti-Repetition Bounds...")
    t_start = time.time()
    chunk_results = []
    total_audio_s = 0.0

    sys_cpu_samples = []
    proc_cpu_samples = []

    for seg in segments:
        chunk_dir = Path("backend/data/benchmark/temp_chunks")
        chunk_file = segmenter.extract_chunk_file(clip_path, seg, chunk_dir)

        t_c0 = time.time()
        c_segments = engine.transcribe(
            chunk_file,
            language="ar",
            context_prompt=context_prompt,
        )
        c_dur = time.time() - t_c0
        total_audio_s += seg.duration

        seg_text = " ".join(s.text for s in c_segments).strip()

        sys_cpu = get_system_cpu_percent()
        proc = get_process_resource_metrics()
        sys_cpu_samples.append(sys_cpu)
        proc_cpu_samples.append(proc.get("process_cpu_percent", 0.0))

        chunk_results.append({
            "chunk_index": seg.chunk_index,
            "start": seg.start_time,
            "end": seg.end_time,
            "duration": seg.duration,
            "text": seg_text,
            "words_count": len(seg_text.split()),
            "processing_seconds": round(c_dur, 2),
            "rtf": round(c_dur / seg.duration, 3) if seg.duration > 0 else 0,
        })
        print(f"Chunk {seg.chunk_index:02d} [{seg.start_time:6.2f}s - {seg.end_time:6.2f}s] ({seg.duration:4.1f}s audio) -> {c_dur:5.2f}s (RTF: {c_dur/seg.duration:.2f}) | {len(seg_text.split()):3d} words | '{seg_text[:40]}...'")

        # Clean temp chunk
        if chunk_file.exists():
            chunk_file.unlink()

    total_proc_time = time.time() - t_start
    overall_rtf = total_proc_time / total_audio_s if total_audio_s > 0 else 0

    full_raw_text = " ".join([c["text"] for c in chunk_results if c["text"]])

    # 3. Technical Glossary Analysis
    glossary = TechnicalGlossaryService()
    suggestions = glossary.find_suggestions(full_raw_text)
    corrected_text = glossary.apply_confirmed_corrections(full_raw_text, suggestions)

    # 4. Check for runaway repetitions
    words = full_raw_text.split()
    word_counts = {}
    for w in words:
        word_counts[w] = word_counts.get(w, 0) + 1
    top_words = sorted(word_counts.items(), key=lambda x: x[1], reverse=True)[:10]

    report = {
        "audio_duration_seconds": round(total_audio_s, 2),
        "total_processing_seconds": round(total_proc_time, 2),
        "overall_rtf": round(overall_rtf, 3),
        "chunks_count": len(chunk_results),
        "total_words": len(words),
        "top_word_frequencies": top_words,
        "max_single_word_freq_pct": round((top_words[0][1] / len(words) * 100.0), 2) if words else 0,
        "glossary_suggestions_count": len(suggestions),
        "glossary_samples": [(s.original, s.canonical) for s in suggestions[:10]],
        "avg_system_cpu_pct": round(sum(sys_cpu_samples) / len(sys_cpu_samples), 1) if sys_cpu_samples else 0,
        "avg_process_cpu_pct": round(sum(proc_cpu_samples) / len(proc_cpu_samples), 1) if proc_cpu_samples else 0,
        "sample_excerpt": full_raw_text[:400],
    }

    out_file = Path("backend/data/benchmark/repaired_5min_benchmark_report.json")
    out_file.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n==================================================")
    print(" BENCHMARK COMPLETE")
    print(f" Total Audio: {total_audio_s:.1f}s | Proc Time: {total_proc_time:.1f}s | RTF: {overall_rtf:.3f}")
    print(f" Total Words: {len(words)} | Top Word: {top_words[0] if top_words else 'None'}")
    print(f" Glossary Corrections Found: {len(suggestions)}")
    print(f" Excerpt: {full_raw_text[:200]}...")
    print(f" Report written to: {out_file}")
    print("==================================================")

if __name__ == "__main__":
    run_benchmark()
