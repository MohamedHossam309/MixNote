@echo off
title MixNote - AI Transcription Studio
echo ===================================================
echo Starting MixNote - AI Transcription Studio
echo ===================================================

set UV_PYTHON=C:\Users\84484\AppData\Roaming\uv\python\cpython-3.12-windows-x86_64-none\python.exe

echo [1/2] Starting FastAPI Backend on http://127.0.0.1:8000 ...
if exist "%UV_PYTHON%" (
    start "MixNote Backend" cmd /k "cd /d "%~dp0backend" && set PYTHONPATH=%~dp0backend;%~dp0.venv312\Lib\site-packages && "%UV_PYTHON%" -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload"
) else (
    start "MixNote Backend" cmd /k "cd /d "%~dp0backend" && ..\.venv312\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload"
)

echo [2/2] Starting React Frontend on http://localhost:5173 ...
start "MixNote Frontend" cmd /k "cd /d "%~dp0frontend" && npm run dev"

echo ===================================================
echo MixNote is starting up!
echo - Frontend: http://localhost:5173
echo - Backend API Docs: http://127.0.0.1:8000/docs
echo ===================================================
timeout /t 3 >nul
start http://localhost:5173


