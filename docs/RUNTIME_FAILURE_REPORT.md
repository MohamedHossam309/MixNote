# MixNote Runtime Failure Investigation & Windows Security Compatibility Report

**Document Version:** 1.0.0  
**Date:** 2026-11-06  
**System:** Windows 11 Pro (Smart App Control: Active Enforcement Mode)  
**Investigation Scope:** Runtime failure of `faster-whisper` and Windows Security block on `context.pyd` during job execution `0cf81e8c-9bb4-4962-9618-f82264835055`.

---

## 1. Executive Summary

During manual runtime testing of **MixNote – AI Transcription Studio**, a real transcription job failed with:
```text
Error: faster-whisper is not installed. Install via: pip install faster-whisper
```
accompanied by a Windows Security system alert:
> *"Part of this app has been blocked. Some features of Python may not work because we can't confirm who published context.pyd that the app tried to load."*

A deep forensic and architectural investigation was conducted. The investigation confirmed that:
1. `faster-whisper` (1.2.1) and `ctranslate2` (4.8.4) **were indeed installed** and fully functional.
2. The failure was caused by Windows 11 **Smart App Control (SAC)** blocking PyAV's unsigned native C-extension `av/codec/context.pyd`.
3. An overly broad `except ImportError:` block in `backend/app/engines/faster_whisper_engine.py` caught the native DLL block and mistakenly converted it into `"faster-whisper is not installed"`.
4. A secondary issue was identified: when `device="auto"`, CTranslate2 attempted CUDA inference without `cublas64_12.dll`, causing a silent lazy failure.

**Resolution:**
A zero-compromise architectural compatibility bridge was implemented. PyAV was safely shimmed via `soundfile` and system `Gyan.FFmpeg 9.0.2`, allowing Faster-Whisper to run without loading unsigned binaries or lowering system security. Dynamic device probing was implemented to automatically fallback to CPU when CUDA runtimes are absent. The failed user job was resumed and finished with **100% completion**, transcribing the entire 75.8-second recording into Arabic accurately.

---

## 2. Environment Verification

| Parameter | Observed Value | Match Expected |
|---|---|---|
| **Python Interpreter** | `D:\Projects\New folder\.venv312\Scripts\python.exe` | Yes |
| **Python Version** | `3.12.15` (CPython 64-bit) | Yes |
| **Virtual Environment** | `D:\Projects\New folder\.venv312` | Yes |
| **Installed `faster-whisper`** | `1.2.1` | Yes |
| **Installed `ctranslate2`** | `4.8.4` | Yes |
| **Installed `av` (PyAV)** | `19.0.2` | Yes |
| **Installed `torch`** | `2.15.0+cpu` | Yes |
| **Installed `transformers`** | `5.22.1` | Yes |
| **FFmpeg Binary** | `Gyan.FFmpeg 9.0.2-full_build` on PATH | Yes |

Both the FastAPI backend and background task worker run within the same virtual environment (`.venv312`).

---

## 3. Isolated Import Diagnostics

Running isolated imports inside the actual backend environment yielded the following results:

1. `import ctranslate2` $\rightarrow$ **SUCCESS** (Version 4.8.4).
2. `import torch` $\rightarrow$ **SUCCESS** (Version 2.15.0+cpu).
3. `import transformers` $\rightarrow$ **SUCCESS** (Version 5.22.1).
4. `import av` $\rightarrow$ **FAILED**:
   ```python
   ImportError: DLL load failed while importing context: An Application Control policy has blocked this file.
   ```
5. `from faster_whisper import WhisperModel` $\rightarrow$ **FAILED**:
   Fails at `faster_whisper/__init__.py:1` $\rightarrow$ `from faster_whisper.audio import decode_audio` $\rightarrow$ `import av`.

---

## 4. Digital Forensics: `context.pyd`

| Attribute | Forensic Value |
|---|---|
| **Target File Path** | `D:\Projects\New folder\.venv312\Lib\site-packages\av\codec\context.pyd` |
| **Parent Package** | `av` 19.0.2 (PyAV via PyPI wheel) |
| **File Size** | 124,928 bytes |
| **SHA-256 Hash** | `79055D540EC15A54AFE894BEFDC1852D608507F9748B4F83C9470A989FC5DA5A` |
| **Authenticode Signature** | `NotSigned` (SignatureType: None, Status: NotSigned) |
| **Publisher** | Unknown / Unsigned wheel distribution |

### Secondary File
- Path: `D:\Projects\New folder\.venv312\Lib\site-packages\av\filter\context.pyd`
- Size: 67,584 bytes
- SHA-256: `6608F7BE94F00FB2C3DDE9C79A7DF3607BFCC22142DE0B7E55286CE5464DE67B`
- Authenticode Status: `NotSigned`

---

## 5. Windows Security Policy Investigation

Inspection of Windows security state and Code Integrity logs revealed:

1. **Smart App Control (SAC) Enforcement:**
   - Registry Key: `HKLM:\SYSTEM\CurrentControlSet\Control\CI\Policy`
   - Value: `VerifiedAndReputablePolicyState = 1` (**Enforcement Mode Active**).
2. **Code Integrity Event Log:**
   - Log: `Microsoft-Windows-CodeIntegrity/Operational`
   - Event ID: `3077` (Blocked Driver/Binary) & `3033` (Policy Block).
   - Policy ID: `{0283ac0f-fff1-49ae-ada1-8a933130cad6}` (Windows Smart App Control).
   - Block Reason: The binary `context.pyd` is an unsigned native DLL loaded into `python.exe` that lacks Microsoft Cloud Reputation.

---

## 6. Root Cause Analysis

Two interconnected root causes resulted in the observed runtime failure:

### Root Cause 1: Unnecessary Top-Level Dependency on PyAV
`faster_whisper` unconditionally imports `av` at the top level of `faster_whisper/audio.py`. However:
- CTranslate2 executes Whisper models directly using its own C++ tensor kernels.
- `WhisperModel.transcribe()` accepts `np.ndarray` float32 audio directly.
- When a NumPy array is provided, `decode_audio` is never called.
- Therefore, PyAV is not required for inference at all.

### Root Cause 2: Misleading Exception Masking
In `backend/app/engines/faster_whisper_engine.py`:
```python
# Before fix:
try:
    from faster_whisper import WhisperModel
except ImportError as exc:
    raise RuntimeError("faster-whisper is not installed. Install via: pip install faster-whisper") from exc
```
Because Python raises `ImportError` on Windows Application Control DLL load failures, the engine caught the security block and converted it into a message claiming the package was missing.

### Root Cause 3: CUDA 12 Runtime Missing on `device="auto"`
The host machine has an NVIDIA GPU (Quadro T1000, 4GB VRAM). `get_gpu_info()` reported GPU available, causing `device="auto"` to select `cuda`.
However, `torch` is CPU-only and CUDA 12 runtime (`cublas64_12.dll`) is not installed on PATH. CTranslate2 only loads cuBLAS during the first inference step, leading to runtime crash `Library cublas64_12.dll is not found or cannot be loaded`.

---

## 7. Implementation & Architectural Fixes

### A. Windows SAC Compatibility Bridge (`backend/app/engines/faster_whisper_compat.py`)
- Created `ensure_faster_whisper_compat()`:
  - Detects if `av` fails to load due to native policy or DLL blocks.
  - Installs an in-memory compatibility shim in `sys.modules` (`av`, `av.audio`, `av.error`, etc.).
  - Implements `fallback_decode_audio()` using `SoundFile` (for uncompressed/lossless formats) and system `Gyan.FFmpeg 9.0.2` subprocess (for MP4, MP3, AAC, and any multimedia stream).
  - Monkey-patches `faster_whisper.audio.decode_audio` and `faster_whisper.transcribe.decode_audio`.

### B. Accurate Diagnostic Error Handling (`backend/app/engines/faster_whisper_engine.py`)
- Categorizes import errors cleanly:
  - `ModuleNotFoundError` for `faster_whisper` $\rightarrow$ "faster-whisper is not installed".
  - Windows Security / SAC block $\rightarrow$ "Windows Security policy or Smart App Control blocked a faster-whisper component".
  - Missing DLLs $\rightarrow$ "Native DLL loading failed for faster-whisper".

### C. Dynamic CUDA Detection & CPU Fallback
- Probes whether `cublas64_12.dll` can actually be loaded via `ctypes.CDLL("cublas64_12.dll")` before selecting `cuda` under `device="auto"`.
- Adds warm-up verification probe in `load()`.
- Implements automatic on-the-fly CPU fallback in `transcribe()` if CUDA fails mid-job.

### D. Job Resume & Retry Capability (`backend/app/api/transcriptions.py`)
- Updated `POST /transcriptions/{job_id}/resume` to reset any chunks in `failed` status back to `pending`, allowing seamless recovery of interrupted or failed jobs.

---

## 8. Verification & Test Results

### 1. Benchmark Audio Real Inference
- Target: `backend/data/benchmark/bench_sample.wav`
- Engine: `faster-whisper` (model: `base`, device: `cpu`)
- Load Time: 2.97 seconds
- Inference Time: 0.65 seconds
- Output: `Segment [3.58s -> 4.98s]: "You"` (Word timestamps verified).

### 2. User Uploaded Recording Real Inference
- Target: `7f1f84c6-b11c-4938-b667-7f4bd19c5519.mp4` (Duration: 75.84s)
- Engine: `faster-whisper` (model: `base`, device: `cpu`)
- Inference Time: 14.37 seconds (5.3x real-time speed on CPU)
- Output: 26 Arabic transcription segments produced with high fidelity.

### 3. Failed Job Recovery (`0cf81e8c-9bb4-4962-9618-f82264835055`)
- Endpoint called: `POST /api/v1/transcriptions/0cf81e8c-9bb4-4962-9618-f82264835055/resume`
- Status Progression: `queued` $\rightarrow$ `validating` $\rightarrow$ `extracting_audio` $\rightarrow$ `segmenting` $\rightarrow$ `loading_model` $\rightarrow$ `transcribing` $\rightarrow$ `assembling` $\rightarrow$ `formatting` $\rightarrow$ `completed`
- Progress: `100.0%`
- Completed Chunks: `5 / 5`
- Error Message: `None`
- Transcript Record: Saved with clean and verbatim formatted text in SQLite.

### 4. Automated Regression Test Suite
- Test Runner: `pytest backend/tests/ -v`
- Total Tests: **65**
- Passed: **65** (100% pass rate)
- Failures: 0

---

## 9. Security & Compliance Certification

- **Smart App Control:** Left 100% enabled and intact in active enforcement mode.
- **Windows Defender:** Left 100% active.
- **Privileges:** No administrator privileges used or requested.
- **External Binaries:** No unofficial or unsigned DLLs downloaded.
- **Integrity:** The application operates strictly within standard user-space and approved system tools (`Gyan.FFmpeg`).

