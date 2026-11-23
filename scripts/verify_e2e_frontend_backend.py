"""
End-to-end verification script testing complete API lifecycle against running MixNote backend.
Uses httpx.
"""

import io
import time
import httpx

BASE_URL = "http://127.0.0.1:8000/api/v1"

def run_e2e_verification():
    print("============================================================")
    print(" MixNote End-to-End API Integration Verification")
    print("============================================================")

    client = httpx.Client(base_url=BASE_URL, timeout=30.0)

    # 1. Health
    res = client.get("/health")
    assert res.status_code == 200, f"Health check failed: {res.text}"
    print("[PASS] 1. Health check: OK")

    # 2. System Info
    res = client.get("/system-info")
    assert res.status_code == 200, f"System info failed: {res.text}"
    sys_data = res.json()
    assert "gpu" in sys_data and "ffmpeg" in sys_data
    print(f"[PASS] 2. System info: GPU={sys_data['gpu']['name']}, FFmpeg={sys_data['ffmpeg']['available']}")

    # 3. Engines
    res = client.get("/engines")
    assert res.status_code == 200
    engines = res.json()
    print(f"[PASS] 3. Registered Engines: {[e['engine_id'] for e in engines]}")

    # 4. Settings
    res = client.get("/settings")
    assert res.status_code == 200
    original_settings = res.json()
    print(f"[PASS] 4. Current Settings: default_engine={original_settings.get('default_engine')}")

    # Verify rejection of invalid settings (BUG-001)
    res_bad = client.put("/settings", json={"default_engine": "string"})
    assert res_bad.status_code == 422, f"Expected 422 for bad engine in settings, got {res_bad.status_code}"
    res_bad_dev = client.put("/settings", json={"preferred_device": "string"})
    assert res_bad_dev.status_code == 422, f"Expected 422 for bad device in settings, got {res_bad_dev.status_code}"
    print("[PASS] 4b. Invalid settings rejected with 422: OK")

    # Update settings
    res = client.put("/settings", json={"default_transcription_mode": "clean"})
    assert res.status_code == 200
    assert res.json()["default_transcription_mode"] == "clean"
    print("[PASS] 5. Settings update persistence: OK")

    # 5. Create synthetic WAV audio recording for upload
    import wave
    import struct

    wav_buf = io.BytesIO()
    with wave.open(wav_buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        # 1.5 seconds of silence
        samples = [0] * int(16000 * 1.5)
        raw_bytes = struct.pack(f"<{len(samples)}h", *samples)
        wf.writeframes(raw_bytes)
    wav_bytes = wav_buf.getvalue()

    # 6. Verify rejection of invalid engine and device before real job upload (BUG-001)
    bad_files = {"file": ("test_bad.wav", wav_bytes, "audio/wav")}
    bad_res = client.post("/transcriptions", files=bad_files, data={"engine": "string", "device": "string", "model": "string", "mode": "clean"})
    assert bad_res.status_code == 422, f"Expected 422 for bad engine upload, got {bad_res.status_code}"
    print("[PASS] 6a. Invalid engine/device upload rejected with 422: OK")

    # 6b. Upload valid transcription job
    files = {"file": ("test_egyptian_lecture.wav", wav_bytes, "audio/wav")}
    data = {
        "engine": "mock-asr",
        "model": "mock-v1",
        "device": "cpu",
        "mode": "clean",
    }
    res = client.post("/transcriptions", files=files, data=data)
    assert res.status_code == 201, f"Job creation failed: {res.text}"
    job = res.json()
    job_id = job["id"]
    print(f"[PASS] 6. Job uploaded & enqueued: ID={job_id}, status={job['status']}")

    # 7. Wait for processing completion (with mock-asr it completes within ~2s)
    max_wait = 25
    completed = False
    for i in range(max_wait):
        time.sleep(1)
        res = client.get(f"/transcriptions/{job_id}")
        assert res.status_code == 200
        job_data = res.json()
        status = job_data["status"]
        stage = job_data["current_stage"]
        print(f"   -> Progress: {job_data['progress_percentage']:.0f}% | Stage: {stage} | Status: {status}")
        if status == "completed":
            completed = True
            break
        elif status in ["failed", "cancelled"]:
            break

    assert completed, f"Job did not complete in time: status={job_data.get('status')}"
    print(f"[PASS] 7. Job processing completed successfully!")

    # 8. Retrieve Transcript
    res = client.get(f"/transcriptions/{job_id}/transcript")
    assert res.status_code == 200, f"Get transcript failed: {res.text}"
    t_data = res.json()
    print(f"[PASS] 8. Transcript retrieved: Version={t_data['version']}")
    print(f"   Raw text length: {len(t_data.get('raw_text') or '')} chars")
    print(f"   Formatted text length: {len(t_data.get('formatted_text') or '')} chars")

    # 9. Update Edited Transcript
    custom_edit = "النهارده هنتكلم عن Network Security وإزاي الـ Firewall بيحمي الشبكة بالتفصيل."
    res = client.put(f"/transcriptions/{job_id}/transcript", json={"edited_text": custom_edit})
    assert res.status_code == 200
    assert res.json()["edited_text"] == custom_edit
    assert res.json()["version"] >= 2
    print(f"[PASS] 9. Edited transcript updated and version incremented (v{res.json()['version']})")

    # 10. Verify Safe Media Stream Playback
    res = client.get(f"/transcriptions/{job_id}/media")
    assert res.status_code == 200, f"Media stream failed: {res.status_code}"
    assert res.headers["content-type"].startswith("audio/wav")
    assert len(res.content) > 0
    print(f"[PASS] 10. Safe audio streaming endpoint verified ({len(res.content)} bytes)")

    # 11. Multi-Format Document Exports
    for fmt in ["docx", "txt", "json", "srt", "vtt"]:
        res = client.get(f"/transcriptions/{job_id}/export?format={fmt}&text_source=edited")
        assert res.status_code == 200, f"Export format {fmt} failed: {res.status_code}"
        assert len(res.content) > 0
        print(f"[PASS] 11. Export format '{fmt}' verified ({len(res.content)} bytes)")

    # 12. Delete Job Cleanup
    res = client.delete(f"/transcriptions/{job_id}")
    assert res.status_code == 204
    # Verify 404
    res = client.get(f"/transcriptions/{job_id}")
    assert res.status_code == 404
    print("[PASS] 12. Job deleted & verified 404: OK")

    print("============================================================")
    print(" ALL 12 INTEGRATION CHECKS PASSED SUCCESSFULLY!")
    print("============================================================")

if __name__ == "__main__":
    run_e2e_verification()
