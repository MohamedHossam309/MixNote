"""
Explicit model downloader script for mohammedaly22/whisper-large-v3-turbo-egyptian-code-switching.
Uses ModelDownloadManager to download and verify model files to local dedicated directory.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

# Add backend to sys.path
backend_dir = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(backend_dir))

from app.services.model_downloader import get_model_download_manager

MODEL_ID = "mohammedaly22/whisper-large-v3-turbo-egyptian-code-switching"


def main():
    manager = get_model_download_manager()
    print("=" * 60)
    print(f"MixNote Explicit Model Installation: {MODEL_ID}")
    print("=" * 60)

    meta = manager.get_model_metadata(MODEL_ID)
    if not meta:
        print(f"ERROR: Model {MODEL_ID} is not registered!")
        sys.exit(1)

    local_dir = manager.get_model_local_dir(MODEL_ID)
    print(f"Display Name: {meta['display_name']}")
    print(f"Expected Size: {meta['size_display']} (~{meta['expected_size_bytes'] / (1024*1024):.1f} MB)")
    print(f"Destination: {local_dir}")
    print(f"License: {meta['license']}")
    print(f"Target: {meta['target']}")

    if manager.is_model_downloaded(MODEL_ID):
        print(f"SUCCESS: Model '{MODEL_ID}' is already downloaded and verified locally!")
        sys.exit(0)

    print("\nInitiating download...")
    res = manager.start_download(MODEL_ID)
    print("Start result:", res)

    tracker = manager._active_downloads.get(MODEL_ID)
    t0 = time.time()
    last_pct = -1.0

    while True:
        time.sleep(2.0)
        status_info = manager.get_model_status(MODEL_ID)
        prog = status_info.get("download_progress")
        if prog:
            pct = prog.get("progress_percentage", 0.0)
            dl_mb = prog.get("downloaded_bytes", 0) / (1024 * 1024)
            tot_mb = prog.get("total_bytes", 1) / (1024 * 1024)
            speed = prog.get("speed_kbps", 0.0)
            status = prog.get("status", "unknown")

            if abs(pct - last_pct) >= 1.0 or status != "downloading":
                last_pct = pct
                print(f"[{time.strftime('%H:%M:%S')}] {status.upper()} | {pct:.1f}% ({dl_mb:.1f} MB / {tot_mb:.1f} MB) | Speed: {speed:.1f} KB/s", flush=True)

            if status in ("ready", "failed", "cancelled"):
                break
        else:
            if status_info.get("readiness_status") == "ready":
                print("Model marked as ready!", flush=True)
                break

    if manager.is_model_downloaded(MODEL_ID):
        elapsed = time.time() - t0
        print("\n" + "=" * 60, flush=True)
        print(f"DOWNLOAD COMPLETE & VERIFIED in {elapsed:.1f}s!", flush=True)
        print(f"Stored in: {local_dir}", flush=True)
        for f in sorted(local_dir.glob("*")):
            if f.is_file():
                print(f"  {f.name}: {f.stat().st_size / (1024*1024):.2f} MB ({f.stat().st_size} bytes)", flush=True)
        print("=" * 60, flush=True)
    else:
        err = tracker.error_message if tracker else "Unknown verification error"
        print(f"\nERROR: Download finished but verification failed: {err}", flush=True)
        sys.exit(1)


if __name__ == "__main__":
    main()

