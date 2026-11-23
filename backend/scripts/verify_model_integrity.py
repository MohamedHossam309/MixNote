"""
File integrity and SHA-256 verification for:
mohammedaly22/whisper-large-v3-turbo-egyptian-code-switching
"""

import hashlib
import json
import sys
import time
from pathlib import Path

EXPECTED_SHA256 = "50a9a1cba2ca8c4889b2cc4fcfb7b6b294aecc4d900868da5a462923ff420364"
EXPECTED_SIZE = 1617825448

model_dir = Path(__file__).resolve().parent.parent / "data" / "models" / "whisper-egyptian-code-switching"
weights_file = model_dir / "model.safetensors"

print("=" * 70)
print("MIXNOTE MODEL INTEGRITY & SHA-256 VERIFICATION")
print("=" * 70)
print(f"Directory: {model_dir}")
print(f"Weights:   {weights_file}")

# 1. Check all required files
required_files = [
    "config.json",
    "generation_config.json",
    "processor_config.json",
    "tokenizer.json",
    "tokenizer_config.json",
    "README.md",
    "model.safetensors",
]

missing = []
for rf in required_files:
    fpath = model_dir / rf
    if not fpath.exists():
        missing.append(rf)
    else:
        sz = fpath.stat().st_size
        print(f"  [OK] {rf:<24} {sz:>12,d} bytes ({sz / (1024*1024):.2f} MB)")

if missing:
    print(f"\nERROR: Missing required files: {missing}")
    sys.exit(1)

# 2. Check file size
actual_size = weights_file.stat().st_size
print("\n" + "-" * 70)
print(f"Expected Size: {EXPECTED_SIZE:,d} bytes")
print(f"Actual Size:   {actual_size:,d} bytes")
if actual_size != EXPECTED_SIZE:
    print(f"ERROR: File size mismatch! Expected {EXPECTED_SIZE}, got {actual_size}")
    sys.exit(1)
print("  [OK] Exact size match!")

# 3. Read SafeTensors metadata
print("\n" + "-" * 70)
print("Checking SafeTensors structure...")
try:
    from safetensors import safe_open
    with safe_open(str(weights_file), framework="pt", device="cpu") as f:
        keys = list(f.keys())
        metadata = f.metadata()
        print(f"  [OK] SafeTensors loaded successfully!")
        print(f"  Number of tensor keys: {len(keys)}")
        print(f"  Sample tensor keys:    {keys[:5]}")
        print(f"  Header metadata:       {metadata}")
except Exception as e:
    print(f"ERROR reading SafeTensors: {e}")
    sys.exit(1)

# 4. Independent SHA-256 calculation
print("\n" + "-" * 70)
print("Computing independent SHA-256 hash (streaming 16MB blocks)...")
t0 = time.time()
hasher = hashlib.sha256()
with open(weights_file, "rb") as f:
    while True:
        chunk = f.read(16 * 1024 * 1024)
        if not chunk:
            break
        hasher.update(chunk)

calc_sha256 = hasher.hexdigest().lower()
t_calc = time.time() - t0

print(f"Computation Time: {t_calc:.2f} seconds")
print(f"Calculated SHA-256: {calc_sha256}")
print(f"Expected SHA-256:   {EXPECTED_SHA256}")

if calc_sha256 == EXPECTED_SHA256:
    print("\n>>> SHA-256 VERIFICATION: SUCCESS (100% BIT-FOR-BIT MATCH) <<<")
else:
    print("\n>>> SHA-256 VERIFICATION: FAILED (MISMATCH) <<<")
    sys.exit(1)

# Save result to json
result = {
    "model_dir": str(model_dir),
    "weights_file": str(weights_file),
    "size_bytes": actual_size,
    "expected_size_bytes": EXPECTED_SIZE,
    "calculated_sha256": calc_sha256,
    "expected_sha256": EXPECTED_SHA256,
    "verified": True,
    "tensor_count": len(keys),
    "verification_time_seconds": round(t_calc, 2),
}
out_json = model_dir.parent.parent / "benchmark" / "model_integrity_verification.json"
out_json.parent.mkdir(parents=True, exist_ok=True)
with open(out_json, "w", encoding="utf-8") as out_f:
    json.dump(result, out_f, indent=2)
print(f"Verification report saved to: {out_json}")

