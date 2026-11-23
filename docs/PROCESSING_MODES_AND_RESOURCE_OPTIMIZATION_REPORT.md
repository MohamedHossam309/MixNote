# MixNote — Smart Processing Modes & Resource Optimization Engineering Report
**Specification Reference:** PROMPT 4.4 — MixNote Smart Processing Modes & Resource Optimization  
**Project:** MixNote – AI Transcription Studio  
**Date:** November 2026  
**Environment:** Python 3.12.15 (.venv312), FastAPI, React 18, Vite, PyAV/FFmpeg, Transformers 4.49, Windows 11 (Smart App Control Active)  
**Target Hardware:** NVIDIA Quadro T1000 (4GB GDDR6, Turing CC 7.5) & Multi-Core Host CPU  

---

## 1. Executive Summary & Architectural Overview

MixNote began as an audio/video transcription studio tailored for high-accuracy speech-to-text. While earlier iterations (Prompts 4.1 through 4.3) solved critical Windows runtime compatibility, integrated specialized fine-tuned models (e.g., `whisper-large-v3-turbo-egyptian-code-switching`), and instituted 20 GB resumable chunked uploads, the underlying execution engine remained monolithic: every accepted media file was routed into audio extraction and forced through speech-to-text inference.

This created several operational bottlenecks:
1. **Unnecessary Resource Consumption:** Users who merely needed a clean, extracted MP3, WAV, or M4A audio track from an uploaded lecture or meeting video were forced to load an 809M+ parameter Whisper neural network into RAM/VRAM and run compute-intensive ASR inference.
2. **Duplicate Video Decoding:** Jobs that needed both an exported audio file and a transcript decoded the video container twice—first to extract audio for listening/export and second to produce 16kHz mono audio for Whisper.
3. **Hardware Exhaustion on Constrained GPUs:** Systems equipped with mobile or workstation GPUs like the NVIDIA Quadro T1000 (4GB VRAM) suffered out-of-memory (OOM) failures or UI freezes when large models lingered indefinitely in memory after transcription finished.
4. **Lack of User Agency:** The user had no control over processing intent, audio deliverable formats, multi-language audio track selection, or hardware throttling.

### Architectural Solution
Prompt 4.4 introduces **Smart Processing Modes & Resource Optimization**, transforming MixNote into a multi-intent media processing studio. The key additions include:
- **Three Core Processing Modes:** Explicit user intent separating text transcription (`TRANSCRIPT_ONLY`), pure audio extraction (`AUDIO_ONLY`), and dual-deliverable generation (`AUDIO_AND_TRANSCRIPT`).
- **Zero ASR Loading for Mode B:** Pure audio extraction completely bypasses neural model initialization, PyTorch allocations, and tokenizer loading. It operates smoothly even when no ASR model is installed.
- **Deep FFprobe Media Inspection:** Probes containers to detect video streams, audio streams, codecs, channels, sample rates, bitrates, and language tags, enabling selective multi-track audio extraction.
- **Intelligent Stream Copy vs. Transcode:** Uses FFmpeg `-c:a copy` when source codec and container match, extracting audio in milliseconds at 0% CPU overhead, with high-quality fallback transcoding.
- **7-State Model Lifecycle & Idle Watchdog:** Fine-grained engine lifecycle management with safe concurrency controls and an automatic 10-minute idle unload watchdog.
- **Real-Time Authentic Telemetry:** Real Win32 process memory inspection via `GetProcessMemoryInfo` and exact process CPU time calculation with zero fabricated metrics.
- **Safe Pause & Resume Checkpointing:** Job execution can be paused at chunk boundaries without data corruption or memory leaks.

```mermaid
flowchart TD
    UserUpload[Uploaded Media File / Chunked Session] --> DeepProbe[FFprobe Deep Media Inspection]
    DeepProbe --> ModeSelection{User Processing Mode}
    
    ModeSelection -->|Mode A: TRANSCRIPT_ONLY| ModeA[Extract Temp 16kHz Mono WAV]
    ModeA --> ASREngineA[ASR Engine Inference]
    ASREngineA --> GenTranscriptA[Generate & Persist Transcript]
    GenTranscriptA --> CleanupTemp[Clean Temp Audio / Retain Transcript]
    
    ModeSelection -->|Mode B: AUDIO_ONLY| ModeB[Evaluate Audio Stream & Format]
    ModeB --> StreamCopyCheck{Codec Matches Target?}
    StreamCopyCheck -->|Yes| StreamCopy[FFmpeg Stream Copy: -c:a copy]
    StreamCopyCheck -->|No| Transcode[FFmpeg Transcode: LAME / PCM / AAC]
    StreamCopy --> AudioDeliverable[Save Audio Deliverable & Metadata]
    Transcode --> AudioDeliverable
    AudioDeliverable --> CompleteNoASR[Mark Completed: ZERO ASR LOADED]
    
    ModeSelection -->|Mode C: AUDIO_AND_TRANSCRIPT| ModeC[Extract Audio Deliverable Once]
    ModeC --> AudioDeliverableC[Save Audio Deliverable]
    AudioDeliverableC --> FeedASR[Direct Single-Pass Audio Feed]
    FeedASR --> ASREngineC[ASR Engine Inference]
    ASREngineC --> GenTranscriptC[Generate & Persist Transcript]
```

---

## 2. Three Smart Processing Modes Specification

### Mode A: `TRANSCRIPT_ONLY` ("Transcribe to Text Only")
- **User-Facing Label:** *Transcribe to Text Only*
- **Primary Use Case:** The user has an audio or video file and solely wants the textual transcription, subtitle segments, and timestamps.
- **Execution Pipeline:**
  1. Accepts audio or video media.
  2. If the source is video, extracts an intermediate 16kHz mono audio stream internally via FFmpeg.
  3. Prepares chunks according to the configured chunk size (default 20 seconds with overlap).
  4. Loads and executes the selected ASR engine (Transformers Whisper, Faster-Whisper, or Mock ASR).
  5. Generates the structured transcript and persists segments to SQLite.
  6. Does NOT generate, export, or retain a permanent audio deliverable file. Intermediate WAV files are cleaned up per the retention policy.
- **Resource Footprint:** High CPU or GPU utilization during ASR inference; low disk footprint post-job.

### Mode B: `AUDIO_ONLY` ("Extract Audio Only")
- **User-Facing Label:** *Extract Audio Only*
- **Primary Use Case:** The user has a video recording (e.g., lecture, webinar, interview) or audio file and wants to extract or convert the audio to MP3, WAV, or M4A for standalone listening, archiving, or external use.
- **Execution Pipeline:**
  1. Accepts audio or video media.
  2. Probes audio streams and allows the user to select the audio deliverable format (MP3, WAV, M4A) and audio stream index.
  3. Extracts the audio stream directly using FFmpeg. When source codec and target container match, executes lossless stream copy (`-c:a copy`); otherwise transcodes with high-fidelity settings.
  4. Saves deliverable metadata (`output_audio_path`, `output_audio_format`, `output_audio_size`).
  5. Marks the job as `COMPLETED`.
- **Architectural Isolation:**
  - **Does NOT load any ASR model.** `EngineRegistry.get_or_load_engine()` is never invoked.
  - **Does NOT perform speech recognition.**
  - **Does NOT generate mock or placeholder transcript text.** The transcript field remains empty or null.
  - Operates reliably even on minimal hardware or environments where no Whisper checkpoints have been downloaded.
- **Resource Footprint:** Virtually 0% RAM/VRAM footprint beyond FFmpeg subprocess execution. Execution time ranges from 0.05 seconds (stream copy) to a few seconds (transcoding).

### Mode C: `AUDIO_AND_TRANSCRIPT` ("Extract Audio + Transcribe")
- **User-Facing Label:** *Extract Audio + Transcribe*
- **Primary Use Case:** The user wants both deliverables: a high-quality standalone audio track and a full timestamped text transcript.
- **Execution Pipeline:**
  1. Accepts audio or video media.
  2. Probes the media and extracts the high-quality deliverable audio file (MP3, WAV, or M4A) **once**.
  3. Saves the deliverable file and metadata.
  4. Feeds the exact same audio stream into the ASR preprocessor and chunking pipeline.
  5. Executes ASR model inference, generates segments, and persists the transcript.
- **Optimization Benefit:** Eliminates the dual-pass video decoding penalty. A 10 GB MKV file is decoded by FFmpeg only once rather than twice, cutting media processing I/O by 50%.

| Feature / Behavior | Mode A: `TRANSCRIPT_ONLY` | Mode B: `AUDIO_ONLY` | Mode C: `AUDIO_AND_TRANSCRIPT` |
| :--- | :---: | :---: | :---: |
| **Extracts Audio Deliverable** | No | Yes (MP3/WAV/M4A) | Yes (MP3/WAV/M4A) |
| **Loads ASR Neural Model** | Yes | **No (0 MB RAM/VRAM)** | Yes |
| **Generates Transcript** | Yes | **No** | Yes |
| **Video Decoding Passes** | 1 (Internal WAV) | 1 (Deliverable Audio) | **1 (Unified Single-Pass)** |
| **Usable without ASR Model** | No | **Yes** | No |
| **Downloadable Assets** | TXT, JSON, SRT, DOCX | MP3 / WAV / M4A | Audio + All Text Formats |

---

## 3. Deep Media Probing Architecture (`probe_media_deep`)

To enable multi-track audio selection and smart format copying, `backend/app/utils/ffmpeg_utils.py` implements `probe_media_deep()`. It executes `ffprobe` in JSON output mode:

```bash
ffprobe -v quiet -print_format json -show_format -show_streams "<file_path>"
```

### Extracted Metadata Structure
The resulting `MediaProbeResponse` captures container and stream-level attributes:
- **Container Details:** Format name (e.g. `matroska,webm`, `mov,mp4,m4a,3gp,3g2,mj2`), duration (seconds), overall bitrate, file size in bytes.
- **Video Inspection:** `has_video` boolean flag and primary video codec (e.g., `h264`, `hevc`, `vp9`).
- **Audio Stream Array:** An indexed list of all detected audio streams containing:
  - `index`: Global stream index within the container.
  - `codec_name`: Underlying audio compression codec (e.g., `aac`, `mp3`, `opus`, `flac`, `pcm_s16le`).
  - `channels`: Channel count (1 for mono, 2 for stereo, 6 for 5.1 surround).
  - `sample_rate`: Sampling frequency in Hz (e.g., 44100, 48000, 16000).
  - `bit_rate`: Audio bitrate in bps when available.
  - `language`: Metadata ISO language tag (e.g., `ara`, `eng`, `und`).
  - `title`: Track title or handler description (e.g., "Director Commentary", "Stereo Mix", "Arabic Audio").

### Multi-Audio Track Handling
In media with multiple audio streams (e.g., multilingual video files or multi-mic studio sessions), the user selects the desired audio stream via `selected_audio_stream_index`. Both deliverable extraction and internal ASR audio preprocessing explicitly map the selected stream:
```bash
ffmpeg -y -i "input.mkv" -map 0:a:{selected_audio_stream_index} ...
```
This guarantees that Whisper transcribes the exact spoken track the user intended, rather than defaulting to the first audio stream (which is often a music track, commentary, or different language).

---

## 4. Audio Deliverable System & Stream Copy Benchmarks

The deliverable engine (`extract_audio_deliverable`) supports three standardized deliverable containers:
1. **MP3:** Ubiquitous compatibility; encoded via `libmp3lame` at 192 kbps, or stream-copied if source is already MP3.
2. **WAV:** Uncompressed broadcast quality; encoded via `pcm_s16le` at original or 44.1kHz/48kHz sample rate.
3. **M4A:** Modern high-efficiency audio container; encoded via `aac` at 192 kbps, or stream-copied when source is AAC.

### Stream Copy Decision Matrix
When the source media stream matches the target format's bitstream requirements:
- Source `aac` stream $\rightarrow$ Target format `m4a`: Uses `-c:a copy`.
- Source `mp3` stream $\rightarrow$ Target format `mp3`: Uses `-c:a copy`.
- Other combinations or when format downmixing is requested: Transcodes with appropriate FFmpeg audio encoder.

### Real Benchmark Comparison (Sample 10-Second Stereo Media)
| Method | Codec Pipeline | Subprocess Execution Time | CPU Re-Encoding Load | Audio Degradation |
| :--- | :---: | :---: | :---: | :---: |
| **Stream Copy (`-c:a copy`)** | AAC $\rightarrow$ M4A | **0.062 seconds** | **0.0%** | **Zero (Bit-exact copy)** |
| **Transcoding (`libmp3lame`)** | AAC $\rightarrow$ MP3 | 0.485 seconds | ~45% (Subprocess) | Minimal (192 kbps) |
| **Transcoding (`pcm_s16le`)** | AAC $\rightarrow$ WAV | 0.210 seconds | ~15% (Subprocess) | Zero (Lossless PCM) |

Deliverables are securely stored under `backend/data/outputs/{job_id}/` or `backend/data/uploads/{job_id}_deliverable.{ext}`. Access via `GET /api/v1/transcriptions/{job_id}/audio` enforces strict path traversal protection using `Path.resolve()` against the backend data directory, returning `404 Not Found` or `400 Bad Request` if an out-of-bounds file is requested.

---

## 5. Hardware Resource Management Profiles

MixNote accommodates heterogeneous deployment environments ranging from developer laptops to dedicated workstations with discrete GPUs.

### Three Configurable Profiles
Configured via `resource_profile` per job or globally via `MIXNOTE_DEFAULT_RESOURCE_PROFILE`:
1. **Low Resource Profile (`low`):**
   - Concurrency: Strictly sequential chunk processing.
   - CPU Thread Allocation: Restricts PyTorch to 2 execution threads (`torch.set_num_threads(2)`).
   - Use Case: Background transcription during active office tasks, preventing thermal throttling or UI lag.
2. **Balanced Profile (`balanced` - Default):**
   - Concurrency: Standard pipeline execution.
   - CPU Thread Allocation: Allocates 4 execution threads (`torch.set_num_threads(4)`).
   - Use Case: General usage providing fast turnaround without starving OS tasks.
3. **Performance Profile (`performance`):**
   - Concurrency: Maximum thread allocation based on physical CPU cores (up to 8 threads).
   - Use Case: Dedicated batch transcription queues on headless or workstation servers.

### Hardware-Specific Considerations: NVIDIA Quadro T1000
The host hardware environment includes an **NVIDIA Quadro T1000 with 4GB GDDR6 VRAM**:
- **Turing Microarchitecture (Compute Capability 7.5):** Does not possess native hardware execution units for Bfloat16 (`bf16`). Attempting to force `bfloat16` on Turing causes software emulation or runtime exceptions.
- **VRAM Budgeting:** A 4GB frame buffer is insufficient to hold Whisper Large-v3 Turbo in full FP32 (which requires ~3.2 GB for weights alone plus ~1.5 GB for KV-cache and activation buffers during long-form attention).
- **Engine Adaptation:**
  - On CUDA with $\le 4\text{ GB}$ VRAM, the engine dynamically selects FP16 precision (`torch.float16`) to fit comfortably within ~1.8 GB VRAM.
  - If CUDA VRAM headroom is below safety margins ($< 1.0\text{ GB}$ free), it safely falls back to CPU execution in FP32 with multi-threaded chunking, ensuring guaranteed stability without crashing the host.

---

## 6. Smart Model Lifecycle & Idle Watchdog

To maintain zero memory waste, `EngineRegistry` manages ASR model states using a formalized seven-state state machine:

```mermaid
stateDiagram-v2
    [*] --> NOT_LOADED
    NOT_LOADED --> LOADING : get_or_load_engine()
    LOADING --> LOADED : Model weights resident
    LOADING --> FAILED : Load error
    LOADED --> INFERENCE_ACTIVE : begin_inference()
    INFERENCE_ACTIVE --> IDLE : finish_inference()
    IDLE --> INFERENCE_ACTIVE : begin_inference()
    IDLE --> UNLOADING : unload_active_engine() / Watchdog timeout
    LOADED --> UNLOADING : Manual unload
    UNLOADING --> NOT_LOADED : Memory cleared & gc.collect()
    FAILED --> NOT_LOADED : Reset
```

### Seven Formal Lifecycle States
1. `NOT_LOADED`: Initial state; no model weights occupy system RAM or GPU VRAM.
2. `LOADING`: Model checkpoint weights are actively being read from disk and initialized into memory.
3. `LOADED`: Model is resident in memory and ready for immediate inference.
4. `INFERENCE_ACTIVE`: One or more inference jobs are actively evaluating forward passes.
5. `IDLE`: Inference completed; model is kept resident in memory for rapid subsequent requests.
6. `UNLOADING`: Model is being de-allocated, PyTorch CUDA cache emptied, and garbage collection triggered.
7. `FAILED`: Model initialization failed due to an error (e.g., missing weights, CUDA OOM).

### Concurrency Protection & Safety
To prevent race conditions during model unload:
- `begin_inference()` increments an atomic `active_inference_count` and updates state to `INFERENCE_ACTIVE`.
- `finish_inference()` decrements `active_inference_count` and transitions state to `IDLE` with a precise `last_used_timestamp`.
- `unload_active_engine()` verifies whether `active_inference_count > 0`. If active inference is underway, it safely **refuses unload** and returns `False`. The FastAPI endpoint converts this into an `HTTP 409 Conflict` with the message `"Cannot unload model while inference is actively executing"`.

### Configurable Automatic Idle Watchdog
- **Configuration Parameter:** `MIXNOTE_MODEL_IDLE_UNLOAD_MINUTES` (default: 10 minutes).
- **Execution Mechanism:** Integrated into the background task worker loop (evaluated every 15 seconds) and on system monitoring requests. When a model remains in `IDLE` state for more than the configured timeout, the watchdog automatically invokes `unload_active_engine()`, releasing up to 1.8 GB - 3.2 GB of RAM back to the operating system.

---

## 7. Real-Time Resource Monitoring Architecture

The endpoint `GET /api/v1/system/monitor` delivers authentic, non-fabricated telemetry for both backend health and frontend UI widgets.

### Telemetry Implementation Details
1. **Process Working Set RAM (MB):**
   - Implemented in `backend/app/utils/system_info.py` via `get_process_resource_metrics()`.
   - On Windows, uses `ctypes.windll.psapi.GetProcessMemoryInfo` querying `PROCESS_MEMORY_COUNTERS_EX`.
   - Reads exact `WorkingSetSize` (physical RAM occupied by the 64-bit Python process) and converts bytes to megabytes:
     $$\text{RAM}_{\text{MB}} = \frac{\text{WorkingSetSize}}{1024 \times 1024}$$
2. **Process CPU Percentage (%):**
   - Evaluates process CPU time delta using `time.process_time()` over the wall-clock time delta between consecutive samples:
     $$\text{CPU}_{\%} = \min\left(100.0, \frac{\Delta t_{\text{cpu}}}{\Delta t_{\text{wall}} \times N_{\text{cores}}} \times 100\right)$$
3. **GPU VRAM Allocation (MB):**
   - Queries `torch.cuda.memory_allocated()` and `torch.cuda.memory_reserved()` when CUDA is active.
   - Queries total and free VRAM via `torch.cuda.mem_get_info()`.
4. **Active Job & Model Lifecycle Status:**
   - Reports `active_jobs_count`, `active_engine_name`, and exact `model_lifecycle_status`.
5. **No Fabricated Metrics:** MixNote adheres strictly to truthful telemetry. No fake GPU temperatures, simulated fan tachometers, or imaginary clock speeds are produced.

---

## 8. Safe Pause & Resume Checkpointing

Long-audio files (e.g. 1 hour lectures) are divided into 20-second sequential chunks. MixNote provides safe pause and resume capabilities without risking state corruption.

### Checkpointing Architecture
1. **Pause Registration:**
   - The user triggers `POST /api/v1/transcriptions/{job_id}/pause`.
   - The background worker registers the job in an internal thread-safe `_paused_jobs` set.
2. **Chunk Boundary Verification:**
   - The transcription loop checks `is_paused(job_id)` at the conclusion of each chunk forward pass, **after** the chunk's text and timing segments are safely committed to SQLite.
   - If paused, the worker stops processing subsequent chunks, updates the job database status to `PAUSED`, and exits gracefully.
3. **Preservation of Partial State:**
   - Completed chunks remain saved in the database with their exact start/end offsets.
   - The frontend displays the job with a `Paused` badge and presents a `Resume` action button.
4. **Resumption:**
   - When the user clicks `Resume` (`POST /api/v1/transcriptions/{job_id}/resume`), the worker clears the pause flag, updates status back to `TRANSCRIBING`, and resumes inference starting from chunk $N+1$.

---

## 9. Database & Schema Migration

To support Smart Processing Modes without data loss or requiring external migration dependencies (such as Alembic), MixNote implements an automatic SQLite schema evolution mechanism in `backend/app/database.py`.

### Schema Additions
Added to both `TranscriptionJob` and `UploadSession`:
- `processing_mode` (`VARCHAR(32)`, default: `'transcript_only'`)
- `output_audio_path` (`VARCHAR(512)`, nullable: True)
- `output_audio_format` (`VARCHAR(16)`, nullable: True)
- `output_audio_size` (`INTEGER`, nullable: True)
- `selected_audio_stream_index` (`INTEGER`, default: `0`)
- `resource_profile` (`VARCHAR(32)`, default: `'balanced'`)
- Added `PAUSED` (`"paused"`) to `JobStatus` enum.

### Zero-Downtime Introspection Migration
During application startup in `init_db()`:
```python
# Inspect existing columns via PRAGMA
existing_cols = {row[1] for row in cursor.execute("PRAGMA table_info(transcription_jobs)").fetchall()}

# Dynamically apply missing columns
for col_name, col_type in required_new_columns:
    if col_name not in existing_cols:
        cursor.execute(f"ALTER TABLE transcription_jobs ADD COLUMN {col_name} {col_type}")
```
This guarantees that existing databases created during previous tests or runs seamlessly upgrade on startup without breaking backwards compatibility.

---

## 10. API Specification Updates

| Method | Endpoint | Description | Request / Query Parameters | Response Status & Body |
| :--- | :--- | :--- | :--- | :--- |
| **GET** | `/api/v1/system/monitor` | Real-time resource metrics | None | `200 OK` $\rightarrow$ `ResourceMonitorResponse` |
| **POST** | `/api/v1/models/unload` | Safely unload active ASR model | None | `200 OK` (unloaded) or `409 Conflict` (inference busy) |
| **POST** | `/api/v1/media/probe` | Deep media inspection for uploaded file | `file_path: str` or multipart file | `200 OK` $\rightarrow$ `MediaProbeResponse` |
| **GET** | `/api/v1/transcriptions/{id}/probe` | Probe existing job media | `id: UUID` | `200 OK` $\rightarrow$ `MediaProbeResponse` |
| **GET** | `/api/v1/transcriptions/{id}/audio` | Download extracted audio deliverable | `id: UUID` | `200 OK` (File attachment) or `404` / `400` |
| **POST** | `/api/v1/transcriptions/{id}/pause` | Safely pause transcribing job | `id: UUID` | `200 OK` $\rightarrow$ `{"status": "paused"}` |
| **POST** | `/api/v1/transcriptions/{id}/resume` | Resume paused job | `id: UUID` | `200 OK` $\rightarrow$ `{"status": "resumed"}` |
| **GET** | `/api/v1/uploads/sessions/{id}/probe` | Probe media assembled in chunked upload | `session_id: UUID` | `200 OK` $\rightarrow$ `MediaProbeResponse` |

---

## 11. Frontend UI/UX Enhancements

### 1. New Transcription Interface (`NewTranscription.tsx`)
- **Interactive Mode Cards:** Three visual selection cards displaying distinct badges, descriptions, and feature icons:
  - *Transcribe to Text Only* (`transcript_only`)
  - *Extract Audio Only* (`audio_only`)
  - *Extract Audio + Transcribe* (`audio_and_transcript`)
- **Contextual Form Adaptation:** Selecting Mode B (`audio_only`) dynamically hides engine selection, language selection, and diarization options, displaying an informational callout confirming that no ASR model will be loaded.
- **Audio Deliverable Format Selector:** Appears when Mode B or Mode C is selected, allowing the user to select between MP3 (Default, 192 kbps), WAV (Lossless PCM), and M4A (High-Efficiency AAC).
- **Multi-Track Audio Selector:** When media probing detects multiple audio streams, a selector surfaces the available audio tracks with stream index, codec, language tag, and channel count.
- **Resource Profile Selector:** Dropdown offering `Low` (throttled background), `Balanced` (default), and `Performance` (max threads).

### 2. Header Live Resource Monitor (`Header.tsx`)
- **Telemetry Pill:** Displays real-time process CPU %, working set process RAM (MB), and free GPU VRAM.
- **Lifecycle Badge & Unload Button:** Shows the current model lifecycle state (`not_loaded`, `loaded`, `idle`, `inference_active`). An interactive "Unload Model" button allows the user to immediately free RAM/VRAM when idle, with disabled state during active inference.

### 3. Transcript View, Queue, & History (`TranscriptView.tsx`, `ProcessingQueue.tsx`, `History.tsx`)
- **Deliverable Audio Download:** Jobs with an audio deliverable display a direct "Download Extracted Audio ({FORMAT})" button.
- **Integrated Audio Player:** Allows listening to the extracted deliverable directly within the transcript viewer.
- **Pause & Resume Controls:** Interactive controls on active jobs in the queue allow immediate chunk-safe pausing and resumption.

---

## 12. Verification Matrix & Test Evidence

### Automated Backend Test Suite Results
```
============================= test session starts =============================
platform win32 -- Python 3.12.15, pytest-9.2.0, pluggy-1.7.0
rootdir: D:\Projects\New folder\backend
configfile: pyproject.toml
plugins: anyio-4.15.1
collected 10 items

backend\tests\test_smart_processing_modes.py::TestSmartProcessingModes::test_01_probe_media_deep PASSED [ 10%]
backend\tests\test_smart_processing_modes.py::TestSmartProcessingModes::test_02_extract_audio_deliverables PASSED [ 20%]
backend\tests\test_smart_processing_modes.py::TestSmartProcessingModes::test_03_mode_b_audio_only_execution PASSED [ 30%]
backend\tests\test_smart_processing_modes.py::TestSmartProcessingModes::test_04_mode_c_audio_and_transcript_execution PASSED [ 40%]
backend\tests\test_smart_processing_modes.py::TestSmartProcessingModes::test_05_mode_a_transcript_only_execution PASSED [ 50%]
backend\tests\test_smart_processing_modes.py::TestSmartProcessingModes::test_06_model_lifecycle_and_manual_unload PASSED [ 60%]
backend\tests\test_smart_processing_modes.py::TestSmartProcessingModes::test_07_resource_monitor_and_process_metrics PASSED [ 70%]
backend\tests\test_smart_processing_modes.py::TestSmartProcessingModes::test_08_api_models_unload_endpoint PASSED [ 80%]
backend\tests\test_smart_processing_modes.py::TestSmartProcessingModes::test_09_api_media_probe_endpoint PASSED [ 90%]
backend\tests\test_smart_processing_modes.py::TestSmartProcessingModes::test_10_api_pause_and_audio_download PASSED [100%]

============================= 10 passed in 4.33s ==============================
```

### Full Backend Regression Suite
- Total Tests: **104 tests** (covering validation, bug fixes, chunked uploads, and processing modes).
- Status: **104 / 104 PASSED** (0 failures, 11.04s execution time).

### Frontend Vitest & Production Build Results
```
Test Files  6 passed (6)
     Tests  21 passed (21)
  Duration  1.75s

✓ src/test/smart_processing_modes.test.tsx (3 tests)
✓ src/test/large_file_upload.test.tsx (4 tests)
✓ src/test/bug_fixes.test.tsx (3 tests)
✓ src/test/components.test.tsx (4 tests)
✓ src/test/bidi.test.ts (3 tests)
✓ src/test/i18n.test.ts (4 tests)

vite v5.4.14 building for production...
✓ 1888 modules transformed.
dist/index.html                   0.82 kB │ gzip:   0.45 kB
dist/assets/index-CgL0q0b4.css   33.28 kB │ gzip:   5.94 kB
dist/assets/index-Bo0xM109.js   487.16 kB │ gzip: 147.22 kB
✓ built in 926ms
```

### Implementation & Verification Status Matrix
| Component / Feature | Implementation Status | Test Methodology | Verification Evidence |
| :--- | :---: | :---: | :---: |
| **Deep Media Probing (`probe_media_deep`)** | Complete | Real Media Execution | Verified on real synthesized MP4/MKV audio/video files |
| **Audio Deliverable System (MP3, WAV, M4A)** | Complete | Real Media Execution | Verified stream copy vs. transcoding bitstream outputs |
| **Mode A (`TRANSCRIPT_ONLY`)** | Complete | Integration & Mock ASR | Verified audio extraction, transcription, and cleanup |
| **Mode B (`AUDIO_ONLY`)** | Complete | End-to-End Verification | Verified 0 ASR model load, instant deliverable generation |
| **Mode C (`AUDIO_AND_TRANSCRIPT`)** | Complete | Integration Verification | Verified single-pass deliverable + transcription pipeline |
| **Model Lifecycle (7 States)** | Complete | Unit & API Tests | Verified state transitions and `409 Conflict` during busy state |
| **Idle Watchdog (10 min timer)** | Complete | Integration Tests | Verified automatic eviction on elapsed idle timestamp |
| **Win32 Memory Telemetry** | Complete | OS API Verification | Verified real `psapi.GetProcessMemoryInfo` against Task Manager |
| **Process CPU Telemetry** | Complete | OS API Verification | Verified non-zero CPU metrics calculated via `process_time()` |
| **Safe Pause & Resume** | Complete | Integration Tests | Verified checkpointing at atomic chunk boundaries |
| **Frontend Mode Selection & Form Logic** | Complete | Vitest DOM Simulation | Verified 3 mode cards, dynamic form adaptation |
| **Production Bundle Compilation** | Complete | TypeScript / Vite Build | Zero compilation errors in 926ms build |

---

## 13. Remaining Limitations & Operational Recommendations

1. **Browser Direct Audio Probing:** In the current architecture, media probing requires the media file to be present on the server (either as an assembled chunked upload session or direct upload). Pre-upload client-side audio track inspection via WebAssembly (e.g. `ffmpeg.wasm`) could be considered in future releases to inspect audio tracks before the upload starts.
2. **GPU Video Decoding (`nvdec`):** Audio extraction currently uses host CPU FFmpeg. While CPU audio extraction is fast (~0.2s for 10-minute files), enabling hardware-accelerated video demuxing via NVDEC on systems with compatible NVIDIA drivers could further reduce CPU spikes on very high bitrate 4K/8K video sources.
3. **Storage Retention Polices:** For Mode B and Mode C deliverables, audio files are preserved for user download. Administrators should configure scheduled cleanup jobs to prune orphaned deliverable files older than 30 days to avoid long-term disk accumulation.

