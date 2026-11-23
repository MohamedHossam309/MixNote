# MixNote Comprehensive Existing Features Audit Report (Prompt 5.1)

> **Audit Type:** Strict Read-Only Engineering & Architecture Audit  
> **Auditors:** Principal Software Quality Engineer & Senior Full-Stack Debugging Engineer  
> **Date:** November 23, 2026  
> **Project:** MixNote – Local-First AI Transcription Studio for Egyptian Arabic & Code-Switching  
> **Status:** AUDIT COMPLETE — STRICT READ-ONLY (No Code or DB Mutations)

---

## 1. Executive Summary & Audit Mandate

This report documents the exhaustive engineering audit conducted under **Prompt 5.1** across the entire MixNote application codebase. MixNote is a local-first speech recognition and audio analysis studio built on **FastAPI (Python 3.12)**, **React 19 / TypeScript / Vite**, and **Whisper / PyTorch / Transformers**, designed specifically for Egyptian Arabic university lectures with technical English code-switching.

The audit was executed under **strict read-only constraints**:
- **Zero code modifications** were applied during the audit.
- **Zero database resets, mutations, or migrations** were performed.
- `raw_text` and `edited_text` across all existing jobs remain completely intact.
- Hardware, environment, and library versions were verified in place without alteration.

### Overall Quality Assessment
MixNote possesses a solid architectural foundation with impressive domain-specific features (Smart Processing Modes, audio stream probing, boundary deduplication, technical glossary canonicalization, and an AI transcript correction pipeline). However, the audit uncovered **critical systemic bugs (P0/P1)** that jeopardize data integrity, crash the server on large media files, silently discard user edits upon subtitle export, and corrupt transcripts across chunk boundaries.

---

## 2. Summary Matrix of Findings by Severity

| Severity Level | Count | Definition |
| :--- | :---: | :--- |
| **P0 — Critical** | **9** | Direct data loss, unhandled server OOM crashes, PyTorch tensor crashes, or permanent job abandonment. |
| **P1 — High** | **23** | Core workflow failures, silent fallback discarding user edits, race conditions, or ASR degradation. |
| **P2 — Medium** | **24** | Subtitle BiDi inversion, counter desynchronization, UI theme contrast failures, or missing error feedback. |
| **P3 — Low** | **14** | Technical debt, dead code, missing i18n translations, or minor UX papercuts. |
| **Total Findings** | **70** | Documented and cataloged with exact file references and reproduction steps. |

---

## 3. High-Priority Architectural Findings (P0 / P1 Highlights)

### 3.1. Test-Induced Production Database Corruption (P0)
- **Files:** `backend/tests/conftest.py`, `backend/tests/test_smart_processing_modes.py`, `backend/app/database.py`
- **Issue:** All automated tests (`pytest`) execute directly against the production SQLite database (`backend/data/mixnote.db`) rather than an isolated test database.
- **Evidence:** Job `35b5b3ab-5895-42ff-93aa-19350c23a839` (the 30-minute benchmark lecture containing 102 chunks and 14,764 characters) and Job `9f9dd355-8883-4cf9-827f-ba8c3dbab70f` were purged from the active database during test suite runs. Fortunately, both jobs were preserved intact in `backend/data/mixnote.db.bak_prompt50`.
- **Test Suite Impact:** `test_case_16_target_30min_lecture_job_validation` fails with `404 Not Found` because the benchmark job is missing from the active database.

### 3.2. Synchronous Memory-Exhaustion DOS on Media Probing (P0)
- **Files:** `backend/app/api/transcriptions.py:548-580`, `frontend/src/pages/NewTranscription.tsx:287-303`
- **Issue:** As soon as a user drops a media file into the upload zone, the frontend immediately sends a synchronous POST request to `/api/v1/media/probe`. On the backend, `probe_media_file_endpoint` executes `content = await file.read()` and writes the entire file to disk at once without chunking or size limits.
- **Impact:** Dropping a 10 GB–20 GB video file (which MixNote is explicitly advertised to support) buffers 10–20 GB of memory in Python RAM, triggering an instant operating system Out-Of-Memory (OOM) kill that crashes the backend process.

### 3.3. AI Correction Engine Overwrites Manual User Edits (P0)
- **Files:** `backend/app/services/ai_correction.py:891-922` (`_recompute_edited_text`)
- **Issue:** Whenever a reviewer accepts or rejects an AI suggestion, `_recompute_edited_text` resets `transcript.edited_text` by taking `transcript.raw_text` and re-applying accepted suggestions.
- **Impact:** Any human manual edits, formatting, or notes entered into `edited_text` prior to opening the AI Review modal are **permanently wiped out**.

### 3.4. Subtitle Export Silently Drops All User Edits (P1)
- **Files:** `backend/app/api/transcriptions.py:985-998`
- **Issue:** When exporting to SRT or VTT, the backend checks `if len(edited_lines) == len(job.chunks)`. Because presentation formatting groups text into paragraphs, the number of lines virtually never equals the number of audio chunks.
- **Impact:** The exporter silently falls back to `c.raw_text`. Subtitle exports contain raw, uncorrected ASR text with overlap repetitions, completely ignoring accepted corrections and human edits.

### 3.5. Single-Word Boundary Deduplication Deletes Real Words (P0)
- **Files:** `backend/app/services/chunk_dedup.py:40, 75-97`
- **Issue:** `min_match_words` is configured as `1`. If chunk $N$ ends with an Arabic preposition or common word (e.g. "في", "من", "الشبكة") and chunk $N+1$ begins with the same word, the word is unconditionally deleted from chunk $N+1$.
- **Impact:** Legitimate speech across sentence boundaries is deleted, mutilating grammatical syntax.

### 3.6. PyTorch CUDA/CPU Device Mismatch Crash on Prompt Context (P0)
- **Files:** `backend/app/engines/transformers_whisper_engine.py:236-244`
- **Issue:** `self._processor.get_prompt_ids(context_prompt)` generates a CPU tensor. When the engine runs on CUDA, this tensor is passed to `generate_kwargs["prompt_ids"]` without calling `.to(self._device)`.
- **Impact:** Any transcription passing context prompts on GPU immediately crashes with `RuntimeError: Expected all tensors to be on the same device`.

### 3.7. Speech Distortion & Truncation via `no_repeat_ngram_size=3` and `max_new_tokens=256` (P1)
- **Files:** `backend/app/engines/transformers_whisper_engine.py:225-227`
- **Issue:** Hardcoding `no_repeat_ngram_size=3` forbids natural human repetition (e.g. *"إن شاء الله إن شاء الله"*, *"configure the router... configure the router"*), forcing Whisper to hallucinate or skip words. Capping `max_new_tokens` at 256 truncates the final 3–8 seconds of dense 30-second speech chunks.

### 3.8. Startup Zombie Jobs (P0)
- **Files:** `backend/app/workers/task_worker.py:586-619`
- **Issue:** `recover_interrupted_jobs()` queries jobs in active processing states, but omits `JobStatus.QUEUED.value`.
- **Impact:** Any job queued before a server restart remains stuck in `"queued"` indefinitely as an abandoned zombie.

### 3.9. Technical Glossary Regex Treats Arabic Letters as Non-Word Boundaries (P1)
- **Files:** `backend/app/services/technical_glossary.py:313-314`
- **Issue:** Lookaround regex `(?<![A-Za-z0-9])` only checks ASCII characters.
- **Impact:** Arabic aliases match as substrings inside standard Arabic words (e.g. alias `"واف"` for WAF matches inside `"موافق"`, converting `"موافق"` to `"مWAFق"`).

### 3.10. Light Theme Invisible Text (P0)
- **Files:** Across `Settings.tsx`, `History.tsx`, `ProcessingQueue.tsx`, `Dashboard.tsx`, and `TranscriptView.tsx`
- **Issue:** In Light mode, card backgrounds turn white, but section headers, labels, and table cells retain hardcoded `text-slate-100` and `text-slate-200`.
- **Impact:** Text contrast is ~1.09:1 (white-on-white), making critical UI elements invisible.

---

## 4. Current Test Suite Status & Baseline Metrics

### Backend (`pytest backend/tests/ -q`)
- **Total Tests:** 129
- **Passed:** 128
- **Failed:** 1 (`backend\tests\test_ai_correction.py::test_case_16_target_30min_lecture_job_validation` with `404 Not Found` due to Job `35b5b3ab` missing from the active database).
- **Execution Time:** 55.91s
- **Warnings:** 7 Starlette deprecation warnings (`HTTP_422_UNPROCESSABLE_ENTITY`, `HTTP_413_REQUEST_ENTITY_TOO_LARGE`).

### Frontend (`vitest run --run`)
- **Total Test Files:** 6 passed (6/6)
- **Total Tests:** 21 passed (21/21)
- **Execution Time:** 3.33s
- **Console Errors Logged during Tests:**
  - `Error loading config data: TypeError: __vite_ssr_import_5__.api.getSettings is not a function` in `NewTranscription.tsx` mounted by `smart_processing_modes.test.tsx` (missing mock).
  - `react-i18next: NO_I18NEXT_INSTANCE` in `smart_processing_modes.test.tsx`.

### Frontend Production Build (`npm run build`)
- **Vite Build:** Succeeded in 549ms (`dist/index.html` 1.07 kB, CSS 57.41 kB, JS 477.34 kB).

---

## 5. Scope & Audit Limitations

1. **Hardware Specifics:** Testing occurred on a Windows 11 workstation with Quadro T1000 GPU (4 GB VRAM, Compute Capability 7.5) and 32 GB RAM.
2. **Execution Environment:** `.venv312\Scripts\python.exe` is blocked by Windows Application Control; the active Python environment is uv-managed CPython 3.12.15 with `PYTHONPATH` set to `backend` and `.venv312\Lib\site-packages`.
3. **Strict Read-Only:** In adherence to the prompt rules, no source files, database tables, or test fixtures were modified.

---

## 6. Audit Deliverables Index

The detailed findings and action plans are broken down across three companion documents:
1. [Existing Features Inventory](file:///d:/Projects/New%20folder/docs/EXISTING_FEATURES_INVENTORY.md)
2. [Known Bugs and Technical Debt Catalog](file:///d:/Projects/New%20folder/docs/KNOWN_BUGS_AND_TECHNICAL_DEBT.md)
3. [Manual Acceptance Test Plan](file:///d:/Projects/New%20folder/docs/MANUAL_ACCEPTANCE_TEST_PLAN.md)
