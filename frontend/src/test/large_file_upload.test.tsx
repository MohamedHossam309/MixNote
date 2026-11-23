import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { BrowserRouter } from 'react-router-dom';
import { ThemeProvider } from '../context/ThemeContext';
import { NewTranscription } from '../pages/NewTranscription';
import { api } from '../api/client';
import '../i18n';

vi.mock('../api/client', () => ({
  api: {
    getHealth: vi.fn().mockResolvedValue({ status: 'ok', service: 'MixNote' }),
    getSystemInfo: vi.fn().mockResolvedValue({
      service: 'MixNote',
      platform: { system: 'Windows', release: '11', machine: 'AMD64' },
      gpu: { available: true, name: 'Quadro T1000', vram_free_mb: 3000, vram_total_mb: 4096 },
      ffmpeg: { available: true, version: '9.0.2' },
      config: {
        max_upload_size_mb: 20480, // 20 GB
        max_upload_size_bytes: 20480 * 1024 * 1024,
        upload_chunk_size_mb: 64,
        upload_safety_margin_mb: 2048,
      },
    }),
    getModelStatus: vi.fn().mockResolvedValue({ loaded: false }),
    getEngines: vi.fn().mockResolvedValue([
      {
        engine_id: 'qwen-cleo',
        display_name: 'QwenCleo-ASR',
        model_id: 'mohammedaly22/QwenCleo-ASR',
        is_installed: true,
        is_loaded: false,
        weights_available: true,
      },
    ]),
    getModels: vi.fn().mockResolvedValue([
      {
        engine: 'qwen-cleo',
        model_id: 'mohammedaly22/QwenCleo-ASR',
        display_name: 'QwenCleo-ASR 1.7B',
        recommended: true,
        readiness_status: 'ready',
        is_downloaded: true,
      },
    ]),
    getSettings: vi.fn().mockResolvedValue({
      default_engine: 'qwen-cleo',
      default_model: 'mohammedaly22/QwenCleo-ASR',
      preferred_device: 'auto',
      default_transcription_mode: 'clean',
      default_export_format: 'docx',
    }),
    createUploadSession: vi.fn(),
    getUploadSession: vi.fn(),
    uploadChunk: vi.fn(),
    finalizeUploadSession: vi.fn(),
    pauseUploadSession: vi.fn(),
    resumeUploadSession: vi.fn(),
    cancelUploadSession: vi.fn(),
  },
}));

describe('Large File Upload & Resumable Chunking System (Frontend)', () => {
  beforeEach(() => {
    localStorage.clear();
    vi.clearAllMocks();
  });

  it('displays the 20 GB upload limit in the upload dropzone', async () => {
    render(
      <ThemeProvider>
        <BrowserRouter>
          <NewTranscription />
        </BrowserRouter>
      </ThemeProvider>
    );

    // Should indicate up to 20 GB support
    expect(await screen.findByText(/20 GB/i)).toBeInTheDocument();
  });

  it('rejects a file exceeding the 20 GB limit (e.g. 25 GB file)', async () => {
    const { container } = render(
      <ThemeProvider>
        <BrowserRouter>
          <NewTranscription />
        </BrowserRouter>
      </ThemeProvider>
    );

    const input = container.querySelector('input[type="file"]') as HTMLInputElement;
    expect(input).toBeInTheDocument();

    // 25 GB file = 25 * 1024 * 1024 * 1024 bytes
    const oversizedFile = new File(['x'], 'huge_recording.mkv', { type: 'video/x-matroska' });
    Object.defineProperty(oversizedFile, 'size', { value: 25 * 1024 * 1024 * 1024 });

    fireEvent.change(input, { target: { files: [oversizedFile] } });

    expect(
      await screen.findByText(/exceeds maximum allowed upload size/i)
    ).toBeInTheDocument();
  });

  it('accepts an 11.31 GB MKV file and shows chunk count calculation', async () => {
    const { container } = render(
      <ThemeProvider>
        <BrowserRouter>
          <NewTranscription />
        </BrowserRouter>
      </ThemeProvider>
    );

    const input = container.querySelector('input[type="file"]') as HTMLInputElement;

    // 11.31 GB = 12,143,765,914 bytes
    const largeMkv = new File(['fake-mkv-data'], 'lecture_session.mkv', { type: 'video/x-matroska' });
    Object.defineProperty(largeMkv, 'size', { value: 12143765914 });

    fireEvent.change(input, { target: { files: [largeMkv] } });

    // Should display the file name and chunk calculation (12143765914 / (64*1024*1024) = 181 chunks)
    expect(await screen.findByText('lecture_session.mkv')).toBeInTheDocument();
    expect(await screen.findByText(/181 Chunks/i)).toBeInTheDocument();
  });

  it('detects a saved resumable session in localStorage and offers resume', async () => {
    const savedSession = {
      sessionId: 'session-resume-123',
      filename: 'lecture_session.mkv',
      fileSize: 12143765914,
      totalChunks: 181,
      uploadedChunks: 60,
      chunkSize: 64 * 1024 * 1024,
      engine: 'qwen-cleo',
      model: 'mohammedaly22/QwenCleo-ASR',
      device: 'auto',
      mode: 'clean',
    };
    localStorage.setItem('mixnote_resumable_upload_session', JSON.stringify(savedSession));

    (api.getUploadSession as any).mockResolvedValue({
      session_id: 'session-resume-123',
      status: 'paused',
      uploaded_chunks: 60,
      total_chunks: 181,
      file_size_bytes: 12143765914,
    });

    const { container } = render(
      <ThemeProvider>
        <BrowserRouter>
          <NewTranscription />
        </BrowserRouter>
      </ThemeProvider>
    );

    const input = container.querySelector('input[type="file"]') as HTMLInputElement;
    const matchingFile = new File(['x'], 'lecture_session.mkv', { type: 'video/x-matroska' });
    Object.defineProperty(matchingFile, 'size', { value: 12143765914 });

    fireEvent.change(input, { target: { files: [matchingFile] } });

    expect(await screen.findByText('Unfinished Upload Session Detected')).toBeInTheDocument();
    expect(screen.getByText(/60 of 181 chunks uploaded/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Resume Upload/i })).toBeInTheDocument();
  });
});

