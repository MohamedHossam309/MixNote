# MixNote – AI Transcription Studio

> **Local-first AI-powered audio transcription with Arabic-English code-switching support.**

## Quick Start

### Prerequisites

- Python 3.11+ (tested with 3.14)
- Node.js 18+ (tested with 24)
- FFmpeg (install via `winget install Gyan.FFmpeg`)
- NVIDIA GPU recommended (works on CPU too)

### Backend Setup

```powershell
# Create virtual environment
python -m venv .venv
.venv\Scripts\activate

# Install PyTorch with CUDA support
pip install torch --index-url https://download.pytorch.org/whl/cu126

# Install backend dependencies
pip install fastapi uvicorn[standard] sqlalchemy aiosqlite alembic pydantic pydantic-settings python-multipart websockets aiofiles python-docx

# Copy environment config
copy .env.example .env

# Run the backend server
cd backend
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

### Frontend Setup

```powershell
cd frontend
npm install
npm run dev
```

### Access

- Frontend: http://localhost:5173
- Backend API: http://localhost:8000/api/docs

## Architecture

See the [Architecture Plan](docs/architecture.md) for the full design documentation.

## License

MIT
