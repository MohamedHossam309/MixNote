# MixNote – Comprehensive Diagnostic Audit Report
**Date:** 2026-11-01  
**Project:** MixNote – AI Transcription Studio  
**Audit Stage:** Phase 3.5 Diagnostic Audit (Read-Only)  
**Auditors:** Senior QA Engineer, Senior Full-Stack Debugging Engineer, Software Reliability Engineer, AI/ML Integration Engineer

---

## A. Executive Summary

A comprehensive diagnostic audit was conducted across the entire MixNote transcription application (FastAPI backend, React 19 frontend, SQLite database, audio processing pipeline, engine registry, and bidirectional text rendering).

### Key Findings:
1. **Critical Bug Confirmed (P0):** The observed `Unknown ASR engine 'string'` failure was traced to a multi-tiered ingestion defect:
   - OpenAPI Swagger default examples (`"string"`) were submitted via `PUT /api/v1/settings` without backend schema validation.
   - The corrupted values were persisted to the `application_settings` database table.
   - The frontend's `NewTranscription.tsx` and `Settings.tsx` blindly loaded `"string"` as the selected engine without verifying whether it existed in the active engine registry.
   - When the user submitted a job, the form posted `engine="string"` and `device="string"`.
   - The backend's `POST /api/v1/transcriptions` endpoint lacked input validation for engine/device, created the job with `selected_engine="string"`, and queued it.
   - The worker popped the job and crashed when querying `EngineRegistry.get_engine("string")`.
2. **Core ML Dependencies Missing (P1):** While `ctranslate2` and `faster_whisper` are installed, `torch`, `torchaudio`, and `transformers` are **not installed** in `.venv312`. Consequently, only `faster-whisper` and `mock-asr` are functional; `qwen-cleo`, `qwen3-asr`, and `transformers-whisper` fail immediately on `import torch`. Furthermore, the frontend did not disable or warn about uninstalled engines.
3. **Bidirectional & Mixed-Language Rendering Flaws (P2):**
   - The stylesheet `bidi.css` contains an invalid CSS property value `direction: auto;` (which is ignored by browsers).
   - In `text_formatter.py`, `format_clean` forcibly deletes whitespace between the Arabic prefix `الـ` and English words (`الـFirewall`), creating single mixed-direction tokens that cause cursor jumps and selection anomalies.
   - In `docx_exporter.py`, trailing neutral punctuation (such as `.`) is bundled inside the English LTR run, causing sentence-ending periods to render misplaced in RTL Word paragraphs.
4. **Overall Application Health:**
   - Architecture, audio extraction (FFmpeg 9.0.2), database WAL persistence, multi-format export generation (DOCX, TXT, JSON, SRT, VTT), and safe audio streaming are fundamentally solid and verified.
   - The application is currently **not ready for production** until the P0 and P1 bugs are corrected.

---

## B. Confirmed Bugs

### BUG-001: Unvalidated Swagger Placeholder `"string"` Corrupts Database and Crashes ASR Worker
- **Severity:** P0 (Critical Application Failure)
- **Status:** Confirmed & Root-Caused
- **Description:** A job uploaded with a video file (`AQMKofWL...mp4`) failed with `error: "Unknown ASR engine 'string'. Available engines: ['qwen-cleo', 'qwen3-asr', 'faster-whisper', 'transformers-whisper', 'mock-asr']"`. Job metadata displayed `Engine: string` and `Device: string`.
- **Steps to Reproduce:**
  1. Inspect `application_settings` table in `backend/data/mixnote.db`. It contains `default_engine: "string"`, `default_model: "string"`, `preferred_device: "string"`.
  2. Open the frontend at `http://localhost:5173/upload`.
  3. `NewTranscription.tsx` fetches `/api/v1/settings` and sets state `selectedEngine = "string"`.
  4. The engine `<select>` has options for `qwen-cleo`, etc., but because `selectedEngine` is `"string"`, the state remains `"string"`.
  5. The model `<select>` runs `models.filter(m => m.engine === selectedEngine)` which evaluates to `models.filter(m => m.engine === "string")` -> returns empty list `[]`.
  6. The user selects an audio or video file and clicks "Start Transcription".
  7. Form submits `engine: "string"`, `model: "string"`, `device: "string"`.
  8. Backend `POST /api/v1/transcriptions` creates the job record with `selected_engine="string"` and queues it.
  9. Worker attempts to execute `get_or_load_engine("string")` and raises `KeyError: Unknown ASR engine 'string'`.
- **Root Cause:**
  1. `backend/app/models/schemas.py` (`SettingsUpdate` lines 61-69): no validation on `default_engine`, `preferred_device`, or `default_export_format`.
  2. `backend/app/api/settings.py` (`update_settings_endpoint` lines 46-58): unconditionally overwrites database columns with provided strings.
  3. `backend/app/api/transcriptions.py` (`create_transcription_job` lines 127-135): accepts raw `engine: str = Form(...)` and `device: str = Form(...)` without verifying they exist in `get_engine_registry()`.
  4. `frontend/src/pages/NewTranscription.tsx` (lines 64-68): does not check if `settings.default_engine` exists in `engs.some(e => e.engine_id === settings.default_engine)` before setting state.
- **Affected Files:**
  - `backend/app/api/settings.py` (lines 46-58)
  - `backend/app/models/schemas.py` (lines 61-69)
  - `backend/app/api/transcriptions.py` (lines 127-135)
  - `frontend/src/pages/NewTranscription.tsx` (lines 54-71, 270-305)
  - `frontend/src/pages/Settings.tsx` (lines 58-66)
- **Recommended Fix:**
  1. Add Pydantic field validators / enum checks on `SettingsUpdate` and `create_transcription_job` to validate `engine` in `['qwen-cleo', 'qwen3-asr', 'faster-whisper', 'transformers-whisper', 'mock-asr']` and `device` in `['auto', 'cuda', 'cpu']`. Reject invalid requests with HTTP 422 immediately.
  2. In frontend `NewTranscription.tsx` and `Settings.tsx`, validate that `settings.default_engine` is present in the loaded `engines` list. If not found or equal to `"string"`, fall back to `"qwen-cleo"` or the first available installed engine.
  3. Cleanse row 1 in `application_settings` in SQLite to restore valid default values.

---

### BUG-002: PyTorch Dependencies Missing in Virtual Environment (`.venv312`)
- **Severity:** P1 (Core Functionality Failure)
- **Status:** Confirmed
- **Description:** `torch`, `torchaudio`, and `transformers` are not installed in `.venv312`. All PyTorch-based engines (`qwen-cleo`, `qwen3-asr`, `transformers-whisper`) fail immediately upon loading with `ModuleNotFoundError: No module named 'torch'`.
- **Steps to Reproduce:**
  1. Run `.venv312\Scripts\python.exe -c "import torch"`.
  2. Result: `ModuleNotFoundError: No module named 'torch'`.
  3. Enqueue any job with `engine='qwen-cleo'`.
  4. Worker fails at `QwenCleoEngine.load()` line 72.
- **Root Cause:**
  During Prompt 02, the 2.6 GB PyTorch wheel download stalled and was not re-installed. Only `ctranslate2` and `faster_whisper` are currently present.
- **Affected Files:**
  - `.venv312` environment.
  - `backend/app/engines/qwencleo_engine.py` (line 72)
  - `backend/app/engines/qwen_asr_engine.py` (line 68)
  - `backend/app/engines/transformers_whisper_engine.py` (line 70)
- **Recommended Fix:**
  Install `torch` (CUDA 12.6 or CPU wheel) and `transformers` in `.venv312`. In `NewTranscription.tsx`, disable uninstalled engines in the dropdown and display an "Offline / Dependencies Missing" badge so users cannot submit jobs to uninstalled engines.

---

### BUG-003: Invalid CSS Property `direction: auto;` in `bidi.css`
- **Severity:** P2 (Presentation & Layout)
- **Status:** Confirmed
- **Description:** `bidi.css` defines `direction: auto;` on `.transcript-content` and `.transcript-editor`. `direction: auto` is not a valid CSS property value in any CSS specification (CSS Writing Modes Level 3/4 only recognizes `ltr | rtl | inherit | initial | unset`).
- **Steps to Reproduce:**
  1. Inspect `frontend/src/styles/bidi.css` lines 4, 13, 19.
  2. Open browser developer tools and inspect `.transcript-content`.
  3. The browser marks `direction: auto;` as invalid/unknown property value and discards it.
- **Root Cause:**
  Confusing the HTML attribute `dir="auto"` with the CSS property `direction`.
- **Affected Files:**
  - `frontend/src/styles/bidi.css` (lines 4, 13, 19)
- **Recommended Fix:**
  Remove `direction: auto;` from `bidi.css`. Maintain `unicode-bidi: plaintext;` and `text-align: start;`. Ensure multi-paragraph transcripts are wrapped per paragraph in `<p dir="auto">`.

---

### BUG-004: Code-Switching Prefix Compaction Creates Single Bidi Tokens
- **Severity:** P2 (Formatting & Text Interaction)
- **Status:** Confirmed
- **Description:** `format_clean` in `text_formatter.py` removes the space between the Arabic prefix `الـ` and English letters, producing tokens like `الـFirewall` and `الـNetwork`.
- **Steps to Reproduce:**
  1. Input: `"النهارده هنتكلم عن Network Security وإزاي الـ Firewall بيحمي الشبكة."`
  2. Run `format_clean()`.
  3. Output: `"النهارده هنتكلم عن Network Security وإزاي الـFirewall بيحمي الشبكة."`
  4. Note that `الـ` (Arabic Tatweel U+0640) is directly attached to `F` (Latin U+0046).
  5. In browser text selection and editors, cursor navigation jumps erratically across the script boundary.
- **Root Cause:**
  `backend/app/services/text_formatter.py` lines 54-55:
  `text = re.sub(r"ال\s*ـ\s*([a-zA-Z])", r"الـ\1", text)`
  `text = re.sub(r"الـ\s+([a-zA-Z])", r"الـ\1", text)`
- **Affected Files:**
  - `backend/app/services/text_formatter.py` (lines 54-55)
- **Recommended Fix:**
  Preserve whitespace or use a zero-width non-joiner (`الـ Firewall` or `الـ\u200CFirewall`) to prevent script boundary collision in the Unicode Bidirectional Algorithm.

---

### BUG-005: Trailing Neutral Punctuation Inside English LTR Run in DOCX Export
- **Severity:** P2 (Document Export Quality)
- **Status:** Confirmed
- **Description:** In `prepare_runs_for_docx()`, trailing punctuation of English terms at sentence boundaries (e.g. `Network Scanning.`) is retained inside the LTR run (`w:rtl val="0"`). In Word's RTL paragraphs (`w:bidi val="1"`), this causes the period to be visually placed to the left of the English term rather than at the sentence end.
- **Steps to Reproduce:**
  1. Sentence: `"هنستخدم Nmap لعمل Network Scanning."`
  2. Run `prepare_runs_for_docx()`.
  3. Output: `[('هنستخدم ', True), ('Nmap ', False), ('لعمل ', True), ('Network Scanning.', False)]`
  4. Notice `('Network Scanning.', False)` contains the period inside the LTR run.
  5. In Word OpenXML, the period renders to the left of "Scanning" instead of at the left margin of the RTL sentence.
- **Root Cause:**
  `backend/app/services/bidi_formatter.py` lines 94-101 lacks the punctuation detachment logic implemented in `format_for_html()` lines 78-84.
- **Affected Files:**
  - `backend/app/services/bidi_formatter.py` (lines 94-101)
- **Recommended Fix:**
  Detach trailing neutral punctuation (`.,!?;:؟،`) from the LTR run and append it as a separate neutral/RTL run.

---

### BUG-006: Local Windows User Path Disclosure in Dashboard & Settings
- **Severity:** P3 (Security / Information Leakage)
- **Status:** Confirmed
- **Description:** `Dashboard.tsx` and `Settings.tsx` render full local Windows file paths (`C:\Users\84484\AppData\Local\...`) directly on screen.
- **Steps to Reproduce:**
  1. Open Dashboard or Settings.
  2. Notice the FFmpeg path shows the full Windows profile path including user account name `84484`.
- **Root Cause:**
  `system_info.py` returns `ffmpeg_path` and `data_directory` as absolute paths, and the frontend renders them directly without sanitization.
- **Affected Files:**
  - `frontend/src/pages/Dashboard.tsx` (line 221)
  - `frontend/src/pages/Settings.tsx` (line 297)
- **Recommended Fix:**
  Display friendly labels (e.g. "System WinGet Build" or relative paths).

---

### BUG-007: Lack of Unsaved Changes Warning in Transcript Editor
- **Severity:** P3 (Usability / Data Loss Risk)
- **Status:** Confirmed
- **Description:** When a user types edits in `TranscriptView.tsx`, navigating away or refreshing the browser silently discards changes without confirmation.
- **Root Cause:**
  No dirty state tracking (`editedText !== transcript.edited_text`) or `beforeunload` event handler.
- **Affected Files:**
  - `frontend/src/pages/TranscriptView.tsx`
- **Recommended Fix:**
  Add dirty state detection and prompt the user before navigating away if there are unsaved changes.

---

### BUG-008: Schema Discrepancy Between `list_engines()` and `EngineCapabilitySchema`
- **Severity:** P3 (Contract Consistency)
- **Status:** Confirmed
- **Description:** `EngineRegistry.list_engines()` returns `"default_model"` and `"is_active"`, while Pydantic `EngineCapabilitySchema` expects `"model_id"`, `"is_downloaded"`, and `"is_loaded"`.
- **Root Cause:**
  `registry.py` line 65 uses `default_model` instead of `model_id`.
- **Affected Files:**
  - `backend/app/engines/registry.py` (lines 62-74)
  - `backend/app/models/schemas.py` (lines 178-190)
  - `frontend/src/api/types.ts` (lines 80-92)
- **Recommended Fix:**
  Standardize the dictionary keys in `registry.py` to match `EngineCapabilitySchema`.

---

## C. Suspected Problems (Unverified Suspicions)

1. **Quadro T1000 FP16 Memory Ceiling for QwenCleo 1.7B:**
   - The Quadro T1000 Mobile has 4,096 MB VRAM, of which ~2,918 MB is free under Windows DWM. Loading a 1.7B parameter model in FP16 requires ~3.4 GB VRAM. When PyTorch is installed, loading QwenCleo on GPU will almost certainly trigger CUDA Out-Of-Memory. The code has CPU fallback in `qwencleo_engine.py`, but CPU inference speed is expected to be slow (~0.8x real-time).
2. **Silence Detection Scalability Beyond 1 Hour:**
   - In `segmenter.py` line 131, files longer than 3,600s bypass FFmpeg `silencedetect` and use fixed 20-second sliding windows with 2-second overlap. Whether fixed chunking without silence snapping introduces boundary artifacts on 3-hour university lectures is unverified without a real multi-hour recording test.

---

## D. Frontend-Backend Integration Matrix

| Frontend Feature | API Endpoint | Method | Backend Handler | Status | Notes |
|---|---|---|---|---|---|
| Health Check | `/api/v1/health` | GET | `app.api.health.health_check` | VERIFIED | Returns status `ok` |
| System Info | `/api/v1/system-info` | GET | `app.api.health.system_info` | VERIFIED | Returns real GPU/RAM/Disk/FFmpeg |
| Engine List | `/api/v1/engines` | GET | `app.api.engines.list_engines` | VERIFIED | Minor schema key naming discrepancy (BUG-008) |
| Models List | `/api/v1/models` | GET | `app.api.engines.list_models` | VERIFIED | Returns 7 model configurations |
| Models Status | `/api/v1/models/status` | GET | `app.api.engines.get_model_status` | VERIFIED | Dynamic VRAM & loaded model status |
| Settings Retrieval | `/api/v1/settings` | GET | `app.api.settings.get_settings_endpoint` | VERIFIED | Returns persistent preferences |
| Settings Update | `/api/v1/settings` | PUT | `app.api.settings.update_settings_endpoint` | DEFECTIVE (BUG-001) | Lacks validation; accepts `"string"` |
| File Upload & Enqueue | `/api/v1/transcriptions` | POST | `app.api.transcriptions.create_transcription_job` | DEFECTIVE (BUG-001) | Lacks validation on `engine` and `device` |
| Job List & Pagination | `/api/v1/transcriptions` | GET | `app.api.transcriptions.list_transcriptions` | VERIFIED | Supports page, page_size, status |
| Job Detail | `/api/v1/transcriptions/{id}` | GET | `app.api.transcriptions.get_transcription_job` | VERIFIED | Returns chunks and transcript |
| Job Cancellation | `/api/v1/transcriptions/{id}/cancel` | POST | `app.api.transcriptions.cancel_transcription_job` | VERIFIED | Threadsafe worker cancellation |
| Job Resumption | `/api/v1/transcriptions/{id}/resume` | POST | `app.api.transcriptions.resume_transcription_job` | VERIFIED | Re-enqueues job |
| Job Deletion | `/api/v1/transcriptions/{id}` | DELETE | `app.api.transcriptions.delete_transcription_job` | VERIFIED | Cascades DB and unlinks audio file |
| Transcript Retrieval | `/api/v1/transcriptions/{id}/transcript` | GET | `app.api.transcriptions.get_transcript_endpoint` | VERIFIED | Returns raw, formatted, edited |
| Transcript Edit | `/api/v1/transcriptions/{id}/transcript` | PUT | `app.api.transcriptions.update_transcript_endpoint` | VERIFIED | Updates edited text, increments version |
| Audio Playback Stream | `/api/v1/transcriptions/{id}/media` | GET | `app.api.transcriptions.get_transcription_media_endpoint` | VERIFIED | Path traversal protected, Range header support |
| Document Export | `/api/v1/transcriptions/{id}/export` | GET | `app.api.transcriptions.export_transcription_endpoint` | VERIFIED | DOCX, TXT, JSON, SRT, VTT |
| Progress WebSocket | `/api/v1/ws/transcriptions/{id}` | WS | `app.api.transcriptions.websocket_transcription_progress` | VERIFIED | Live JSON events + ping/pong |

---

## E. ASR Engine Status Matrix

| Engine Identifier | Adapter Implemented | Dependencies Installed | Model Weights Available | Load Verified | Real Inference Verified | Current Operational Status |
|---|---|---|---|---|---|---|
| **qwen-cleo** | Yes (`QwenCleoEngine`) | **NO** (Missing `torch`, `transformers`) | No (Not downloaded) | No | No | **NOT OPERATIONAL** (Dependency Missing) |
| **qwen3-asr** | Yes (`Qwen3ASREngine`) | **NO** (Missing `torch`, `transformers`) | No (Not downloaded) | No | No | **NOT OPERATIONAL** (Dependency Missing) |
| **faster-whisper** | Yes (`FasterWhisperEngine`) | **YES** (`ctranslate2 4.8.4`, `faster_whisper 1.2.1`) | No (Downloads on demand) | Pending download | No | **OPERATIONAL** (Requires initial download) |
| **transformers-whisper** | Yes (`TransformersWhisperEngine`) | **NO** (Missing `torch`, `transformers`) | No (Not downloaded) | No | No | **NOT OPERATIONAL** (Dependency Missing) |
| **mock-asr** | Yes (`MockASREngine`) | **YES** | Built-in (0 MB) | Yes | Yes (Verified in E2E test) | **OPERATIONAL** (Dev/Test Baseline Only) |

---

## F. Automated Test Results

### 1. Backend Test Suite (`pytest backend/tests`)
```
platform win32 -- Python 3.12.15, pytest-9.2.0, pluggy-1.7.0
collected 56 items

backend\tests\test_api_integration.py ......                             [ 10%]
backend\tests\test_bidi_and_text_formatter.py ........                   [ 25%]
backend\tests\test_chunk_dedup.py .........                              [ 41%]
backend\tests\test_export_services.py .....                              [ 50%]
backend\tests\test_file_utils.py ............                            [ 71%]
backend\tests\test_language_utils.py .............                       [ 94%]
backend\tests\test_segmenter.py ...                                      [100%]

============================= 56 passed in 1.54s ==============================
```

### 2. Frontend Test Suite (`vitest run` in `frontend/`)
```
 RUN  v5.0.5 D:/Projects/New folder/frontend

 ✓ src/test/bidi.test.ts (3 tests)
 ✓ src/test/i18n.test.ts (4 tests)
 ✓ src/test/components.test.tsx (4 tests)

 Test Files  3 passed (3)
      Tests  11 passed (11)
   Duration  1.41s
```

### 3. Production Bundle Build (`npm run build` in `frontend/`)
```
✓ built in 262ms
dist/index.html                   1.07 kB │ gzip:   0.57 kB
dist/assets/index-glqrAlD8.css   45.93 kB │ gzip:   8.09 kB
dist/assets/index-kHCLqD-p.js   418.75 kB │ gzip: 124.71 kB
```

### 4. Live API Lifecycle Verification (`verify_e2e_frontend_backend.py`)
```
[PASS] 1. Health check: OK
[PASS] 2. System info: GPU=Quadro T1000, FFmpeg=True
[PASS] 3. Registered Engines: ['qwen-cleo', 'qwen3-asr', 'faster-whisper', 'transformers-whisper', 'mock-asr']
[PASS] 4. Current Settings: default_engine=string
[PASS] 5. Settings update persistence: OK
[PASS] 6. Job uploaded & enqueued: ID=46167be0-b884-4d2c-b104-09686ae2b39e, status=queued
   -> Progress: 100% | Stage: completed | Status: completed
[PASS] 7. Job processing completed successfully!
[PASS] 8. Transcript retrieved: Version=1
[PASS] 9. Edited transcript updated and version incremented (v2)
[PASS] 10. Safe audio streaming endpoint verified (48044 bytes)
[PASS] 11. Export format 'docx' verified (36979 bytes)
[PASS] 11. Export format 'txt' verified (364 bytes)
[PASS] 11. Export format 'json' verified (680 bytes)
[PASS] 11. Export format 'srt' verified (105 bytes)
[PASS] 11. Export format 'vtt' verified (112 bytes)
[PASS] 12. Job deleted & verified 404: OK
```

---

## G. Security & Reliability Findings

1. **Path Traversal Protection:**
   - In `storage_manager.py`, original filenames are sanitized with `sanitize_filename()` and stored on disk under random UUIDs.
   - In `transcriptions.py`, `get_transcription_media_endpoint()` verifies that requested files reside within `storage.settings.upload_dir.resolve()`. Access outside the upload folder returns HTTP 403 Forbidden.
2. **Executable Subprocess Injection:**
   - FFmpeg invocations in `ffmpeg_utils.py` and `segmenter.py` pass command arguments as lists (e.g. `[str(ffmpeg), "-i", str(input_path), ...]`) with `shell=False`, preventing shell injection vulnerabilities.
3. **Database Consistency:**
   - SQLite WAL mode is active with busy timeout (30,000 ms). Foreign key cascade deletion cleans up `AudioChunk` and `Transcript` records automatically when a `TranscriptionJob` is deleted.
4. **Information Leakage:**
   - As documented in BUG-006, Windows user directory paths are displayed in plain text in the dashboard.

---

## H. Prioritized Fix Plan

### P0 (Critical Application Failures):
- **FIX-001:** Add input validation to `SettingsUpdate` and `create_transcription_job` to reject unknown engine and device values with HTTP 422.
- **FIX-002:** In `NewTranscription.tsx` and `Settings.tsx`, check that `settings.default_engine` exists in `engines`; if invalid or equal to `"string"`, fall back to a valid engine.
- **FIX-003:** Cleanse corrupted database settings (`UPDATE application_settings SET default_engine='qwen-cleo', default_model='mohammedaly22/QwenCleo-ASR', preferred_device='auto', default_export_format='docx' WHERE id=1`).

### P1 (Core Functionality Failures):
- **FIX-004:** Install `torch` and `transformers` into `.venv312` so PyTorch-based engines can load.
- **FIX-005:** Update `NewTranscription.tsx` to visually disable engines where `is_installed === false` and show an explanatory badge.

### P2 (Important Functionality & Quality Problems):
- **FIX-006:** Fix `bidi.css` by removing `direction: auto;` and ensuring multi-paragraph text uses individual `<p dir="auto">` containers.
- **FIX-007:** In `text_formatter.py`, do not strip whitespace between `الـ` and English terms.
- **FIX-008:** In `bidi_formatter.py`, detach trailing neutral punctuation from LTR runs in `prepare_runs_for_docx()`.

### P3 (Minor UI & Usability Improvements):
- **FIX-009:** Cleanse Windows profile paths in Dashboard/Settings.
- **FIX-010:** Add dirty state check and beforeunload warning in `TranscriptView.tsx`.
- **FIX-011:** Align `registry.list_engines()` keys with `EngineCapabilitySchema`.

---

## I. Remaining Unknowns

1. **Real Model Inference Quality on Arabic-English Code-Switching:**
   - Because `torch` is not currently installed, real inference for `qwen-cleo` (mohammedaly22/QwenCleo-ASR) and `qwen3-asr` has not yet been executed on this machine. Verified jobs thus far used `mock-asr`.
2. **Quadro T1000 Inference Latency:**
   - Real-world transcription speed (Real-Time Factor, RTF) on the Quadro T1000 with 4 GB VRAM under FP16 or CPU FP32 fallback cannot be benchmarked until `torch` and model weights are downloaded.
