# MixNote Known Bugs and Technical Debt Catalog

> **Document Classification:** Comprehensive Prioritized Defect Inventory (Prompt 5.1)  
> **Date:** November 23, 2026  
> **Status:** Strictly Read-Only Audit Findings — No modifications applied.

---

## 1. Defect Classification Framework

- **P0 — Critical:** Direct data corruption/loss, system crash, PyTorch runtime fault, server OOM, or permanent job deadlock.
- **P1 — High:** Core workflow failure, silent fallback discarding user work, race condition, severe ASR speech distortion, or disk exhaustion.
- **P2 — Medium:** Edge cases, UI contrast failures, counter desynchronization, subtitle BiDi inversion, or missing error feedback.
- **P3 — Low:** Technical debt, dead code, missing i18n keys, or minor cosmetic flaws.

---

## 2. P0 — Critical Severity Defects

### [BUG-P0-01] Automated Test Suite Destroys Production Database Jobs
- **Status:** **RESOLVED & VERIFIED** (Prompt 5.2A)
- **Component:** Test Infrastructure & Database Session Management
- **Files & Lines:** `backend/tests/conftest.py`, `backend/tests/test_smart_processing_modes.py`, `backend/app/database.py`
- **Resolution Summary:** Isolated test database fixtures to in-memory/isolated SQLite instances, preventing test client teardowns from affecting `backend/data/mixnote.db`. Verified with 157 passing tests and identical DB checksum.

### [BUG-P0-02] Server OOM Crash via Unbounded Memory Allocation in `/media/probe`
- **Status:** **RESOLVED, HARDENED & VERIFIED** (Prompts 5.2B, 5.2B.1, 5.2B.2)
- **Component:** Media Probing API & ASGI Ingress
- **Files & Lines:** `backend/app/api/transcriptions.py:548-690`, `backend/app/main.py` (`EarlyMediaProbeFilterMiddleware`), `backend/app/services/storage_manager.py` (`check_probe_disk_space`)
- **Description:** Previously loaded entire file contents into RAM via `await file.read()`.
- **Resolution Summary:**
  1. Memory consumption is strictly bounded $O(1)$ (< 2 MiB peak RAM) using 1 MiB chunked streaming to temporary files.
  2. ASGI middleware `EarlyMediaProbeFilterMiddleware` intercepts oversized payloads and out-of-disk requests before Starlette buffers to disk.
  3. Dynamic dual-volume disk space calculations guarantee capacity for both Starlette temporary spooling and destination probe copying ($2 \times \text{Size} + \text{Safety Buffer}$ on same volume).
  4. Automatic guaranteed cleanup in `finally` blocks prevents temp file leakage. Verified across 21 dedicated tests in `test_media_probe_memory_safety.py`.

### [BUG-P0-03] AI Correction Review Silently Erases All Manual User Edits
- **Component:** AI Correction Service
- **Files & Lines:** `backend/app/services/ai_correction.py:891-922` (`_recompute_edited_text`)
- **Description:** `_recompute_edited_text` always starts from `transcript.raw_text`:
  ```python
  text = transcript.raw_text
  for s in accepted:
      if text[s.start_char : s.end_char] == s.original_text:
          text = text[: s.start_char] + s.suggested_text + text[s.end_char :]
  transcript.edited_text = text
  ```
- **Impact:** Any human manual edits, grammar fixes, or custom formatting saved to `transcript.edited_text` prior to opening the AI Review modal are completely wiped out when any suggestion is accepted or rejected.
- **Reproduction Steps:**
  1. Open a completed transcript.
  2. Edit text manually in the editor and click "Save Edits".
  3. Open "AI Review" and click "Accept" on any suggestion.
  4. Reload the transcript: all manual edits are gone; only raw text plus the single suggestion remains.

### [BUG-P0-04] Single-Word Boundary Deduplication Deletes Real Words Across Chunks
- **Status:** **RESOLVED & VERIFIED (Prompt 5.2C)**
- **Component:** Boundary Deduplication
- **Files & Lines:** `backend/app/services/chunk_dedup.py:40-41, 75-97`, `backend/app/workers/task_worker.py:494`
- **Description:** `min_match_words` defaulted to 1. When chunk $N$ ended with a common word (e.g. "في", "من", "الشبكة", "مصر") and chunk $N+1$ began with that word, the word was unconditionally deleted from chunk $N+1$.
- **Impact:** Deleted legitimate spoken words, destroying sentence structure.
- **Resolution (Prompt 5.2C):** Upgraded `min_match_words` default to 2; strictly prohibited single-word boundary stripping; added ambiguity checks for 2-word functional stopword pairs; added chunk-level audio overlap timestamp verification (`overlap_seconds > 0.0`); verified on real 30-minute lecture job `35b5b3ab-5895-42ff-93aa-19350c23a839` (prevented 3 false-positive word deletions) and 14 comprehensive regression tests.
- **Reproduction Steps:**
  1. In Python, run:
     ```python
     from app.services.chunk_dedup import assemble_chunks_text
     assemble_chunks_text(["سافرنا إلى مصر", "مصر بلد جميل"])
     ```
  2. Result is `"سافرنا إلى مصر بلد جميل"` (the subject of sentence 2 is deleted).

### [BUG-P0-05] PyTorch CPU/CUDA Tensor Device Mismatch Crash on Prompt Context
- **Component:** Transformers Whisper Engine
- **Files & Lines:** `backend/app/engines/transformers_whisper_engine.py:236-244`
- **Description:** `p_ids = self._processor.get_prompt_ids(context_prompt.strip(), return_tensors="pt")` creates a tensor on `cpu`. When `self._device == "cuda"`, `p_ids` is passed directly to `generate_kwargs["prompt_ids"]` without being transferred via `.to(self._device)`.
- **Impact:** Any transcription passing context prompts on GPU crashes immediately with:
  `RuntimeError: Expected all tensors to be on the same device, but found at least two devices, cuda:0 and cpu!`.
- **Reproduction Steps:**
  1. Instantiate `TransformersWhisperEngine` on `cuda`.
  2. Call `engine.transcribe(audio_path, context_prompt="Egyptian Arabic")`.
  3. Immediate PyTorch crash.

### [BUG-P0-06] Queued Jobs Abandoned as Permanent Zombies on Worker Restart
- **Component:** Background Task Worker (`recover_interrupted_jobs`)
- **Files & Lines:** `backend/app/workers/task_worker.py:586-619`
- **Description:** `recover_interrupted_jobs()` queries jobs in `VALIDATING`, `EXTRACTING_AUDIO`, `SEGMENTING`, `LOADING_MODEL`, `TRANSCRIBING`, `ASSEMBLING`, and `FORMATTING`, but omits `JobStatus.QUEUED.value`.
- **Impact:** Any job that was waiting in the queue when the server was stopped or restarted remains stuck in `"queued"` forever.
- **Reproduction Steps:**
  1. Submit Job 1 and Job 2. Job 2 enters `"queued"`.
  2. Restart the FastAPI server.
  3. Job 1 resumes, but Job 2 is never picked up or added to the worker queue.

### [BUG-P0-07] Engine Unload Race Condition During Active GPU Inference
- **Component:** Engine Registry Concurrency Control
- **Files & Lines:** `backend/app/engines/registry.py:238-253, 307-310, 328-366`
- **Description:** `EngineRegistry` lacks synchronization locks (`asyncio.Lock` or `threading.Lock`). Calling `unload_active_engine(force=True)` or receiving a concurrent model load request deletes model weights while CUDA kernels are actively executing.
- **Impact:** Process crash with `RuntimeError: CUDA error: an illegal memory access was encountered` or corrupted inference.

### [BUG-P0-08] Abandoned Upload Parts Never Cleaned Up (Unbounded Multi-Gigabyte Disk Leak)
- **Status:** **RESOLVED & VERIFIED (Prompt 5.2D)**
- **Component:** Storage Management & Application Lifecycle
- **Files & Lines:** `backend/app/services/storage_manager.py:540-580`, `backend/app/api/uploads.py:568-630`, `backend/app/main.py:93-97`, `backend/app/workers/task_worker.py:175-185`
- **Description:** `cleanup_abandoned_parts()` was defined to remove incomplete `.part` files older than 24 hours, but was never invoked anywhere in the codebase.
- **Resolution (Prompt 5.2D):** Implemented `cleanup_stale_upload_sessions()` and `cleanup_stale_uploads()`. Integrated into FastAPI application lifecycle (`lifespan`) on startup and periodically (every hour) in the worker background loop. Enforces 24-hour expiration policy, path traversal protection, safe handling of missing/permission-denied files, and updates expired sessions in database to `CANCELLED` while strictly preserving active and recently updated sessions. Verified by comprehensive tests.

### [BUG-P0-09] Light Theme Invisible Text (Critical Contrast Failure)
- **Component:** Frontend Theme & CSS Styling
- **Files & Lines:**
  - `frontend/src/pages/Settings.tsx:213, 221, 287, 295, 427`
  - `frontend/src/pages/ProcessingQueue.tsx:199, 228, 388`
  - `frontend/src/pages/History.tsx:184`
  - `frontend/src/pages/Dashboard.tsx:242, 264`
  - `frontend/src/pages/TranscriptView.tsx:617, 826, 928`
- **Description:** Switching to Light mode turns cards white (`bg-white`), but text headings, table cells, and form labels retain hardcoded `text-slate-100` and `text-slate-200`.
- **Impact:** White-on-white text (~1.09:1 contrast ratio); UI is completely illegible in Light mode.

---

## 3. P1 — High Severity Defects

### [BUG-P1-01] Subtitle Export Silently Drops All User Edits on Line Count Mismatch
- **Component:** Document Export System
- **Files & Lines:** `backend/app/api/transcriptions.py:985-998`
- **Description:** In SRT/VTT export, `len(edited_lines) == len(job.chunks)` is checked. Because formatted text groups sentences into paragraphs, line count almost never equals chunk count. The exporter silently falls back to `c.raw_text`.
- **Impact:** Exported subtitles completely ignore all manual proofreading and accepted AI corrections.

### [BUG-P1-02] Speech Distortion and Dropped Phrases via `no_repeat_ngram_size=3`
- **Component:** Transformers Whisper Engine
- **Files & Lines:** `backend/app/engines/transformers_whisper_engine.py:225-226`
- **Description:** Hardcoding `no_repeat_ngram_size=3` forbids natural human repetition (e.g. *"إن شاء الله إن شاء الله"* or *"configure the router... configure the router"*), forcing Whisper to hallucinate or skip words.

### [BUG-P1-03] Speech Truncation in 30-Second Chunks via `max_new_tokens=256`
- **Component:** Transformers Whisper Engine
- **Files & Lines:** `backend/app/engines/transformers_whisper_engine.py:227`
- **Description:** Multilingual subword tokenization consumes 2–4 tokens per word. Dense fast Arabic speech in a 30s chunk exceeds 270 tokens. Generation stops abruptly mid-sentence at 256 tokens.

### [BUG-P1-04] Fake LLM Provider: Ollama Provider Delegates Unconditionally to Rule Engine
- **Component:** AI Correction Service
- **Files & Lines:** `backend/app/services/ai_correction.py:589-599`
- **Description:** `OllamaCorrectionProvider.generate_suggestions()` does not make HTTP requests to Ollama; it unconditionally calls `RuleBasedCorrectionProvider()` while saving `provider="ollama"` to the database.

### [BUG-P1-05] Revert Desynchronization: Old Suggestions Resurrect on Next Accept
- **Component:** AI Correction Service
- **Files & Lines:** `backend/app/services/ai_correction.py:860-889`
- **Description:** Reverting a correction run resets `edited_text = raw_text`, but does not update `CorrectionSuggestion.status` in the database. Accepting any subsequent suggestion re-queries all `ACCEPTED` rows and restores the reverted suggestions.

### [BUG-P1-06] Inaccurate Audio Timestamp Mapping in AI Suggestions
- **Component:** AI Correction Service
- **Files & Lines:** `backend/app/services/ai_correction.py:154-171`
- **Description:** Uses linear character proportions (`midpoint_ratio * len(audio_chunks)`) to map text characters to audio chunks, assuming uniform speech density. Clicking "Listen to Audio" plays the wrong audio chunk.

### [BUG-P1-07] Technical Glossary Regex Boundary Flaw: Arabic Treated as Non-Word Boundary
- **Component:** Technical Glossary Service
- **Files & Lines:** `backend/app/services/technical_glossary.py:313-314`
- **Description:** Regex lookaround `(?<![A-Za-z0-9])` treats Arabic characters as non-word boundaries, causing acronyms to match inside ordinary Arabic words (e.g. alias `"واف"` matches inside `"موافق"`).

### [BUG-P1-08] Glossary API and AI Correction Engine Overwrite Each Other
- **Component:** API Endpoints & Services
- **Files & Lines:** `backend/app/api/transcriptions.py:700-733`, `backend/app/services/ai_correction.py:891-922`
- **Description:** Applying glossary terms updates `edited_text`. Accepting an AI suggestion runs `_recompute_edited_text` from `raw_text`, wiping all applied glossary terms.

### [BUG-P1-09] Audio Stream Index Selector Collides with Container Global Stream Index
- **Component:** FFmpeg Utilities
- **Files & Lines:** `backend/app/utils/ffmpeg_utils.py:338-373`
- **Description:** Checks container stream index before audio-relative stream index. In files where video is stream 0, selecting Audio Track 1 matches global stream 1 (Audio Track 0), making it impossible to select secondary audio tracks.

### [BUG-P1-10] Mode C (`audio_and_transcript`) Performs Lossy Double Transcoding
- **Component:** Task Worker Pipeline
- **Files & Lines:** `backend/app/workers/task_worker.py:278-303`
- **Description:** Mode C extracts the deliverable (e.g. MP3 192k) first, then extracts the 16kHz WAV by decoding the lossy MP3 file, degrading acoustic fidelity and introducing MP3 delay padding.

### [BUG-P1-11] In-Memory Worker Loop Exception Kills Worker Thread Permanently
- **Component:** Task Worker
- **Files & Lines:** `backend/app/workers/task_worker.py:158-181`
- **Description:** `_worker_loop` catches unexpected exceptions with `except Exception: break`, permanently terminating the worker thread without supervisor restart logic.

### [BUG-P1-12] 100% Failed Chunk Inferences Falsely Concluded as "Completed"
- **Component:** Task Worker
- **Files & Lines:** `backend/app/workers/task_worker.py:454-460, 488-535`
- **Description:** If all chunks fail during inference, the worker still transitions to `ASSEMBLING` -> `FORMATTING` -> `COMPLETED`, marking the job 100% completed with an empty transcript.

### [BUG-P1-13] Temporary Processing Directory Leaked on Cancellation or Failure
- **Component:** Task Worker
- **Files & Lines:** `backend/app/workers/task_worker.py:204-209, 326-330, 398-403, 547-560`
- **Description:** `cleanup_processing_dir()` is only called on the success path. Cancelled and failed jobs leave all extracted WAV chunks in `backend/data/processing/` permanently.

### [BUG-P1-14] Cross-Event-Loop WebSocket Broadcast Hazard
- **Component:** WebSocket Progress Reporting
- **Files & Lines:** `backend/app/api/transcriptions.py:124-136` vs `backend/app/workers/task_worker.py:77-83`
- **Description:** Scheduling `ws_manager.broadcast` from the worker thread's event loop onto Starlette WebSockets owned by the Uvicorn event loop causes dropped progress frames or `RuntimeError`.

### [BUG-P1-15] Out-of-Order Resumable Chunk Appending Corrupts Media Files
- **Status:** **RESOLVED & VERIFIED (Prompt 5.2D)**
- **Component:** Upload Service & Storage Management
- **Files & Lines:** `backend/app/api/uploads.py:274-345`, `backend/app/services/storage_manager.py:440-520`
- **Description:** Chunks were written using `open(part_path, "ab")` (append) without seeking to `chunk_index * chunk_size_bytes`. Retries, concurrent uploads, or out-of-order chunk arrivals corrupted the media container.
- **Resolution (Prompt 5.2D):** Replaced unsafe append mode with deterministic seek-based positioning (`open("r+b")` + `f.seek(start_byte)`). Implemented thread-safe session concurrency locks (`_session_locks`), manifest tracking (`session_{id}.manifest.json`), idempotent retry deduplication, 409 Conflict rejection for altered chunk retries, and pre-finalization manifest completeness checks (preventing missing-chunk corruption). Full file SHA-256 verification computed on assembly. Verified by 14 backend regression tests.

### [BUG-P1-16] Subtitle Overlap Re-Introduction Bug in SRT & VTT Exporters
- **Component:** Subtitle Exporters
- **Files & Lines:** `backend/app/export/srt_exporter.py:61-75`, `backend/app/export/vtt_exporter.py:53-65`
- **Description:** Clamps overlapping chunk end times, but later executes `max(chunk["end_time"], chunk["start_time"] + 0.1)`, re-extending end times past the start of subsequent cues.

### [BUG-P1-17] Engine Registry Cache Hit Ignores Device and Precision
- **Component:** Engine Registry
- **Files & Lines:** `backend/app/engines/registry.py:294-304`
- **Description:** Reuses cached engine instances matching `engine_id` and `model_id` without verifying `device` (`cuda` vs `cpu`) or precision, causing GPU jobs to silently execute on CPU.

### [BUG-P1-18] Micro-Process Explosion: 600 FFmpeg Subprocesses Slicing Chunks
- **Component:** Task Worker
- **Files & Lines:** `backend/app/workers/task_worker.py:428-435`
- **Description:** Spawns an external `ffmpeg.exe` process for every 20-second chunk (600 spawns for a 3-hour lecture), adding 90+ seconds of process overhead and disk thrashing.

### [BUG-P1-19] "Performance" Resource Profile Is a No-Op; Thread Throttling Is Permanent
- **Component:** Engine Registry
- **Files & Lines:** `backend/app/engines/registry.py:277-292`
- **Description:** No branch exists for `resource_profile == "performance"`. If a job runs with "low" profile (throttled to 1–2 threads), PyTorch threads are never restored to full CPU count for subsequent jobs.

### [BUG-P1-20] Total Absence of Fuzzy Matching Causes Duplicate Sentences Across Overlaps
- **Status:** **RESOLVED & VERIFIED (Prompt 5.2C)**
- **Component:** Chunk Deduplication
- **Files & Lines:** `backend/app/services/chunk_dedup.py:75-82`, `backend/app/workers/task_worker.py:494`
- **Description:** Relied strictly on 100% exact token equality. If Whisper decoded slightly different punctuation, tatweel, diacritics, or Arabic orthography (e.g., `ى` vs `ي`) across the overlap window, deduplication failed and the overlap speech was duplicated.
- **Resolution (Prompt 5.2C):** Implemented Arabic orthographic normalization (NFC Unicode, tatweel removal, tashkeel stripping, `ى` -> `ي`, `ة` -> `ه`, Alef unification, boundary punctuation stripping), token similarity metrics (allowing single edit distance on words >= 4 chars and handling Arabic conjunction prefixes `و`/`ف`), and conservative multi-word fuzzy matching (>= 3 words, >= 0.88 similarity, >= 2 exact tokens). Verified on 30-minute lecture job `35b5b3ab-5895-42ff-93aa-19350c23a839` (recovered and removed 5 multi-word duplicate phrases across boundaries) and tested with full regression suite.

### [BUG-P1-21] Vitest Missing `getSettings` Mock in `smart_processing_modes.test.tsx`
- **Component:** Frontend Test Suite
- **Files & Lines:** `frontend/src/test/smart_processing_modes.test.tsx:9-58`
- **Description:** `vi.mock('../api/client')` omits `getSettings`, causing `NewTranscription.tsx` to throw `TypeError: api.getSettings is not a function` during test runs.

### [BUG-P1-22] Zombie Chunk Upload Loop on Page Navigation
- **Status:** **RESOLVED & VERIFIED (Prompt 5.2D)**
- **Component:** Frontend Upload Page & Lifecycle
- **Files & Lines:** `frontend/src/pages/NewTranscription.tsx:117-118, 174-182, 356-550`
- **Description:** Sequential chunk upload loop lacked `AbortController` cancellation on component unmount. Navigating away and back resulted in duplicate upload loops and chunk ordering errors.
- **Resolution (Prompt 5.2D):** Implemented component unmount lifecycle cleanup via `useEffect` with `isMountedRef` and active request abortion (`abortControllerRef.current?.abort()`). Added `isUploadingRef` guard to prevent duplicate concurrent loops from repeated clicks. Guarded all state updates against unmounted memory leaks. Server-side resumable session remains preserved for subsequent resumption without silent deletion. Verified by 5 frontend lifecycle tests.

### [BUG-P1-23] Immediate Destructive Cancellation of Uploads and Queue Jobs Without Prompt
- **Component:** Frontend UI
- **Files & Lines:** `frontend/src/pages/NewTranscription.tsx:546-564`, `frontend/src/pages/ProcessingQueue.tsx:90-98`
- **Description:** Cancel buttons immediately terminate uploads or jobs without `window.confirm` or confirmation modal.

---

## 4. P2 — Medium Severity Defects

1. **[BUG-P2-01] Loop detector formula fails on short chunks (<16s):** `max(90, dur * 5.5)` prevents short hallucinated chunks from ever triggering the check (`transformers_whisper_engine.py:257`).
2. **[BUG-P2-02] Local checkpoint resolution ignores HF cache & sharded safetensors:** Fails in offline environments even when weights are cached (`transformers_whisper_engine.py:83-88`).
3. **[BUG-P2-03] `eos_token_id` list overwritten to single scalar:** Ignores secondary EOS tokens (`transformers_whisper_engine.py:140-144`).
4. **[BUG-P2-04] Absence of real VAD & silence-snapped chunks re-chopped by overlap:** Pause-snapped boundaries are shifted backward by overlap buffer (`segmenter.py:171`).
5. **[BUG-P2-05] Unconditional generation of ultra-short trailing chunks (<1.0s):** Causes Whisper hallucinations on audio tails (`segmenter.py:156-165`).
6. **[BUG-P2-06] `-30dB` noise threshold too loud for pause detection:** Fails to detect silences in typical recordings (`segmenter.py:59`).
7. **[BUG-P2-07] Punctuation-only tokens normalize to `""` triggering empty matches:** (`chunk_dedup.py:24-33`).
8. **[BUG-P2-08] Corrupted 0-byte chunk files skipped and passed to engine on retry:** (`task_worker.py:425-436`).
9. **[BUG-P2-09] `float(None)` crashes with `TypeError` on null container duration:** (`ffmpeg_utils.py:239`).
10. **[BUG-P2-10] Synchronous blocking `nvidia-smi` execution on every health poll:** Adds 50–150ms latency (`system_info.py:65-76`).
11. **[BUG-P2-11] Contradictory VRAM recommendations across modules:** 1500 MB in `system_info.py` vs 2000–2500 MB in engine loaders.
12. **[BUG-P2-12] `text_source=suggested` completely ignored for SRT/VTT exports:** (`transcriptions.py:936-944`).
13. **[BUG-P2-13] SQLite foreign key enforcement disabled on connection pool:** Missing connection event listener (`database.py:65`).
14. **[BUG-P2-14] Complete absence of BiDi (RTL) controls in SRT and VTT subtitle exports:** Code-switched text renders with reversed punctuation in media players (`srt_exporter.py:76`).
15. **[BUG-P2-15] Sensitive filesystem paths and FFmpeg traces leaked in API errors (CWE-209):** (`storage_manager.py:172`).
16. **[BUG-P2-16] Export files and deliverable audio never cleaned up on job deletion:** (`transcriptions.py:405-420`).
17. **[BUG-P2-17] `TranscriptionJob.file_size` 32-bit Integer column overflow risk on 20GB files:** (`db_models.py:108`).
18. **[BUG-P2-18] Missing Unique Constraint on `(job_id, chunk_index)` in `AudioChunk`:** (`db_models.py:183`).
19. **[BUG-P2-19] Audio player mute desynchronization in `TranscriptView.tsx`:** Adjusting volume slider does not un-mute audio element (`TranscriptView.tsx:192-198`).
20. **[BUG-P2-20] API error handler displays `[object Object]` on Pydantic validation errors:** (`client.ts:51`).
21. **[BUG-P2-21] Inaccurate Dashboard statistics (calculates stats from only first 10 jobs):** (`Dashboard.tsx:53`).
22. **[BUG-P2-22] Missing autosave mechanism in `TranscriptView.tsx`:** Edits only saved on manual click (`TranscriptView.tsx:209-224`).
23. **[BUG-P2-23] Search match count displayed but matching text not highlighted:** (`TranscriptView.tsx:718-755`).
24. **[BUG-P2-24] Hardcoded strings bypassing i18n throughout UI:** (`TranscriptView.tsx:1049-1199`, `NewTranscription.tsx:850-1370`).

---

## 5. P3 — Low Severity Defects & Technical Debt

1. **[BUG-P3-01] Hardcoded user path in startup scripts:** `start.bat` and `start.ps1` hardcode `C:\Users\84484\AppData\Roaming\uv\...`.
2. **[BUG-P3-02] 3-second startup timeout too fast:** Browser opens before FastAPI finishes PyTorch/FFmpeg initialization.
3. **[BUG-P3-03] Dead code in segmenter:** `extract_chunk_file()` never utilized by worker (`segmenter.py:175-199`).
4. **[BUG-P3-04] Intra-chunk word timestamps discarded by worker:** Coarse 20s blocks used for subtitles instead of real word timings (`task_worker.py:448`).
5. **[BUG-P3-05] Contextual chunker dead code:** `create_contextual_chunks()` never called (`ai_correction.py:70-76`).
6. **[BUG-P3-06] Primitive loop hallucination regex:** Only matches repetition of token `"ال"` (`ai_correction.py:474-495`).
7. **[BUG-P3-07] Overfitted test patterns in AI correction rules:** Synthetic phrases like `"وظيف"` and `"معادي"` (`ai_correction.py:260`).
8. **[BUG-P3-08] Missing Pydantic request schema for `/glossary/apply`:** Accepts raw dictionary (`transcriptions.py:701`).
9. **[BUG-P3-09] Phantom `ApplicationSettings` table decoupled from runtime settings:** (`settings.py:118`).
10. **[BUG-P3-10] Path traversal weakness in `model_downloader.py`:** (`model_downloader.py:164`).
11. **[BUG-P3-11] Mojibake character corruption in glossary modal (`â†’`):** (`TranscriptView.tsx:975`).
12. **[BUG-P3-12] History search filter trapped on current page (no backend query):** (`History.tsx:79-85`).
13. **[BUG-P3-13] Missing mobile responsive drawer for sidebar:** Layout squeezed on < 768px screens (`AppLayout.tsx:55`).
14. **[BUG-P3-14] Missing accessibility labels (`aria-label`) on icon-only buttons:** (`NewTranscription.tsx`, `Settings.tsx`).
