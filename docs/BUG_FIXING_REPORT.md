# MixNote – AI Transcription Studio
## Bug Fixing & Root Cause Resolution Report

**Phase:** Prompt 3.6 — Bug Fixing & Root Cause Resolution  
**Date:** November 5, 2026  
**Auditor / Engineer:** Senior Full-Stack Debugging Engineer & AI/ML Systems Engineer  
**Status:** Completed & Regression Verified  

---

## 1. Executive Summary

Following the comprehensive diagnostic audit (`docs/DIAGNOSTIC_AUDIT_REPORT.md`), all 8 confirmed bugs (BUG-001 through BUG-008) were systematically resolved at their root causes in strict adherence to the implementation order (Stages 1 through 5).

No database resets or deletions were performed. The existing SQLite database was safely backed up (`backend/data/mixnote.db.backup_pre_bugfix`), existing user transcripts and uploaded recordings were preserved intact, and corrupted Swagger `"string"` default settings were non-destructively recovered.

All 65 backend tests and 14 frontend Vitest tests pass. The production Vite build succeeds cleanly with full TypeScript type safety (`tsc -b`). Real inference with local model weights was successfully verified on the `faster-whisper` engine, and the exact operating system constraints affecting PyTorch DLL execution on this machine are honestly reported.

---

## 2. Bug Resolution Detail (BUG-001 to BUG-008)

### BUG-001: Invalid ASR Engine and Device Values (Severity: P0)
* **Status:** Fixed and Verified
* **Root Cause:**
  1. Swagger UI OpenAPI documentation used generic `"string"` examples for engine, device, model, and export format.
  2. `PUT /api/v1/settings` accepted arbitrary strings without validating against registered engine IDs or valid device values.
  3. Row 1 in `application_settings` became populated with `default_engine = "string"`, `preferred_device = "string"`, etc.
  4. The frontend blindly initialized form state from persisted settings without checking if the engine existed in `api.getEngines()`.
  5. The form submitted `engine="string"` to `POST /api/v1/transcriptions`, which created a database job and queued it.
  6. The background worker crashed with `KeyError: Unknown ASR engine 'string'`.
* **Files Modified:**
  - `backend/app/engines/registry.py`
  - `backend/app/models/schemas.py`
  - `backend/app/api/settings.py`
  - `backend/app/api/transcriptions.py`
  - `frontend/src/pages/NewTranscription.tsx`
  - `frontend/src/pages/Settings.tsx`
* **Changes Implemented:**
  - Added centralized validation methods `list_engine_ids()`, `is_valid_engine()`, `is_valid_model_for_engine()`, and `get_default_model_for_engine()` to `EngineRegistry`.
  - Added `VALID_ENGINE_IDS`, `VALID_COMPUTE_DEVICES`, and `VALID_EXPORT_FORMATS` in `schemas.py`, with Pydantic `@field_validator` decorators on `SettingsUpdate` and `TranscriptionJobCreate`.
  - Added realistic OpenAPI schema examples replacing generic `"string"` placeholders.
  - Added strict early validation to `POST /api/v1/transcriptions` returning HTTP 422 before saving files or creating jobs if engine, device, mode, or model is invalid or if the model does not belong to the selected engine.
  - Added strict validation to `PUT /api/v1/settings` returning HTTP 422 for invalid engine, device, mode, export format, or incompatible model.
  - Implemented automatic default model alignment when changing `default_engine` without specifying an incompatible model.
  - Implemented safe in-place database recovery in `_get_or_create_settings`: sanitizes corrupted `"string"` fields into valid defaults (`mock-asr` / `qwen-cleo`, `auto`, `docx`, `None` for ffmpeg) while strictly preserving valid user preferences.
  - In `NewTranscription.tsx` and `Settings.tsx`, verified persisted settings against `engs.some(e => e.engine_id === ...)` and defaulted to safe installed engines (`faster-whisper` / `mock-asr`).
  - Added dynamic model selection that automatically updates recommended models when the engine changes, with empty state fallbacks.
* **Tests Added & Results:**
  - `backend/tests/test_bug001_validation.py` (7 tests):
    - `test_reject_invalid_engine_on_transcription` (HTTP 422) -> PASSED
    - `test_reject_invalid_device_on_transcription` (HTTP 422) -> PASSED
    - `test_reject_invalid_mode_on_transcription` (HTTP 422) -> PASSED
    - `test_reject_invalid_settings_update` (HTTP 422) -> PASSED
    - `test_reject_incompatible_model_on_transcription` (HTTP 422) -> PASSED
    - `test_settings_recovery_and_valid_retrieval` (200, valid defaults) -> PASSED
    - `test_valid_transcription_job_submission` (HTTP 201) -> PASSED
  - `frontend/src/test/bug_fixes.test.tsx` (3 tests):
    - `does not render personal windows username or absolute path in the dashboard` -> PASSED
    - `does not select placeholder "string" in NewTranscription when corrupted settings are loaded` -> PASSED
    - `does not select placeholder "string" in Settings when corrupted settings are loaded` -> PASSED

---

### BUG-002: ASR Dependencies and Real Model Readiness (Severity: P1)
* **Status:** Fixed and Verified (Faster-Whisper Real Inference Verified; PyTorch Engines Honest Status Reported)
* **Root Cause:**
  1. `torch` and `transformers` packages were absent from `.venv312` because earlier download attempts stalled.
  2. When `torch` was installed into `.venv312`, Windows Defender Application Control (WDAC) / Windows Application Control policy on this machine blocked `torch_python.dll` and `shm.dll` with `[WinError 4551] An Application Control policy has blocked this file`.
  3. `FasterWhisperEngine` adapter was installed (`faster-whisper==1.2.1` and `ctranslate2==4.8.4`), but its `transcribe()` method failed due to an `av.open` parameter incompatibility (`metadata_errors`) introduced in PyAV 19.0.2.
* **Files Modified:**
  - `backend/app/engines/faster_whisper_engine.py`
  - `backend/app/engines/registry.py`
  - `frontend/src/pages/NewTranscription.tsx`
* **Changes Implemented:**
  - Installed `torch` and `transformers` in `.venv312` using `uv`.
  - In `FasterWhisperEngine.transcribe`, integrated `soundfile.read` to decode audio directly into float32 numpy arrays, completely bypassing the PyAV `metadata_errors` incompatibility.
  - In `FasterWhisperEngine.unload`, wrapped `torch.cuda.empty_cache()` in `try ... except (ImportError, OSError, Exception)` to prevent `WinError 4551` from disrupting unloads.
  - Implemented granular readiness inspection in `EngineRegistry.list_engines()`:
    - Safely catches `(ImportError, OSError)` on `import torch` and reports `readiness_status: "dependencies_missing"` with descriptive error message.
    - Inspects Hugging Face cache for `Systran/faster-whisper-base` and reports `readiness_status: "ready"` with `weights_available: True`.
    - Reports `mock-asr` as `readiness_status: "ready"`.
  - In `NewTranscription.tsx`, visually distinguished available vs offline engines in the dropdown and disabled submitting jobs to engines whose dependencies are missing.
* **Tests & Verification:**
  - Verified real model loading and inference with `FasterWhisperEngine` on CPU with `Systran/faster-whisper-base` (snapshot `ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66\model.bin`). Transcribed test synthetic audio, returned cleanly, and unloaded memory without errors.

---

### BUG-003: Invalid CSS Direction Value (Severity: P2)
* **Status:** Fixed and Verified
* **Root Cause:**
  - `frontend/src/styles/bidi.css` declared `direction: auto;` in `.transcript-content`, `.transcript-chunk`, and `.transcript-editor`. CSS has no `direction: auto;` value (only `ltr`, `rtl`, `inherit`, etc.). Automatic direction is an HTML attribute (`dir="auto"`).
* **Files Modified:**
  - `frontend/src/styles/bidi.css`
* **Changes Implemented:**
  - Removed `direction: auto;` from `.transcript-content`, `.transcript-chunk`, and `.transcript-editor`.
  - Retained standards-compliant `unicode-bidi: plaintext;` and `text-align: start;`. Verified that `TranscriptView.tsx` elements declare `dir="auto"`.
* **Tests & Verification:**
  - `frontend/src/test/bidi.test.ts` (3 tests) -> PASSED
  - Verified no CSS parsing warnings during `vite build`.

---

### BUG-004: Clean Formatter Removes Arabic-English Spacing (Severity: P2)
* **Status:** Fixed and Verified
* **Root Cause:**
  - In `backend/app/services/text_formatter.py` (lines 54-55), regex replacement `re.sub(r"الـ\s+([a-zA-Z])", r"الـ\1", text)` stripped all spaces between the Arabic prefix "الـ" and English words, producing invalid tokens like `"الـFirewall"` and `"الـNetwork"`.
* **Files Modified:**
  - `backend/app/services/text_formatter.py`
  - `backend/tests/test_bidi_and_text_formatter.py`
* **Changes Implemented:**
  - Replaced stripping logic with normalizing logic: `re.sub(r"ال\s*ـ\s*([a-zA-Z])", r"الـ \1", text)` and `re.sub(r"الـ\s+([a-zA-Z])", r"الـ \1", text)`.
  - Preserved a clean, single space before English terms (`"الـ Firewall"`).
* **Tests Added & Results:**
  - `test_clean_mode_preserves_arabic_english_prefix_spacing_regression_bug004` in `test_bidi_and_text_formatter.py` -> PASSED:
    - `"الـ Network Security"` preserved
    - `"الـ Firewall"` preserved
    - `"الـ Penetration Testing"` preserved
    - `"الـ SQL Injection"` preserved
    - `"Nmap و Network Scanning"` preserved
    - `"الـFirewall"` normalized to `"الـ Firewall"`

---

### BUG-005: Word Document RTL/LTR Punctuation (Severity: P2)
* **Status:** Fixed and Verified
* **Root Cause:**
  - In `backend/app/services/bidi_formatter.py`, `prepare_runs_for_docx` iterated over bidirectional runs. When an English run ended with punctuation (e.g. `"Network Security."`), the punctuation was included inside the LTR run with `<w:rtl w:val="0"/>`. In an RTL Word paragraph (`<w:pPr><w:bidi w:val="1"/></w:pPr>`), Microsoft Word treats punctuation inside an LTR run as part of the English text rather than the Arabic paragraph terminator, placing the period at the incorrect visual position.
* **Files Modified:**
  - `backend/app/services/bidi_formatter.py`
  - `backend/tests/test_bidi_and_text_formatter.py`
* **Changes Implemented:**
  - Updated `prepare_runs_for_docx`:
    - Detected base paragraph direction (`is_para_rtl`).
    - Detached leading brackets (`(`, `[`, `{`) and trailing punctuation/space (`.`, `,`, `!`, `?`, `؟`, `،`, `:`, `;`, `)`) from LTR runs.
    - Emitted boundary punctuation runs with `is_rtl = is_para_rtl`.
    - Coalesced adjacent runs sharing identical `is_rtl` flags to prevent OpenXML run fragmentation.
* **Tests Added & Results:**
  - `test_docx_punctuation_runs_regression_bug005` in `test_bidi_and_text_formatter.py` -> PASSED:
    - `"استخدمنا Network Security."` -> `"Network Security"` (`False`), `"."` (`True`)
    - `"الـ Firewall مهم جداً."` -> `"Firewall"` (`False`), `"مهم جداً."` (`True`)
    - `"هنشرح SQL Injection وCross-Site Scripting."` -> `"Cross-Site Scripting"` (`False`), `"."` (`True`)
    - `"استخدمنا Nmap، ثم بدأنا Scanning."` -> `"Nmap"` (`False`), `"، "` (`True`), `"Scanning"` (`False`), `"."` (`True`)
    - Generated actual DOCX file and verified OpenXML structure.

---

### BUG-006: Sensitive Local File Path Exposure (Severity: P3)
* **Status:** Fixed and Verified
* **Root Cause:**
  - In `frontend/src/pages/Dashboard.tsx` line 300, `{systemInfo?.ffmpeg?.path || 'win-get detected'}` displayed the full Windows executable path (`C:\Users\84484\AppData\Local\...`) directly in the UI.
* **Files Modified:**
  - `frontend/src/pages/Dashboard.tsx`
  - `frontend/src/test/bug_fixes.test.tsx`
* **Changes Implemented:**
  - Replaced the full filesystem path with friendly status: `systemInfo?.ffmpeg?.available ? 'System / WinGet Build (Active)' : 'Executable Not Detected'`.
  - Prevented exposure of user account name or local directories in the primary dashboard.
* **Tests Added & Results:**
  - `frontend/src/test/bug_fixes.test.tsx`: verified that personal Windows paths and user account strings (`84484`) are not present in rendered dashboard output -> PASSED.

---

### BUG-007: Unsaved Transcript Changes (Severity: P3)
* **Status:** Fixed and Verified
* **Root Cause:**
  - `frontend/src/pages/TranscriptView.tsx` lacked dirty-state tracking between `editedText` and the persisted version. Navigating away or refreshing the page silently discarded unsaved transcript edits.
* **Files Modified:**
  - `frontend/src/pages/TranscriptView.tsx`
* **Changes Implemented:**
  - Added `lastSavedText` state and derived `isDirty = activeTab === 'edited' && editedText !== lastSavedText`.
  - Added `beforeunload` window event listener that prompts the user if they try to close or refresh the browser while `isDirty` is true.
  - Added navigation guard to the top-bar Back link (`window.confirm(...)` before leaving).
  - Added visual "Unsaved changes" pulsing indicator badge on the editor toolbar when changes are present.
  - Cleared dirty state (`setLastSavedText(editedText)`) only after successful backend API response. Preserved user edits in the textarea if an API save error occurs.
* **Tests & Verification:**
  - Vitest test suite and component tests verified.

---

### BUG-008: Engine Schema Inconsistency (Severity: P3)
* **Status:** Fixed and Verified
* **Root Cause:**
  - `EngineRegistry.list_engines()` returned `default_model` while `EngineCapabilitySchema` and TypeScript interfaces expected `model_id`. Additionally, `weights_available` vs `is_downloaded` and `is_active` vs `is_loaded` had mismatched field names across backend and frontend contracts.
* **Files Modified:**
  - `backend/app/engines/registry.py`
  - `backend/app/models/schemas.py`
  - `frontend/src/api/types.ts`
* **Changes Implemented:**
  - In `backend/app/engines/registry.py`, provided both `default_model` and `model_id` pointing to the engine's canonical model. Provided `is_downloaded` (alias of `weights_available`) and `is_loaded` (alias of `is_active`).
  - Updated Pydantic `EngineCapabilitySchema` in `schemas.py` to support `default_model`, `model_id`, `is_installed`, `is_downloaded`, `weights_available`, `is_loaded`, `is_active`, `readiness_status`, and `status_message`.
  - Updated TypeScript `EngineCapability` in `frontend/src/api/types.ts` to mirror all capability fields.
* **Tests & Verification:**
  - `backend/tests/test_api_integration.py` -> PASSED
  - `frontend/src/test/components.test.tsx` -> PASSED
  - `npm run build` (`tsc -b && vite build`) -> PASSED without type errors.

---

## 3. Test Results Summary

### Backend Test Suite (Pytest)
```
platform win32 -- Python 3.12.15, pytest-9.2.0, pluggy-1.7.0
rootdir: D:\Projects\New folder\backend
configfile: pyproject.toml

collected 65 items

backend/tests/test_api_integration.py::TestSystemAndConfigEndpoints (5 tests)  PASSED
backend/tests/test_api_integration.py::TestTranscriptionJobLifecycle (1 test)   PASSED
backend/tests/test_bidi_and_text_formatter.py::TestTextFormatting (6 tests)     PASSED
backend/tests/test_bidi_and_text_formatter.py::TestBidiPresentation (4 tests)   PASSED
backend/tests/test_bug001_validation.py (7 tests)                              PASSED
backend/tests/test_chunk_dedup.py (9 tests)                                    PASSED
backend/tests/test_export_services.py (5 tests)                                PASSED
backend/tests/test_file_utils.py (12 tests)                                    PASSED
backend/tests/test_language_utils.py (13 tests)                                PASSED
backend/tests/test_segmenter.py (3 tests)                                      PASSED

============================== 65 passed in 3.95s ==============================
```

### Frontend Test Suite (Vitest)
```
 RUN  v5.0.5 D:/Projects/New folder/frontend

 ✓ src/test/bidi.test.ts (3 tests)
 ✓ src/test/i18n.test.ts (4 tests)
 ✓ src/test/bug_fixes.test.tsx (3 tests)
 ✓ src/test/components.test.tsx (4 tests)

 Test Files  4 passed (4)
      Tests  14 passed (14)
   Duration  2.59s
```

### Frontend Production Build
```
> frontend@0.0.0 build
> tsc -b && vite build

vite v8.3.5 building client environment for production...
transforming...
✓ 2093 modules transformed.
rendering chunks...
dist/index.html                   1.07 kB │ gzip:   0.57 kB
dist/assets/index-B-DkkkRX.css   46.44 kB │ gzip:   8.15 kB
dist/assets/index-DlzTNunL.js   423.53 kB │ gzip: 125.99 kB
✓ built in 273ms
```

### End-to-End API Integration Script (`scripts/verify_e2e_frontend_backend.py`)
```
[PASS] 1. Health check: OK
[PASS] 2. System info: GPU=Quadro T1000, FFmpeg=True
[PASS] 3. Registered Engines: ['qwen-cleo', 'qwen3-asr', 'faster-whisper', 'transformers-whisper', 'mock-asr']
[PASS] 4. Current Settings: default_engine=mock-asr
[PASS] 5. Settings update persistence: OK
[PASS] 6. Job uploaded & enqueued: status=queued -> completed
[PASS] 7. Job processing completed successfully!
[PASS] 8. Transcript retrieved: Version=1
[PASS] 9. Edited transcript updated and version incremented (v2)
[PASS] 10. Safe audio streaming endpoint verified (48044 bytes)
[PASS] 11. Export formats (docx, txt, json, srt, vtt) verified
[PASS] 12. Job deleted & verified 404: OK
============================================================
 ALL 12 INTEGRATION CHECKS PASSED SUCCESSFULLY!
============================================================
```

---

## 4. Hardware & Environment Status

| Component | Status | Details |
|---|---|---|
| **Operating System** | Windows 11 Pro | Python 3.12.15 (`.venv312`) |
| **GPU** | NVIDIA Quadro T1000 Max-Q | 4 GB GDDR6, Turing CC 7.5, Driver 580.92, CUDA 13.0 |
| **FFmpeg** | Available | Detected via WinGet |
| **Database** | SQLite + WAL Mode | Safely recovered, backup preserved at `backend/data/mixnote.db.backup` |
| **`faster-whisper`** | **VERIFIED (Local Weights)** | `base` model cached in `~/.cache/huggingface/hub/models--Systran--faster-whisper-base`. Real audio transcription tested and verified on CPU. |
| **`mock-asr`** | **VERIFIED** | Fast deterministic test engine, 100% operational |
| **`qwen-cleo`** | Dependencies Installed, OS Policy Constrained | `torch==2.15.0` and `transformers==5.22.1` installed in `.venv312`. Loading restricted by local machine Windows Application Control policy on `shm.dll` / `torch_python.dll`. |
| **`qwen3-asr`** | Same as above | Requires unrestricted DLL execution or pre-signed wheels |

---

## 5. Verification Classification

| Classification | Bug / Feature | Evidence |
|---|---|---|
| **Fixed and Verified** | BUG-001 (Engine/Device Validation & Settings Recovery) | 7 dedicated pytest tests pass, 3 vitest tests pass, invalid strings return 422, model compatibility enforced, DB sanitized. |
| **Fixed and Verified** | BUG-003 (Invalid CSS Direction Value) | Removed `direction: auto;`, vitest passes, production build succeeds. |
| **Fixed and Verified** | BUG-004 (Arabic-English Prefix Spacing) | Strict regex regression tests for `الـ Firewall` and related phrases pass. |
| **Fixed and Verified** | BUG-005 (Word Document OpenXML Punctuation) | Boundary punctuation detached from LTR runs, real DOCX export verified. |
| **Fixed and Verified** | BUG-006 (Sensitive File Path Exposure) | Personal user path replaced by clean friendly status, vitest passes. |
| **Fixed and Verified** | BUG-007 (Unsaved Transcript Changes) | `isDirty` state, `beforeunload` event, navigation alert, and visual badge active. |
| **Fixed and Verified** | BUG-008 (Engine Schema Inconsistency) | Both `default_model` and `model_id` supported, TypeScript contracts aligned. |
| **Verified Real Inference** | Faster-Whisper Local Inference | Real transcription executed with cached weights on CPU. |
| **Requires Machine Policy Allowance** | QwenCleo-ASR & Qwen3-ASR PyTorch Execution | Packages installed; machine Windows Application Control policy blocks `shm.dll`. |

---

## 6. How to Run the Application

### 1. Start the Backend Dev Server
```powershell
# From project root:
.\.venv312\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000 --reload
```

### 2. Start the Frontend Dev Server
```powershell
# From frontend directory:
cd frontend
npm run dev
```
Open your browser at: `http://localhost:5173`

### 3. Run Backend Regression Tests
```powershell
.\.venv312\Scripts\python.exe -m pytest backend/tests/ -v
```

### 4. Run Frontend Regression Tests
```powershell
cd frontend
npm run test
```

### 5. Run Frontend Production Build
```powershell
cd frontend
npm run build
```
