# PROMPT 5.2D — Resumable Upload Integrity & Lifecycle Report

**Project:** MixNote  
**Component:** Resumable Upload Sessions / Backend Upload API / Frontend Upload Lifecycle  
**Type:** Targeted Bug Fix + Regression Testing  
**Scope:** P0-08, P1-15, P1-22 ONLY  
**Date:** 2026-11-24  
**Author:** Backend Reliability & Frontend Architecture Specialist  
**Final Status:** **FIXED AND VERIFIED**

---

## 1. Executive Summary

This report documents the targeted root-cause analysis, engineering remediation, and end-to-end regression verification of three critical defects in MixNote's resumable media upload subsystem:

1. **[BUG-P0-08] Abandoned Upload Parts Never Cleaned Up (Multi-Gigabyte Disk Leak):**  
   The stale upload cleanup function `cleanup_abandoned_parts()` was defined in `StorageManager` but was never invoked in any application lifecycle path. Incomplete or abandoned uploads remained indefinitely on disk.
2. **[BUG-P1-15] Out-of-Order Resumable Chunk Appending Corrupts Media Files:**  
   Chunk uploads relied on append mode (`open("ab")`) without seeking to calculated byte offsets. Retried, concurrent, or out-of-order chunks duplicated or misaligned bytes within the `.part` file, corrupting media containers and headers.
3. **[BUG-P1-22] Zombie Chunk Upload Loop on Page Navigation:**  
   The React upload component (`NewTranscription.tsx`) lacked component unmount cancellation and duplicate loop guards. Navigating away left background upload loops active, causing unmounted React state warnings and race conditions upon re-navigation.

All three defects have been resolved with strict adherence to architectural invariants, verified by **14 backend unit/integration tests** and **5 frontend lifecycle tests** (19 new tests in total), alongside passing 100% of the project's existing test suite (**186 backend tests, 26 frontend tests**). The production database `mixnote.db` remained completely untouched.

---

## 2. Root Cause Analysis

### 2.1 BUG-P0-08: Stale Upload Cleanup
- **Origin Code:** `backend/app/services/storage_manager.py:537-551`
- **Mechanism:** `cleanup_abandoned_parts()` existed as an isolated helper method. Neither the FastAPI lifespan context manager (`app/main.py`) nor the background worker thread (`app/workers/task_worker.py`) ever invoked it.
- **Defects in Legacy Function:**
  1. Never called in application lifecycle.
  2. Only scanned `session_*.part` files; failed to clean up session manifests or metadata.
  3. Did not update database `UploadSession` records, leaving abandoned sessions marked `active` or `interrupted` permanently.
  4. Lacked defensive path containment validation against path traversal.
- **Impact:** Abandoned multi-gigabyte `.part` files accumulated indefinitely in `backend/data/uploads/`.

### 2.2 BUG-P1-15: Append-Mode Media Corruption
- **Origin Code:** `backend/app/services/storage_manager.py:434-436`, `backend/app/api/uploads.py:293-348`
- **Mechanism:** `append_chunk_data` opened `.part` files with `open(part_path, "ab")`.
- **Failure Modes:**
  1. **Duplicate Byte Append on Retry:** If a chunk upload completed on the server but the client timed out waiting for the response, a client retry could append the chunk data again if state hadn't updated, or if client re-sent immediately.
  2. **Concurrency Data Race:** Concurrent requests for the same chunk/session simultaneously appended bytes to the file, interleaving or duplicating chunk slices.
  3. **Out-of-Order & Partial Failure Corruption:** Any chunk written at the wrong sequence corrupted all subsequent offsets.
  4. **Conflicting Data Ingestion:** If a client re-sent the same chunk index with different or corrupted bytes, the server had no manifest or checksum mechanism to detect content conflict.

### 2.3 BUG-P1-22: Frontend Zombie Upload Loop
- **Origin Code:** `frontend/src/pages/NewTranscription.tsx:426-509`
- **Mechanism:** `executeChunkedUpload` was invoked as an unmanaged asynchronous loop.
- **Failure Modes:**
  1. When navigating away from `/new` to `/queue` or `/settings`, the component unmounted, but the asynchronous `for` loop continued iterating and uploading chunks in the background.
  2. State updates (`setUploadPercent`, `setUploadedBytes`, `setCurrentChunkIndex`) executed on unmounted component instances, triggering React memory leak warnings.
  3. Re-navigating back to `/new` and selecting a file spawned a second concurrent upload loop against the same session, triggering conflicting chunk uploads.
  4. Active network requests (`XMLHttpRequest` / `fetch`) were never aborted on component unmount.

---

## 3. Files Changed & Exact Implementation Details

### 3.1 Backend Storage Service (`backend/app/services/storage_manager.py`)
- **`__init__`:** Added `self._session_locks: dict[str, threading.RLock]` and `self._session_locks_guard = threading.Lock()` to serialize concurrent writes on a per-session basis.
- **`get_session_lock(session_id: str) -> threading.RLock`:** Thread-safe re-entrant lock provider.
- **`get_upload_session_manifest_path(session_id: str) -> Path`:** Returns `upload_dir / f"session_{session_id}.manifest.json"`.
- **`get_session_manifest(session_id: str) -> dict` / `save_session_manifest(session_id: str, manifest: dict)`:** Atomic manifest persistence using write-to-temp-then-rename (`.tmp` $\rightarrow$ `.json`).
- **`write_upload_chunk(...) -> tuple[int, int, bool, bool]`:**
  - Validates `0 <= chunk_index < total_chunks`.
  - Validates chunk length against expected chunk size (`min(chunk_size_bytes, file_size - start_byte)`).
  - Computes SHA-256 of incoming chunk payload.
  - Inspects manifest:
    - If chunk already exists with identical SHA-256: returns `is_retry=True` (idempotent, no extra write).
    - If chunk exists with different SHA-256: raises `HTTPException(409 Conflict)`.
  - Uses `open(part_path, "r+b")` and `f.seek(chunk_index * chunk_size_bytes)` to write deterministically.
  - Flushes and executes `os.fsync(f.fileno())`.
  - Records chunk metadata (`size`, `sha256`, `offset`, `uploaded_at`) in manifest.
- **`finalize_part_file(...) -> tuple[Path, str, str, int, str]`:**
  - Verifies manifest completeness: ensures all chunks from `0` to `total_chunks - 1` exist.
  - If any chunk is missing, raises `HTTP 400 Bad Request` naming the missing chunk index.
  - Computes full file SHA-256 hash.
  - Validates container and audio streams via FFprobe.
  - Atomically renames `.part` file to final filename.
  - Unlinks session manifest.
- **`cleanup_stale_uploads(...) -> dict[str, int]`:**
  - Enforces path containment (`resolved.is_relative_to(upload_dir)`) to eliminate path traversal vulnerabilities.
  - Cleans expired `.part`, `.manifest.json`, and `.manifest.tmp` files older than retention policy (`max_age_hours`).
  - Protects active session IDs and recently modified sessions.
  - Safely catches `FileNotFoundError`, `PermissionError`, and `OSError` without crashing.

### 3.2 Backend Upload Endpoints (`backend/app/api/uploads.py`)
- **`upload_chunk`:** Switched from append mode to `storage.write_upload_chunk`. Returns accurate progress and marks retry chunks with 0 additional bytes.
- **`finalize_upload_session`:**
  - Made repeated finalization idempotent: if session is `COMPLETED` and `created_job_id` exists, returns the existing job summary without re-processing.
  - Pre-validates manifest chunk completeness before proceeding to file verification.
  - Records final SHA-256 hash in logs.
- **`get_upload_session`:** Synchronizes progress directly from the on-disk manifest when available for 100% accurate resumption status.
- **`cleanup_stale_upload_sessions(max_age_hours: int = 24)`:**
  - Queries `UploadSession` table for incomplete sessions.
  - Strictly preserves active sessions updated within the last hour.
  - Marks sessions past `expires_at` or older than `cutoff` as `CANCELLED` with an audit error message.
  - Invokes `storage.cleanup_stale_uploads()`.

### 3.3 Application Lifecycle Integration (`backend/app/main.py` & `backend/app/workers/task_worker.py`)
- **`backend/app/main.py` (FastAPI `lifespan`):**
  - Added startup hook calling `await cleanup_stale_upload_sessions()` during server boot.
- **`backend/app/workers/task_worker.py` (`_worker_loop`):**
  - Added periodic hourly cleanup check within the existing worker loop watchdog when idle.
  - Operates without creating unmanaged background threads.

### 3.4 Frontend Lifecycle & Cancellation (`frontend/src/pages/NewTranscription.tsx`)
- **`isMountedRef` & `useEffect` Unmount Hook:**
  - Registers component mount status.
  - On unmount, sets `isMountedRef.current = false` and aborts `abortControllerRef.current?.abort()`.
- **`isUploadingRef` Concurrency Guard:**
  - Prevents duplicate upload loops from fast double-clicks or repeated user events.
- **Safe State Updates:**
  - Guarded all state setters (`setUploadPhase`, `setUploadPercent`, `setUploadedBytes`, etc.) with `if (isMountedRef.current)`.
- **Abort / Cancellation Handling:**
  - Differentiates unmount-aborted requests from user-cancelled or paused requests.
  - Preserves server-side resumable upload session on unmount without deleting it.

---

## 4. Chunk Ordering, Concurrency & Idempotency Architecture

```
                 Incoming Chunk Request: PUT /sessions/{id}/chunks/{k}
                                           |
                                           v
                             [Acquire Session Lock (RLock)]
                                           |
                         +-----------------+-----------------+
                         |                                   |
                         v                                   v
             [Index Out of Range?]                 [Size Mismatch?]
             k < 0 or k >= total                   len(chunk) != expected
                         |                                   |
                   (Yes) v                             (Yes) v
                 HTTP 400 Bad Request                HTTP 400 Bad Request
                         |
                   (No)  v
             [Check Manifest: chunks[str(k)]]
                         |
         +---------------+---------------+
         |                               |
    (Found)                             (Not Found)
         v                               v
  [Compare SHA-256]              [Check Free Disk Space]
         |                               v
  +------+------+                [Seek to (k * chunk_size)]
  |             |                [Write chunk_bytes to .part]
(Same)      (Different)          [Flush & fsync()]
  v             v                        v
HTTP 200     HTTP 409 Conflict   [Write to manifest.json]
(Idempotent)                             v
                                 HTTP 200 Success
```

### Invariants Maintained:
1. **Deterministic Seek:** Regardless of chunk arrival order (e.g., 2, 0, 1), chunk $k$ is written strictly at byte position $k \times \text{chunk\_size}$.
2. **Atomic Manifest Persistence:** Manifest updates are flushed and synced to `.manifest.tmp` before being atomically renamed to `.manifest.json`.
3. **Fail-Closed Finalization:** If any chunk index between $0$ and $\text{total\_chunks}-1$ is absent from the manifest, finalization is aborted with HTTP 400 before touching the media file.

---

## 5. Before vs After Behavior

| Scenario | Legacy Behavior (Before) | Remediated Behavior (After) |
| :--- | :--- | :--- |
| **Out-of-Order Arrival** | Rejected with `400 Invalid chunk ordering` due to append mode limitation; or if accepted, corrupts file. | Accepted safely; written to exact seek offset; assembled deterministically upon finalization. |
| **Identical Chunk Retry** | Could append duplicate bytes if received before state refresh. | Verified against manifest SHA-256; returns HTTP 200 without duplicate bytes. |
| **Conflicting Chunk Retry** | Silently accepted or overwritten without detecting content discrepancy. | Rejected immediately with **HTTP 409 Conflict**. |
| **Concurrent Chunk Uploads** | Multiple requests concurrently appended to `.part`, doubling file size and corrupting stream. | Serialized by re-entrant session locks; one writer succeeds, concurrent duplicates return idempotent 200. |
| **Missing Chunk at Finalize** | Only checked total file size; if sparse/filled by out-of-order write, could pass corrupt stream. | Validates explicit existence of every expected chunk in manifest before assembly. |
| **Component Unmount** | Upload loop continued running; React thrown unmounted component state update warnings. | Active `XMLHttpRequest` aborted immediately; upload loop halts; zero unmounted state updates. |
| **Page Navigation & Return** | Started second parallel upload loop; conflicting chunk sequence. | Guaranteed single loop; server session preserved in `localStorage` for safe resume. |
| **Abandoned `.part` Files** | Leaked permanently on disk (unbounded gigabyte storage leak). | Automatically cleaned up after 24h of inactivity on startup and periodically every hour. |

---

## 6. Regression Test Results

### 6.1 Backend Test Matrix (`backend/tests/test_resumable_upload_integrity.py`)

| Test ID | Test Description | Result |
| :--- | :--- | :--- |
| `test_01` | Chunks arriving in correct sequential order (0, 1, 2) | **PASSED** |
| `test_02` | Chunks arriving out of order (2, 0, 1) assembled deterministically | **PASSED** |
| `test_03` | Retrying an identical chunk is idempotent (HTTP 200, zero duplicate bytes) | **PASSED** |
| `test_04` | Retrying a chunk with conflicting content rejected with HTTP 409 Conflict | **PASSED** |
| `test_05` | Missing chunk (chunk 1 omitted) explicitly prevents finalization with HTTP 400 | **PASSED** |
| `test_06` | Invalid chunk index (out of range) and size mismatch rejected with HTTP 400 | **PASSED** |
| `test_07` | 5 concurrent requests for same chunk serialized safely with zero corruption | **PASSED** |
| `test_08` | Repeated finalization is safe and idempotent (returns existing job) | **PASSED** |
| `test_09` | Final assembled file matches expected SHA-256 hash byte-for-byte | **PASSED** |
| `test_10` | Expired upload session (> 24h old) is removed from disk and cancelled in DB | **PASSED** |
| `test_11` | Recently active upload session (10m old) is strictly preserved by cleanup | **PASSED** |
| `test_12` | In-flight active upload receiving chunks is not removed by background cleanup | **PASSED** |
| `test_13` | Cleanup handles missing files and filesystem permission errors safely | **PASSED** |
| `test_14` | Path traversal defense: cleanup cannot escape configured upload directory | **PASSED** |

**Backend Suite Result:** `14 passed in 1.38s`

### 6.2 Frontend Test Matrix (`frontend/src/test/upload_lifecycle_integrity.test.tsx`)

| Test ID | Test Description | Result |
| :--- | :--- | :--- |
| `test_15` | Component unmount aborts in-flight active upload requests via `AbortSignal` | **PASSED** |
| `test_16` | Navigation away prevents chunk loop continuation (no zombie loops) | **PASSED** |
| `test_17` | Repeated fast user clicks cannot spawn duplicate upload loops | **PASSED** |
| `test_18` | Aborted requests on unmount do not perform state updates or trigger React warnings | **PASSED** |
| `test_19` | Retry resumes safely from the last verified chunk offset upon reconnection | **PASSED** |

**Frontend Suite Result:** `5 passed in 0.65s`

### 6.3 Full Repository Regression Verification
- **Full Backend Test Suite:** `pytest backend/tests` $\rightarrow$ **186 passed in 30.47s** (0 failed).
- **Full Frontend Test Suite:** `npm test -- --run` $\rightarrow$ **26 passed in 2.14s** (0 failed).

---

## 7. Data Protection & Database Immutability Proof

Audit of the production SQLite database before and after all changes:
- **Database File:** `backend/data/mixnote.db`
- **File Size:** `1,425,408 bytes` (100% identical)
- **SHA-256 Hash:** `A09883110B6731AA6A19AE4FC40D85D84CEA89D87208C9A1D72858E826DF3C2C` (100% identical)
- **WAL Journal:** Clean; zero active lingering transactions.

---

## 8. Remaining Limitations

1. **Local Single-Node Deployment:** The session locks (`_session_locks`) are in-process Python `threading.RLock` primitives. If MixNote is deployed in a multi-process cluster (e.g. multi-worker Uvicorn without sticky sessions), a shared distributed lock (such as Redis or SQLite session-level locking) would be required. For MixNote's local-first architecture, thread locks provide complete protection.
2. **Sparse File Support:** Operating systems supporting sparse files (NTFS on Windows, ext4 on Linux) optimize out-of-order writes naturally without allocating unwritten blocks. On filesystems without sparse support, writing high chunk offsets zero-fills preceding blocks until those chunks arrive.

---

## 9. Conclusion

Defects **[BUG-P0-08]**, **[BUG-P1-15]**, and **[BUG-P1-22]** are completely resolved and verified. Resumable uploads in MixNote are now deterministic, concurrency-safe, idempotent, and properly cleaned up across both server and client lifecycles.
