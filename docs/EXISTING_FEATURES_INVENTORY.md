# MixNote Existing Features Inventory

> **Document Status:** Comprehensive Codebase Inventory (Prompt 5.1)  
> **Date:** November 23, 2026  
> **Scope:** Complete mapping of all implemented features, backend routes, services, models, and UI pages.

---

## 1. Feature Matrix & Subsystem Overview

| Subsystem | Implemented Capabilities | Primary Backend Files | Primary Frontend Files | Operational Status |
| :--- | :--- | :--- | :--- | :--- |
| **Media Ingestion & Probing** | Single-file upload, 20GB chunked upload, FFprobe deep probe, multi-stream track selector | `app/api/uploads.py`, `app/utils/ffmpeg_utils.py`, `app/services/storage_manager.py` | `pages/NewTranscription.tsx`, `components/upload/*` | **Working with critical P0/P1 edge cases** (OOM on `/media/probe`, chunk append concurrency) |
| **Smart Processing Modes** | Mode A: Transcript Only<br>Mode B: Audio Only<br>Mode C: Audio & Transcript | `app/workers/task_worker.py:225-325`, `app/models/schemas.py` | `pages/NewTranscription.tsx:1030-1090`, `pages/ProcessingQueue.tsx` | **Functional** (Mode C has double lossy transcoding flaw) |
| **Audio Extraction & Deliverables** | 16kHz mono WAV extraction, MP3 (192k CBR), AAC, FLAC, M4A, multi-track stream extraction | `app/utils/ffmpeg_utils.py:165-225`, `app/workers/task_worker.py` | `pages/NewTranscription.tsx`, `pages/History.tsx` | **Functional** (Stream index resolution bug for track 1) |
| **Audio Segmentation & VAD** | FFmpeg `silencedetect` pause-snapping, fixed-window fallback, overlap buffers | `app/services/segmenter.py` | N/A (Backend worker) | **Working** (No true neural VAD; silence-snapping re-sliced by overlap) |
| **ASR Transcription Core** | Transformers Whisper with Egyptian Arabic model, Faster-Whisper wrapper, Engine Registry | `app/engines/transformers_whisper_engine.py`, `app/engines/registry.py` | `pages/NewTranscription.tsx`, `pages/Settings.tsx` | **Working** (`prompt_ids` CPU/CUDA crash; `no_repeat_ngram_size=3` distorts speech) |
| **Boundary Deduplication** | Cross-chunk text deduplication, normalization, exact suffix/prefix trimming | `app/services/chunk_dedup.py` | N/A (Backend worker) | **Flawed** (`min_match_words=1` deletes real words; no fuzzy matching) |
| **Presentation Formatting** | Presentation cleanup (`format_clean`), Verbatim transcription (`format_verbatim`), Arabic punctuation | `app/services/text_formatter.py` | `pages/TranscriptView.tsx` | **Functional** |
| **Transcript Viewer & Editor** | Raw view, formatted view, editable textarea, word/char count, audio-chunk sync, search | `app/api/transcriptions.py:290-380` | `pages/TranscriptView.tsx` | **Working** (Lacks autosave; manual edits wiped on AI correction review) |
| **Technical Glossary Engine** | 50+ cybersecurity terms, canonical Arabic/English casing, regex token matching, batch replacement | `app/services/technical_glossary.py`, `app/api/transcriptions.py:650-735` | `pages/TranscriptView.tsx:940-1020` | **Working** (Lookaround treats Arabic as boundary; conflicts with AI correction) |
| **AI Correction Engine** | Rule provider (Egyptian/cybersecurity patterns), Dictionary provider, Ollama provider stub, Suggestion review | `app/services/ai_correction.py`, `app/api/transcriptions.py:740-910` | `pages/TranscriptView.tsx:1030-1250` | **Flawed** (Ollama is stub; `_recompute_edited_text` wipes manual edits; revert broken) |
| **Document & Subtitle Export** | TXT, DOCX (native OpenXML RTL), JSON, SRT subtitles, VTT subtitles | `app/export/*`, `app/api/transcriptions.py:920-1015` | `pages/TranscriptView.tsx:375-410` | **Flawed** (SRT/VTT drops edits on line mismatch; overlap timing bug) |
| **Task Queue & Job Lifecycle** | SQLite-backed job queue, background worker thread, pause/resume, cancel, restart recovery | `app/workers/task_worker.py`, `app/models/db_models.py` | `pages/ProcessingQueue.tsx`, `pages/Dashboard.tsx` | **Working** (Restart ignores `queued` jobs; worker thread dies on loop error) |
| **System Hardware Monitoring** | Win32 RAM/CPU queries, GPU `nvidia-smi` queries, model idle auto-unload watchdog | `app/utils/system_info.py`, `app/engines/registry.py:365-395` | `pages/Dashboard.tsx`, `components/layout/Navbar.tsx` | **Working on Windows** (Hardcoded to Windows; synchronous `nvidia-smi` latency) |
| **Bilingual Localization (i18n)** | Arabic (RTL) and English (LTR) complete catalog, language toggle | `app/main.py` | `i18n/*`, `components/layout/Navbar.tsx` | **Functional** (Several hardcoded strings bypass i18n) |
| **UI Theme Modes** | Modern Dark (slate-900) & Modern Light | N/A | `tailwind.config.js`, all components | **Severe Light theme contrast bug** (invisible text on white cards) |

---

## 2. Comprehensive API Route Catalog

### Transcription Management (`/api/v1/transcriptions`)
- `POST /transcriptions` — Multipart media upload and job creation.
- `GET /transcriptions` — Paginated list of jobs with filtering and stats.
- `GET /transcriptions/{job_id}` — Job status, chunk counts, error messages, and stage details.
- `DELETE /transcriptions/{job_id}` — Delete job and uploaded media from disk.
- `POST /transcriptions/{job_id}/cancel` — Immediate job cancellation flag.
- `POST /transcriptions/{job_id}/pause` — Safe job pause at chunk boundary.
- `POST /transcriptions/{job_id}/resume` — Resume paused or failed job.
- `GET /transcriptions/{job_id}/transcript` — Retrieve raw text, formatted text, and edited text.
- `PUT /transcriptions/{job_id}/transcript` — Update manual edited text and bump version.
- `GET /transcriptions/{job_id}/chunks` — Retrieve all acoustic chunks and timing metadata.
- `GET /transcriptions/{job_id}/export` — Download transcript in TXT, DOCX, JSON, SRT, or VTT.
- `GET /transcriptions/{job_id}/audio` — Stream extracted 16kHz WAV or audio deliverable.
- `GET /transcriptions/{job_id}/media` — Stream original uploaded video/audio file.
- `POST /transcriptions/{job_id}/glossary/apply` — Apply technical glossary replacements to `edited_text`.
- `WS /ws/transcriptions/{job_id}` — Real-time progress updates via WebSocket.

### AI Transcript Correction Engine (`/api/v1/transcriptions/{job_id}/corrections`)
- `POST /transcriptions/{job_id}/correct` — Start an AI correction run (rule-based, dictionary, or ollama).
- `GET /transcriptions/{job_id}/corrections` — List all correction runs for a job.
- `GET /transcriptions/{job_id}/corrections/{run_id}` — Get correction run details and summary statistics.
- `GET /transcriptions/{job_id}/corrections/{run_id}/suggestions` — Paginated list of suggestions with filters.
- `POST /transcriptions/{job_id}/corrections/{run_id}/suggestions/{suggestion_id}/accept` — Accept single suggestion.
- `POST /transcriptions/{job_id}/corrections/{run_id}/suggestions/{suggestion_id}/reject` — Reject single suggestion.
- `POST /transcriptions/{job_id}/corrections/{run_id}/accept-all` — Batch accept all suggestions.
- `POST /transcriptions/{job_id}/corrections/{run_id}/reject-all` — Batch reject all suggestions.
- `POST /transcriptions/{job_id}/corrections/{run_id}/revert` — Revert correction run back to raw text.

### Resumable Chunked Uploads (`/api/v1/uploads`)
- `POST /uploads/sessions` — Initialize 20GB resumable chunked upload session.
- `PUT /uploads/sessions/{session_id}/chunks/{chunk_index}` — Upload individual binary slice.
- `POST /uploads/sessions/{session_id}/finalize` — Reassemble chunks and spawn transcription job.
- `GET /uploads/sessions/{session_id}` — Check uploaded chunk status and progress.
- `DELETE /uploads/sessions/{session_id}` — Cancel session and clean up `.part` file.
- `POST /uploads/sessions/{session_id}/probe` — Probe media properties of in-progress upload.

### Media Probing (`/api/v1/media`)
- `POST /media/probe` — FFprobe inspection of uploaded file (duration, streams, codecs, bitrates).

### Engine & Hardware Management (`/api/v1/models` & `/api/v1/engines`)
- `GET /engines` — List registered ASR engines and their capabilities.
- `GET /models/status` — Currently loaded engine, GPU VRAM usage, and idle timer status.
- `POST /models/unload` — Manually release loaded ASR model and free VRAM.

### System Configuration & Health (`/api/v1/settings` & `/api/v1/health`)
- `GET /health` — Simple service heartbeat.
- `GET /system-info` — Hardware statistics (GPU name, VRAM, RAM, CPU load, compute device).
- `GET /settings` — Application configuration (default engine, model, export format).
- `PUT /settings` — Update configuration settings in database.

---

## 3. Database Schema Inventory (`mixnote.db`)

### 1. `transcription_jobs`
- **Primary Key:** `id` (UUID string)
- **Metadata:** `original_filename`, `internal_filename`, `file_path`, `file_size` (Integer - issue BUG-019), `duration_seconds`, `media_type`.
- **Engine Config:** `selected_engine`, `selected_model`, `selected_device`, `selected_mode`, `processing_mode`, `resource_profile`, `selected_audio_stream_index`.
- **State:** `status` (`queued`, `validating`, `extracting_audio`, `segmenting`, `loading_model`, `transcribing`, `assembling`, `formatting`, `completed`, `failed`, `cancelled`, `paused`), `progress_percentage`, `current_stage`, `error_message`.
- **Counters & Timestamps:** `total_chunks`, `completed_chunks`, `failed_chunks`, `created_at`, `started_at`, `completed_at`, `updated_at`.
- **Deliverables:** `output_audio_path`, `output_audio_format`, `output_audio_size`.

### 2. `audio_chunks`
- **Primary Key:** `id` (UUID string)
- **Foreign Key:** `job_id` -> `transcription_jobs.id` (ON DELETE CASCADE)
- **Columns:** `chunk_index`, `start_time`, `end_time`, `audio_path`, `status` (`pending`, `processing`, `completed`, `failed`), `raw_text`, `error_message`, `retry_count`, `created_at`, `processed_at`.

### 3. `transcripts`
- **Primary Key:** `id` (UUID string)
- **Foreign Key:** `job_id` -> `transcription_jobs.id` (ON DELETE CASCADE)
- **Columns:** `raw_text` (immutable), `formatted_text` (presentation clean/verbatim), `edited_text` (user/AI working copy), `version`, `created_at`, `updated_at`.

### 4. `upload_sessions`
- **Primary Key:** `id` (UUID string)
- **Columns:** `original_filename`, `file_size_bytes` (BigInteger), `chunk_size_bytes`, `total_chunks`, `uploaded_chunks`, `uploaded_bytes`, `part_file_path`, `status`, `expires_at`, etc.

### 5. `correction_runs`
- **Primary Key:** `id` (UUID string)
- **Foreign Key:** `job_id` -> `transcription_jobs.id` (ON DELETE CASCADE)
- **Columns:** `provider`, `model_name`, `model_version`, `status`, `total_suggestions`, `accepted_count`, `rejected_count`, `applied_count`, `reverted`, `processing_time_seconds`, `peak_ram_mb`, `peak_cpu_percent`.

### 6. `correction_suggestions`
- **Primary Key:** `id` (UUID string)
- **Foreign Keys:** `run_id` -> `correction_runs.id`, `job_id` -> `transcription_jobs.id`
- **Columns:** `chunk_index`, `chunk_id`, `original_text`, `suggested_text`, `category`, `explanation`, `confidence`, `requires_audio_review`, `status` (`pending`, `accepted`, `rejected`), `start_char`, `end_char`, `audio_start_time`, `audio_end_time`.

### 7. `application_settings`
- **Primary Key:** `id` (Integer)
- **Columns:** `default_engine`, `default_model`, `preferred_device`, `default_transcription_mode`, `default_export_format`, `ffmpeg_path`, `data_directory`. (Note: partially decoupled from runtime `get_settings()`).
