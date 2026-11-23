# MixNote Manual Acceptance Test Plan

> **Document Status:** Comprehensive Verification Protocol (Prompt 5.1)  
> **Target Audience:** Principal QA Engineers, Release Engineers, and Full-Stack Developers  
> **Purpose:** Step-by-step, evidence-based manual testing procedures to validate all existing MixNote features and verify future bug fixes without relying on synthetic unit mocks.

---

## 1. Test Environment Setup & Pre-Requisites

### 1.1. System Requirements
- **OS:** Windows 10/11 64-bit
- **Python Environment:** CPython 3.12 (via uv) with `PYTHONPATH=backend;.venv312\Lib\site-packages`
- **Frontend Environment:** Node.js 20+, npm 10+
- **Hardware:** Dedicated NVIDIA GPU (minimum 4 GB VRAM) + minimum 16 GB System RAM
- **Tools:** FFmpeg 7+ / 9+, Google Chrome, VLC Media Player, Microsoft Word / LibreOffice Writer

### 1.2. Pre-Test Database Protection
Before running manual acceptance tests, verify that `backend/data/mixnote.db.bak_prompt50` is safely preserved:
```powershell
Test-Path "d:\Projects\New folder\backend\data\mixnote.db.bak_prompt50"
```

---

## 2. Test Suites & Execution Procedures

### Test Suite 1: Runtime Startup & Process Management
- **Test ID:** `TC-START-01`
- **Objective:** Verify system boots cleanly via `start.bat` and `start.ps1` and survives machine reboot.
- **Steps:**
  1. Open a new terminal and run `.\start.bat`.
  2. Verify that FastAPI starts on `http://127.0.0.1:8000` and React Vite starts on `http://localhost:5173`.
  3. Verify that the browser opens and the top-right indicator shows **"Backend Online"** (green) within 5–8 seconds.
  4. Terminate both terminal windows. Run `.\start.ps1` and verify identical successful startup.
  5. Simulate an existing process on port 8000. Verify whether a descriptive port error is shown.
- **Expected Result:** Both servers start without Python path errors, and the UI connects to the backend without an indefinite "Backend Offline" banner.

---

### Test Suite 2: Large Media Upload & Probing
- **Test ID:** `TC-UPLOAD-01`
- **Objective:** Verify large file uploads (> 4 GB) do not crash the backend or exhaust system RAM.
- **Steps:**
  1. Navigate to `/upload` (New Transcription).
  2. Select a video file between 4 GB and 10 GB (`.mp4` or `.mkv`).
  3. Monitor task manager: verify Python process RAM remains below 500 MB during file selection and probing.
  4. Initiate chunked upload. Verify progress increments smoothly in 64 MB chunk steps.
  5. While upload is at ~50%, refresh the page or navigate away. Return to `/upload` and click "Resume".
  6. Verify upload completes, reassembles the file, and spawns the transcription job.
- **Expected Result:** Probing does not trigger an Out-Of-Memory kill; resumable upload finishes and creates a valid job in the queue.

---

### Test Suite 3: Multi-Stream Media & Track Selection
- **Test ID:** `TC-STREAM-01`
- **Objective:** Verify multi-track media files allow selection of secondary audio languages.
- **Steps:**
  1. Drop a video file containing multiple audio tracks (e.g. Video Stream 0, Arabic Track 1, English Track 2).
  2. Inspect the "Audio Track" dropdown: verify all audio streams are listed with their language tags and channel counts.
  3. Select "Audio Track 2 (English)".
  4. Start an "Audio Only" extraction job.
  5. Download the extracted audio deliverable and play in VLC: verify that the audio is indeed the secondary track (English) and not Track 1.
- **Expected Result:** Track 2 is extracted cleanly without stream index collision.

---

### Test Suite 4: Smart Processing Modes
- **Test ID:** `TC-MODES-01`
- **Objective:** Validate the three distinct processing modes.
- **Test Cases:**
  - **Case A (Transcript Only):** Submit a 2-minute video. Verify extracted 16kHz WAV is produced in `processing/`, transcription completes, and no separate audio deliverable is placed in `exports/`.
  - **Case B (Audio Only):** Submit a 2-minute video, choose MP3 format. Verify ASR model is **never loaded** into VRAM, duration is < 5 seconds, and MP3 file is downloadable from History.
  - **Case C (Audio & Transcript):** Submit a 2-minute video, choose AAC format. Verify both an audio deliverable and full transcript are produced. Verify 16kHz WAV is decoded directly from source without lossy MP3 distortion.

---

### Test Suite 5: ASR Core Quality & Code-Switching Accuracy
- **Test ID:** `TC-ASR-01`
- **Objective:** Verify Egyptian Arabic dialect preservation and technical English accuracy.
- **Steps:**
  1. Submit a 5-minute segment of an Egyptian cybersecurity lecture.
  2. Inspect resulting raw text:
     - Verify Egyptian dialect markers are preserved (e.g. "علشان", "كده", "مش", "إيه").
     - Verify technical terms (e.g. "MCP", "Burp Suite", "HTTP", "CVE", "Subdomains") are transcribed accurately.
     - Verify natural human repetitions (e.g. *"إن شاء الله إن شاء الله"*) are **not omitted or truncated**.
     - Verify the chunk tail is not cut off mid-sentence.
- **Expected Result:** High transcription fidelity with zero repetitive hallucination loops.

---

### Test Suite 6: Boundary Deduplication Integrity
- **Test ID:** `TC-DEDUP-01`
- **Objective:** Verify boundary deduplication removes overlap without deleting legitimate speech words.
- **Steps:**
  1. Provide audio with contiguous speech across chunk boundaries (e.g. Chunk 1 ending in *"سافرنا إلى مصر"* and Chunk 2 beginning in *"مصر بلد جميل"*).
  2. Inspect assembled transcript: verify that the word *"مصر"* at the start of sentence 2 is **preserved**.
  3. Provide audio where the overlapping 2-second speech has slight acoustic variations. Verify that overlapping sentences are not duplicated verbatim in the final text.
- **Expected Result:** Grammatically coherent text across chunk boundaries with zero dropped initial words.

---

### Test Suite 7: Manual Transcript Editing & Data Protection
- **Test ID:** `TC-EDIT-01`
- **Objective:** Verify manual edits are saved, versioned, and never overwritten by background services.
- **Steps:**
  1. Open a completed transcription in `TranscriptView.tsx`.
  2. In the "User Edited Version" tab, make substantive manual corrections.
  3. Click "Save Edits". Verify the version counter increments (e.g. Version 2) and success banner appears.
  4. Query the database directly: verify `transcripts.raw_text` remains 100% identical to initial ASR output, while `transcripts.edited_text` holds the manual modifications.
- **Expected Result:** `raw_text` is completely immutable; manual edits are persistently saved.

---

### Test Suite 8: AI Transcript Correction & Suggestion Review
- **Test ID:** `TC-CORRECT-01`
- **Objective:** Verify AI suggestions can be reviewed, accepted, rejected, and reverted without corrupting manual edits.
- **Steps:**
  1. Open a transcript with known Whisper typos (e.g. "البيضاوية", "fruit forcing").
  2. Click "AI Transcript Review" -> Start Rule-Based Correction Run.
  3. Verify suggestions appear categorized ("Cybersecurity", "Egyptian Dialect", "Spelling").
  4. Click "Listen to Audio" on a suggestion: verify player plays the **exact audio segment** where the word was spoken.
  5. Accept 2 suggestions and reject 1 suggestion. Verify `accepted_count` and `rejected_count` update accurately.
  6. Close the modal: verify that accepted suggestions are applied to `edited_text`, and that **any prior manual user edits are still intact**.
  7. Open modal and click "Revert Changes". Verify suggestions are reverted without destroying human manual edits.
- **Expected Result:** Suggestions are applied accurately with verified audio sync and zero loss of manual edits.

---

### Test Suite 9: Document & Subtitle Export System
- **Test ID:** `TC-EXPORT-01`
- **Objective:** Verify all export formats reflect user edits and render correctly.
- **Test Cases:**
  - **DOCX:** Export as `.docx`. Open in Microsoft Word: verify Arabic text is right-aligned with proper OpenXML `<w:bidi>` properties; verify English terms flow inline without punctuation inversion.
  - **SRT Subtitles:** Export as `.srt` with source "edited". Open in VLC: verify that subtitle cues **contain the edited/corrected text** (not raw Whisper text), and that consecutive cues have no overlapping timestamps.
  - **VTT Subtitles:** Export as `.vtt`. Verify valid `WEBVTT` header and proper cue timings.
  - **TXT & JSON:** Verify text and JSON exports match selected text source (`raw`, `edited`, or `suggested`).

---

### Test Suite 10: Task Queue, Cancellation & Server Restart Recovery
- **Test ID:** `TC-QUEUE-01`
- **Objective:** Validate queue state transitions and crash recovery.
- **Steps:**
  1. Submit Job A and Job B.
  2. While Job A is transcribing (e.g. at Chunk 20/50), click "Pause". Verify processing safely halts at the chunk boundary and status displays "Paused". Click "Resume" and verify it continues from Chunk 21.
  3. While Job A is running, forcibly kill the Python process in Task Manager.
  4. Restart the server via `start.bat`.
  5. Inspect Queue: verify Job A automatically resumes from Chunk 20, and Job B (which was queued) is picked up and executed after Job A completes.
- **Expected Result:** Interrupted jobs resume from their last completed chunk; queued jobs are never abandoned as zombies.

---

### Test Suite 11: Frontend UI/UX, Themes & Accessibility
- **Test ID:** `TC-UI-01`
- **Objective:** Verify bilingual support, theme contrast, and responsive layout.
- **Steps:**
  1. Switch language between Arabic (RTL) and English (LTR): verify all menus, labels, and tables switch layout direction cleanly without broken alignment.
  2. Switch theme to "Modern Light": verify that **all text, labels, section headers, and table cells are clearly readable** with dark text on light backgrounds (minimum contrast 4.5:1).
  3. Resize browser window to mobile/tablet width (< 768px): verify sidebar and content layout remain navigable.
  4. In `TranscriptView.tsx`, mute audio and drag volume slider: verify audio element un-mutes automatically.
- **Expected Result:** High accessibility compliance, flawless Light theme contrast, and seamless bilingual switching.

---

## 3. Acceptance Sign-Off Matrix

| Component | Target Acceptance Criteria | Pass / Fail | Verified By |
| :--- | :--- | :---: | :---: |
| **Startup Scripts** | `start.bat` / `start.ps1` boots both servers reliably on fresh system | [ ] | |
| **Media Probing** | 10 GB file probe consumes < 500 MB RAM (streaming probe) | [ ] | |
| **ASR Engine** | Zero CUDA device mismatch crashes; natural repetitions preserved | [ ] | |
| **Deduplication** | Single-word prepositions preserved across chunk boundaries | [ ] | |
| **Manual Editing** | Manual edits in `edited_text` preserved permanently; `raw_text` immutable | [ ] | |
| **AI Correction** | Suggestions apply cleanly; exact audio playback alignment; revert works | [ ] | |
| **Subtitle Export** | SRT/VTT exports reflect edited text; zero timestamp overlaps | [ ] | |
| **Queue Recovery** | Both active and queued jobs recover after unexpected backend termination | [ ] | |
| **UI Light Theme** | All text in Light mode meets WCAG 2.1 AA contrast requirements | [ ] | |
