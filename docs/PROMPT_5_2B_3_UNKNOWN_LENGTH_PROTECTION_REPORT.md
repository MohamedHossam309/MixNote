# PROMPT 5.2B.3 — Unknown Content-Length & Multipart Spool Protection Report

> **Project:** MixNote Backend  
> **Component:** Early ASGI Middleware (`EarlyMediaProbeFilterMiddleware`), Storage Manager (`StorageManager`), Media Probe Endpoint (`POST /api/v1/media/probe`)  
> **Date:** November 23, 2026  
> **Status:** **FIXED AND VERIFIED**  
> **Safety Status:** Zero production database modifications, zero ASR/Whisper mutations, zero UI regressions, zero leftover temporary files.

---

## 1. Executive Summary

This report concludes **PROMPT 5.2B.3**, successfully sealing the final remaining architectural vulnerability in the media probing subsystem: **unbounded request body streaming and disk spooling when `Content-Length` is missing, spoofed, or chunked**.

### Key Verification Metrics
- **Media Probe Test Suite**: **31 / 31 tests PASSED** in `backend/tests/test_media_probe_memory_safety.py`.
- **Full Backend Regression Suite**: **167 / 167 tests PASSED** across all modules in 29.26 seconds.
- **Production Database Integrity**: `backend/data/mixnote.db` size (`1,425,408 bytes`) and modification timestamp (`2026-11-23T11:39:48.2931677Z`) remained **100% untouched**.
- **Benchmark Jobs Preserved**:
  - `35c37143-1d88-4fdb-adc1-6b7f44edf085` (`2026-10-23 15-07-54.mkv`, 425 chunks) intact.
  - `35b5b3ab-5895-42ff-93aa-19350c23a839` (`2026-10-23 15-07-54_30min_benchmark.wav`, 102 chunks) intact.
  - `9f9dd355-8883-4cf9-827f-ba8c3dbab70f` (`#35 - دورة الاختراق الاخلاقي`, 75 chunks) intact.
- **Leaked Files**: **0 leftover `probe_*` files** across `backend/data/uploads` and system temp directories.

---

## 2. Root Cause & Actual ASGI Request Flow

### The Missing Content-Length Gap
Prior to Prompt 5.2B.3, `EarlyMediaProbeFilterMiddleware` inspected only the incoming `Content-Length` header:
```python
cl_raw = headers.get(b"content-length")
if cl_raw:
    # Validate content_length
```
When a client transmitted a request without a `Content-Length` header (e.g. `Transfer-Encoding: chunked`, HTTP/2 stream multiplexing, or CLI stream generators):
1. `EarlyMediaProbeFilterMiddleware` bypassed early validation and invoked `await self.app(scope, receive, send)`.
2. FastAPI dispatched the route dependency `file: UploadFile = File(...)`.
3. Starlette instantiated `starlette.formparsers.MultiPartParser`, iterating over `request.stream()` (which repeatedly calls ASGI `receive()`).
4. `MultiPartParser` wrote incoming bytes into a `tempfile.SpooledTemporaryFile`.
5. Upon crossing the 1 MiB threshold (`spool_max_size`), the file rolled over to a physical `tempfile.TemporaryFile` inside `tempfile.gettempdir()` (`%LOCALAPPDATA%\Temp` on Drive `C:`).
6. **The Critical Vulnerability**: If a client streamed an unbounded or 50 GiB payload, `MultiPartParser` would continuously consume disk space until the host drive was completely exhausted.
7. The route handler `probe_media_file_endpoint` was **never called** until Starlette completely finished receiving and spooling the entire payload. Hence, endpoint-level streaming guards offered zero defense for the temporary spool volume.

---

## 3. Chosen Architecture: Pure ASGI Receive-Wrapper (Option A)

Three architectural options were evaluated to close this gap:

| Architecture Option | Mechanism | Pros | Cons | Verdict |
| :--- | :--- | :--- | :--- | :--- |
| **Option A: Pure ASGI Receive-Wrapper** | Intercept ASGI `receive` callable, count bytes incrementally, enforce ceiling, verify spool disk capacity at rollover, and trigger early abort. | Universally compatible with HTTP/1.1, HTTP/2, HTTP/3, and reverse proxies (Nginx/Cloudflare); $O(1)$ memory; terminates before disk fills. | Requires careful ASGI exception handling and Starlette cleanup coordination. | **CHOSEN & IMPLEMENTED** |
| **Option B: Strict Content-Length Policy** | Reject all requests missing `Content-Length` with `HTTP 411 Length Required`. | Trivial to implement. | Breaks legitimate HTTP/2 streams and chunked reverse proxies; vulnerable to spoofed headers (e.g. Header says 100 bytes, client sends 20 GB). | **REJECTED** |
| **Option C: Alternative Transport** | Switch endpoint to `application/octet-stream` with custom headers. | Avoids multipart parser entirely. | Breaks existing frontend contracts; requires rewriting client API and upload UI. | **REJECTED** |

### Why Option A Was Chosen
Option A provides **true defense-in-depth**:
1. **Full Protocol Compatibility**: Allows valid chunked or HTTP/2 uploads without arbitrary rejection.
2. **Protection Against Deception**: Does not blindly trust headers. Whether `Content-Length` is absent, inaccurate, or deliberately spoofed, the receive wrapper enforces real-time byte limits.
3. **Automatic Resource Reclamation**: When the receive wrapper raises `EarlyStreamLimitException` (413) or `EarlySpoolStorageException` (507), Starlette's `MultiPartParser.parse()` catches the exception in its `except BaseException` block, closes all tracked `file` handles, and the OS immediately deletes the temporary spool file from disk.

---

## 4. Content-Length Policy & Multipart Body Separation

Content-Length represents the entire HTTP request body (including multipart boundaries, headers, and form metadata), not just the raw binary file.

### Separation of Limits
- **Max File Limit (`settings.max_upload_size_bytes`)**: The maximum binary payload size permitted for the media file (e.g. 20 GiB or configured upload cap).
- **Multipart Body Headroom (`MULTIPART_BODY_HEADROOM = 2 * 1024 * 1024`)**: A dedicated 2 MiB buffer accounts for boundary delimiters, MIME headers, and field attributes without artificially rejecting valid files.
- **Hard Request Body Ceiling**:
  $$\text{Max Allowed Body Bytes} = \text{settings.max_upload_size_bytes} + (2\text{ MiB})$$
- **Two-Stage Enforcement**:
  1. **Stage 1 (Pre-Stream)**: If `Content-Length` is provided and exceeds `Max Allowed Body Bytes`, reject immediately with 413 before reading any network packets.
  2. **Stage 2 (In-Stream)**: As chunks arrive through `wrapped_receive()`, `bytes_received` is accumulated. If it exceeds `Max Allowed Body Bytes`, `EarlyStreamLimitException(413)` is raised immediately.

---

## 5. Disk Reservation Strategy & Concurrency Safety

### The Concurrency Problem (TOCTOU)
Checking filesystem free space via `shutil.disk_usage()` is non-atomic. If two probe requests arrive simultaneously:
- Request A (needs 10 GB) and Request B (needs 10 GB) both see 15 GB free.
- Both pass preflight checks and begin writing concurrently, causing server disk exhaustion.

### In-Process Active Probe Reservations
To eliminate this race condition, `StorageManager` implements synchronized reservation tracking:
```python
self._active_probe_reservations_lock = threading.Lock()
self._active_probe_reserved_bytes: int = 0

def reserve_probe_space(self, bytes_to_reserve: int) -> int:
    with self._active_probe_reservations_lock:
        self._active_probe_reserved_bytes += max(0, bytes_to_reserve)
        return bytes_to_reserve

def release_probe_space(self, bytes_to_release: int) -> None:
    with self._active_probe_reservations_lock:
        self._active_probe_reserved_bytes = max(
            0, self._active_probe_reserved_bytes - max(0, bytes_to_release)
        )
```

### Live Disk Capacity Check During Streaming (`check_spool_disk_space`)
During unknown-length streaming:
1. For bytes $\le 1\text{ MiB}$, data is buffered in RAM (`io.BytesIO`).
2. Once cumulative bytes cross 1 MiB, Starlette rolls over to disk in `tempfile.gettempdir()`.
3. `EarlyMediaProbeFilterMiddleware` invokes `storage.check_spool_disk_space()` upon rollover and periodically every 5 MiB:
   - **Same Volume**: Verifies $\text{Effective Free Space} \ge (2 \times \text{Streamed Bytes}) + \text{Safety Buffer}$.
   - **Distinct Volumes**: Verifies Temporary volume has $\ge \text{Streamed Bytes} + \text{Safety Buffer}$ AND Upload volume has $\ge \text{Streamed Bytes} + \text{Safety Buffer}$.
   - If capacity is breached, `EarlySpoolStorageException(507)` terminates the stream immediately.
4. Active reservations are held until the request lifecycle completes and released in a `finally` block.

---

## 6. Comprehensive Test Suite Matrix (31 Tests)

All 31 scenarios in `backend/tests/test_media_probe_memory_safety.py` passed with 100% success:

| Test # | Test Name | Scenario Tested | Result |
| :---: | :--- | :--- | :---: |
| **01** | `test_01_valid_audio_real_media_probe` | Real WAV audio probe extraction | **PASSED** |
| **02** | `test_02_valid_video_real_media_probe` | Real MKV video probe extraction | **PASSED** |
| **03** | `test_03_unsupported_file_format_rejected_415` | Unsupported format rejection | **PASSED** |
| **04** | `test_04_corrupted_media_rejected_422` | Corrupted media header rejection | **PASSED** |
| **05** | `test_05_file_exceeding_max_size_limit_413` | Declared oversize rejection (413) | **PASSED** |
| **06** | `test_06_streaming_interrupted_handled_400` | Stream interrupted handling (400) | **PASSED** |
| **07** | `test_07_ffprobe_timeout_handled_504` | FFprobe timeout handling (504) | **PASSED** |
| **08** | `test_08_empty_file_rejected_400` | 0-byte file rejection (400) | **PASSED** |
| **09** | `test_09_disk_write_failure_handled_507` | Mid-stream ENOSPC handling (507) | **PASSED** |
| **10** | `test_10_guaranteed_temp_file_cleanup_on_unhandled_failure` | Guaranteed cleanup on error | **PASSED** |
| **11** | `test_11_bounded_memory_safety_proof` | $O(1)$ memory verification (1MB chunks) | **PASSED** |
| **12** | `test_12_declared_size_exceeding_limit_rejected_early_413` | Early preflight 413 | **PASSED** |
| **13** | `test_13_dynamic_disk_preflight_rejection_507` | Dynamic preflight 507 | **PASSED** |
| **14** | `test_14_medium_file_stream_process_rss_measurement` | RSS memory stability proof | **PASSED** |
| **15** | `test_15_non_regression_upload_and_job_probe_endpoints` | Chunked upload sessions intact | **PASSED** |
| **16** | `test_16_disk_calculation_same_volume_formula` | Same volume formula validation | **PASSED** |
| **17** | `test_17_disk_calculation_distinct_volumes_formula` | Distinct volume formula validation | **PASSED** |
| **18** | `test_18_asgi_middleware_early_rejection_before_parsing` | Early ASGI rejection before parser | **PASSED** |
| **19** | `test_19_actual_size_exceeding_limit_during_streaming` | Actual payload oversize in-stream | **PASSED** |
| **20** | `test_20_missing_content_length_handled_gracefully` | Missing Content-Length base handling | **PASSED** |
| **21** | `test_21_safety_reserve_strictly_respected` | Strict safety reserve headroom check | **PASSED** |
| **22** | `test_22_multipart_with_valid_content_length` | **[5.2B.3]** Explicit valid Content-Length probe | **PASSED** |
| **23** | `test_23_multipart_without_content_length_chunked_streaming` | **[5.2B.3]** Chunked streaming with no Content-Length | **PASSED** |
| **24** | `test_24_multipart_delivered_in_small_incremental_batches` | **[5.2B.3]** Incremental 256-byte micro-chunking | **PASSED** |
| **25** | `test_25_stream_limit_exceeded_mid_stream_early_413` | **[5.2B.3]** Stream limit exceeded mid-stream (413) | **PASSED** |
| **26** | `test_26_insufficient_storage_on_temporary_spool_volume_507` | **[5.2B.3]** Temp spool volume disk exhaustion (507) | **PASSED** |
| **27** | `test_27_insufficient_storage_on_upload_destination_volume_507` | **[5.2B.3]** Upload volume disk exhaustion (507) | **PASSED** |
| **28** | `test_28_client_disconnect_during_stream_handled_gracefully` | **[5.2B.3]** Client disconnect mid-stream handling | **PASSED** |
| **29** | `test_29_two_concurrent_uploads_competing_for_limited_disk` | **[5.2B.3]** In-flight reservations block competing upload | **PASSED** |
| **30** | `test_30_unbounded_spool_prevention_proof` | **[5.2B.3]** MultiPartParser halted before spooling excess | **PASSED** |
| **31** | `test_31_guaranteed_clean_state_zero_leftover_spool_or_probe_files` | **[5.2B.3]** Multi-failure clean state: 0 leaked files | **PASSED** |

---

## 7. Known Limitations & Technical Realities

1. **In-Process vs. Operating System Concurrency**:
   - In-process reservations guarantee that concurrent requests handled by the MixNote Python process will never overcommit disk space.
   - However, completely external OS processes writing directly to the host filesystem cannot be atomically blocked without OS-level filesystem quotas. The second line of defense (handling `OSError ENOSPC` and returning 507) safeguards against this edge case.
2. **Chunked Resumable Uploads**:
   - The `/media/probe` endpoint is fully hardened. The resumable chunked upload engine (`/uploads/sessions`) operates independently with its own chunk validation and part-file appending.

---

## 8. Rollback Instructions

If rollback is ever required:
```powershell
git checkout backend/app/main.py
git checkout backend/app/services/storage_manager.py
git checkout backend/app/api/transcriptions.py
git checkout backend/tests/test_media_probe_memory_safety.py
```
*(No database changes were performed; production SQLite database requires zero rollback).*

---

## 9. Final Sign-off

| Requirement | Expected | Actual | Status |
| :--- | :--- | :--- | :--- |
| **Missing Content-Length Protection** | Active O(1) receive wrapper | Verified | **PASSED** |
| **Spool Disk Exhaustion Guard** | Dynamic spool check at rollover | Verified | **PASSED** |
| **Concurrent Upload Safety** | In-flight active reservations | Verified | **PASSED** |
| **Media Probe Test Suite** | 31 passing | 31 passing | **PASSED** |
| **Full Regression Suite** | 167 passing | 167 passing | **PASSED** |
| **Production DB Mutated** | False | False (1,425,408 bytes) | **PASSED** |
| **Benchmark Jobs Intact** | 3 / 3 intact | 3 / 3 intact | **PASSED** |
| **Leftover Temp Files** | 0 files | 0 files | **PASSED** |
| **Final Status** | **FIXED AND VERIFIED** | **FIXED AND VERIFIED** | **COMPLETED** |
