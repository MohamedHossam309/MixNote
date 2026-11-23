Write-Host "===================================================" -ForegroundColor Cyan
Write-Host " Starting MixNote - AI Transcription Studio" -ForegroundColor Green
Write-Host "===================================================" -ForegroundColor Cyan

$root = $PSScriptRoot
$uvPython = "C:\Users\84484\AppData\Roaming\uv\python\cpython-3.12-windows-x86_64-none\python.exe"

Write-Host "[1/2] Starting Backend (FastAPI)..." -ForegroundColor Yellow
if (Test-Path $uvPython) {
    Start-Process powershell -ArgumentList "-NoExit", "-Command", "`$env:PYTHONPATH='$root\backend;$root\.venv312\Lib\site-packages'; cd '$root\backend'; & '$uvPython' -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload"
} else {
    Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$root\backend'; & '$root\.venv312\Scripts\python.exe' -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload"
}

Write-Host "[2/2] Starting Frontend (Vite/React)..." -ForegroundColor Yellow
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$root\frontend'; npm run dev"

Start-Sleep -Seconds 3
Start-Process "http://localhost:5173"
Write-Host "`nMixNote running at http://localhost:5173" -ForegroundColor Green


