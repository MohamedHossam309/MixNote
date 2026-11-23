# MixNote – Setup Script (Windows PowerShell)
# Run this script to set up the development environment.

Write-Host ""
Write-Host "========================================" -ForegroundColor Cyan
Write-Host "  MixNote – AI Transcription Studio"     -ForegroundColor Cyan
Write-Host "  Development Setup"                     -ForegroundColor Cyan
Write-Host "========================================" -ForegroundColor Cyan
Write-Host ""

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot

# ── Check Prerequisites ──────────────────────────────────────────

Write-Host "[1/6] Checking prerequisites..." -ForegroundColor Yellow

# Python
$pythonVersion = python --version 2>&1
if ($LASTEXITCODE -ne 0) {
    Write-Host "  ERROR: Python not found. Install Python 3.11+ from python.org" -ForegroundColor Red
    exit 1
}
Write-Host "  Python: $pythonVersion" -ForegroundColor Green

# Node.js
$nodeVersion = node --version 2>&1
if ($LASTEXITCODE -ne 0) {
    Write-Host "  ERROR: Node.js not found. Install from nodejs.org" -ForegroundColor Red
    exit 1
}
Write-Host "  Node.js: $nodeVersion" -ForegroundColor Green

# FFmpeg
$ffmpegPath = Get-Command ffmpeg -ErrorAction SilentlyContinue
if ($ffmpegPath) {
    Write-Host "  FFmpeg: $($ffmpegPath.Source)" -ForegroundColor Green
} else {
    Write-Host "  WARNING: FFmpeg not found on PATH." -ForegroundColor Yellow
    Write-Host "  Install with: winget install Gyan.FFmpeg" -ForegroundColor Yellow
    Write-Host "  The app will try to auto-detect WinGet installations." -ForegroundColor Yellow
}

# ── Python Virtual Environment ───────────────────────────────────

Write-Host ""
Write-Host "[2/6] Setting up Python virtual environment..." -ForegroundColor Yellow

if (-not (Test-Path "$ProjectRoot\.venv")) {
    python -m venv "$ProjectRoot\.venv"
    Write-Host "  Created .venv" -ForegroundColor Green
} else {
    Write-Host "  .venv already exists" -ForegroundColor Green
}

$pip = "$ProjectRoot\.venv\Scripts\pip.exe"
$python = "$ProjectRoot\.venv\Scripts\python.exe"

# ── Install PyTorch ──────────────────────────────────────────────

Write-Host ""
Write-Host "[3/6] Installing PyTorch (CUDA 12.6)..." -ForegroundColor Yellow
Write-Host "  This may take several minutes for the first download." -ForegroundColor Gray

& $pip install torch --index-url https://download.pytorch.org/whl/cu126 --quiet
if ($LASTEXITCODE -ne 0) {
    Write-Host "  WARNING: CUDA PyTorch failed. Trying CPU-only version..." -ForegroundColor Yellow
    & $pip install torch --quiet
}
Write-Host "  PyTorch installed" -ForegroundColor Green

# ── Install Backend Dependencies ─────────────────────────────────

Write-Host ""
Write-Host "[4/6] Installing backend dependencies..." -ForegroundColor Yellow

& $pip install fastapi "uvicorn[standard]" sqlalchemy aiosqlite alembic pydantic pydantic-settings python-multipart websockets aiofiles python-docx httpx pytest --quiet
Write-Host "  Backend dependencies installed" -ForegroundColor Green

# ── Environment File ─────────────────────────────────────────────

Write-Host ""
Write-Host "[5/6] Setting up configuration..." -ForegroundColor Yellow

if (-not (Test-Path "$ProjectRoot\.env")) {
    Copy-Item "$ProjectRoot\.env.example" "$ProjectRoot\.env"
    Write-Host "  Created .env from .env.example" -ForegroundColor Green
} else {
    Write-Host "  .env already exists" -ForegroundColor Green
}

# ── Frontend Setup ───────────────────────────────────────────────

Write-Host ""
Write-Host "[6/6] Setting up frontend..." -ForegroundColor Yellow

if (Test-Path "$ProjectRoot\frontend\package.json") {
    Push-Location "$ProjectRoot\frontend"
    npm install --silent
    Pop-Location
    Write-Host "  Frontend dependencies installed" -ForegroundColor Green
} else {
    Write-Host "  Frontend not yet initialized (will be set up in Stage 2)" -ForegroundColor Yellow
}

# ── Done ─────────────────────────────────────────────────────────

Write-Host ""
Write-Host "========================================" -ForegroundColor Cyan
Write-Host "  Setup Complete!" -ForegroundColor Green
Write-Host "========================================" -ForegroundColor Cyan
Write-Host ""
Write-Host "To start the backend:" -ForegroundColor White
Write-Host "  .venv\Scripts\activate" -ForegroundColor Gray
Write-Host "  cd backend" -ForegroundColor Gray
Write-Host "  python -m uvicorn app.main:app --reload" -ForegroundColor Gray
Write-Host ""
Write-Host "API docs will be at: http://127.0.0.1:8000/api/docs" -ForegroundColor White
Write-Host ""
