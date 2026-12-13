import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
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
        max_upload_size_mb: 20480,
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

describe('Frontend Upload Lifecycle & Integrity (Prompt 5.2D / P1-22)', () => {
  beforeEach(() => {
    localStorage.clear();
    vi.clearAllMocks();
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  // ── 15. Component unmount aborts active requests ──────────────────
  it('15. aborts in-flight upload requests when component unmounts', async () => {
    let capturedSignal: AbortSignal | undefined;
    vi.mocked(api.createUploadSession).mockResolvedValueOnce({
      session_id: 'sess-unmount-test',
      original_filename: 'lecture.mp4',
      file_size_bytes: 100 * 1024 * 1024,
      chunk_size_bytes: 64 * 1024 * 1024,
      total_chunks: 2,
      uploaded_chunks: 0,
      uploaded_bytes: 0,
      next_chunk_index: 0,
      progress_percentage: 0,
      status: 'active',
      created_at: new Date().toISOString(),
      updated_at: new Date().toISOString(),
      expires_at: new Date().toISOString(),
    });

    vi.mocked(api.uploadChunk).mockImplementation((_sid, _idx, _blob, _prog, signal) => {
      capturedSignal = signal;
      return new Promise((resolve, reject) => {
        if (signal) {
          signal.addEventListener('abort', () => {
            reject(new DOMException('Upload aborted', 'AbortError'));
          });
        }
      });
    });

    const { container, unmount } = render(
      <ThemeProvider>
        <BrowserRouter>
          <NewTranscription />
        </BrowserRouter>
      </ThemeProvider>
    );

    const file = new File(['dummy content'], 'lecture.mp4', { type: 'video/mp4' });
    Object.defineProperty(file, 'size', { value: 100 * 1024 * 1024 });

    const input = container.querySelector('input[type="file"]') as HTMLInputElement;
    fireEvent.change(input, { target: { files: [file] } });

    // Submit form / click transcribe
    const submitBtn = await waitFor(() => {
      const btn = container.querySelector('button[type="submit"]') as HTMLButtonElement;
      expect(btn).not.toBeNull();
      expect(btn.disabled).toBe(false);
      return btn;
    });
    fireEvent.click(submitBtn);

    await waitFor(() => {
      expect(api.createUploadSession).toHaveBeenCalled();
      expect(api.uploadChunk).toHaveBeenCalled();
    });

    expect(capturedSignal).toBeDefined();
    expect(capturedSignal?.aborted).toBe(false);

    // Unmount component (simulating user navigation)
    unmount();

    // Signal must be aborted on unmount
    expect(capturedSignal?.aborted).toBe(true);
  });

  // ── 16. Navigation does not leave duplicate upload loops running ──
  it('16. navigation away prevents chunk loop continuation', async () => {
    let chunkCallCount = 0;
    vi.mocked(api.createUploadSession).mockResolvedValueOnce({
      session_id: 'sess-nav-test',
      original_filename: 'lecture.mp4',
      file_size_bytes: 150 * 1024 * 1024,
      chunk_size_bytes: 50 * 1024 * 1024,
      total_chunks: 3,
      uploaded_chunks: 0,
      uploaded_bytes: 0,
      next_chunk_index: 0,
      progress_percentage: 0,
      status: 'active',
      created_at: new Date().toISOString(),
      updated_at: new Date().toISOString(),
      expires_at: new Date().toISOString(),
    });

    vi.mocked(api.uploadChunk).mockImplementation((_sid, _idx, _blob, _prog, signal) => {
      chunkCallCount++;
      return new Promise((resolve, reject) => {
        if (signal) {
          signal.addEventListener('abort', () => {
            reject(new DOMException('Upload aborted', 'AbortError'));
          });
        }
      });
    });

    const { container, unmount } = render(
      <ThemeProvider>
        <BrowserRouter>
          <NewTranscription />
        </BrowserRouter>
      </ThemeProvider>
    );

    const file = new File(['data'], 'lecture.mp4', { type: 'video/mp4' });
    Object.defineProperty(file, 'size', { value: 150 * 1024 * 1024 });

    const input = container.querySelector('input[type="file"]') as HTMLInputElement;
    fireEvent.change(input, { target: { files: [file] } });

    const submitBtn = await waitFor(() => {
      const btn = container.querySelector('button[type="submit"]') as HTMLButtonElement;
      expect(btn).not.toBeNull();
      expect(btn.disabled).toBe(false);
      return btn;
    });
    fireEvent.click(submitBtn);

    await waitFor(() => {
      expect(chunkCallCount).toBe(1);
    });

    // Unmount before chunk 0 finishes
    unmount();

    // Give time for any rogue loop to attempt chunk 1
    await new Promise((r) => setTimeout(r, 100));

    // Must NOT have started chunk 1
    expect(chunkCallCount).toBe(1);
  });

  // ── 17. Repeated user actions cannot start duplicate upload loops ─
  it('17. repeated user clicks cannot spawn duplicate upload loops', async () => {
    vi.mocked(api.createUploadSession).mockImplementation(
      () =>
        new Promise((resolve) =>
          setTimeout(
            () =>
              resolve({
                session_id: 'sess-dedup-test',
                original_filename: 'lecture.mp4',
                file_size_bytes: 10 * 1024 * 1024,
                chunk_size_bytes: 10 * 1024 * 1024,
                total_chunks: 1,
                uploaded_chunks: 0,
                uploaded_bytes: 0,
                next_chunk_index: 0,
                progress_percentage: 0,
                status: 'active',
                created_at: new Date().toISOString(),
                updated_at: new Date().toISOString(),
                expires_at: new Date().toISOString(),
              }),
            50
          )
        )
    );

    const { container } = render(
      <ThemeProvider>
        <BrowserRouter>
          <NewTranscription />
        </BrowserRouter>
      </ThemeProvider>
    );

    const file = new File(['data'], 'lecture.mp4', { type: 'video/mp4' });
    Object.defineProperty(file, 'size', { value: 10 * 1024 * 1024 });

    const input = container.querySelector('input[type="file"]') as HTMLInputElement;
    fireEvent.change(input, { target: { files: [file] } });

    const submitBtn = await waitFor(() => {
      const btn = container.querySelector('button[type="submit"]') as HTMLButtonElement;
      expect(btn).not.toBeNull();
      expect(btn.disabled).toBe(false);
      return btn;
    });

    // Repeated fast clicks
    fireEvent.click(submitBtn);
    fireEvent.click(submitBtn);
    fireEvent.click(submitBtn);

    await waitFor(() => {
      expect(api.createUploadSession).toHaveBeenCalledTimes(1);
    });
  });

  // ── 18. Cancelled requests do not update unmounted component ──────
  it('18. aborted requests on unmount do not perform state updates or throw warnings', async () => {
    const consoleErrorSpy = vi.spyOn(console, 'error').mockImplementation(() => {});

    vi.mocked(api.createUploadSession).mockResolvedValueOnce({
      session_id: 'sess-no-leak',
      original_filename: 'lecture.mp4',
      file_size_bytes: 50 * 1024 * 1024,
      chunk_size_bytes: 50 * 1024 * 1024,
      total_chunks: 1,
      uploaded_chunks: 0,
      uploaded_bytes: 0,
      next_chunk_index: 0,
      progress_percentage: 0,
      status: 'active',
      created_at: new Date().toISOString(),
      updated_at: new Date().toISOString(),
      expires_at: new Date().toISOString(),
    });

    vi.mocked(api.uploadChunk).mockImplementation((_sid, _idx, _blob, _prog, signal) => {
      return new Promise((resolve, reject) => {
        signal?.addEventListener('abort', () => {
          reject(new DOMException('Upload aborted', 'AbortError'));
        });
      });
    });

    const { container, unmount } = render(
      <ThemeProvider>
        <BrowserRouter>
          <NewTranscription />
        </BrowserRouter>
      </ThemeProvider>
    );

    const file = new File(['data'], 'lecture.mp4', { type: 'video/mp4' });
    Object.defineProperty(file, 'size', { value: 50 * 1024 * 1024 });

    const input = container.querySelector('input[type="file"]') as HTMLInputElement;
    fireEvent.change(input, { target: { files: [file] } });

    const submitBtn = await waitFor(() => {
      const btn = container.querySelector('button[type="submit"]') as HTMLButtonElement;
      expect(btn).not.toBeNull();
      expect(btn.disabled).toBe(false);
      return btn;
    });
    fireEvent.click(submitBtn);

    await waitFor(() => {
      expect(api.uploadChunk).toHaveBeenCalled();
    });

    unmount();

    // Verify no unmounted state update warnings occurred
    const errorCalls = consoleErrorSpy.mock.calls
      .map((c) => c.join(' '))
      .filter((msg) => msg.includes('unmounted') || msg.includes('state update'));
    expect(errorCalls).toHaveLength(0);
  });

  // ── 19. Retry behavior remains safe after interrupted request ─────
  it('19. retry resumes safely from the last verified chunk offset', async () => {
    vi.mocked(api.createUploadSession).mockResolvedValueOnce({
      session_id: 'sess-retry-test',
      original_filename: 'lecture.mp4',
      file_size_bytes: 120 * 1024 * 1024,
      chunk_size_bytes: 60 * 1024 * 1024,
      total_chunks: 2,
      uploaded_chunks: 0,
      uploaded_bytes: 0,
      next_chunk_index: 0,
      progress_percentage: 0,
      status: 'active',
      created_at: new Date().toISOString(),
      updated_at: new Date().toISOString(),
      expires_at: new Date().toISOString(),
    });

    // First attempt: chunk 0 fails with network error
    vi.mocked(api.uploadChunk).mockRejectedValueOnce(new Error('Network disconnected'));

    const { container } = render(
      <ThemeProvider>
        <BrowserRouter>
          <NewTranscription />
        </BrowserRouter>
      </ThemeProvider>
    );

    const file = new File(['data'], 'lecture.mp4', { type: 'video/mp4' });
    Object.defineProperty(file, 'size', { value: 120 * 1024 * 1024 });

    const input = container.querySelector('input[type="file"]') as HTMLInputElement;
    fireEvent.change(input, { target: { files: [file] } });

    const submitBtn = await waitFor(() => {
      const btn = container.querySelector('button[type="submit"]') as HTMLButtonElement;
      expect(btn).not.toBeNull();
      expect(btn.disabled).toBe(false);
      return btn;
    });
    fireEvent.click(submitBtn);

    // Verify enters interrupted state
    expect(await screen.findByText(/interrupted/i)).toBeInTheDocument();

    // Resume response: server reports chunk 0 ready to be resumed
    vi.mocked(api.resumeUploadSession).mockResolvedValueOnce({
      session_id: 'sess-retry-test',
      original_filename: 'lecture.mp4',
      file_size_bytes: 120 * 1024 * 1024,
      chunk_size_bytes: 60 * 1024 * 1024,
      total_chunks: 2,
      uploaded_chunks: 0,
      uploaded_bytes: 0,
      next_chunk_index: 0,
      progress_percentage: 0,
      status: 'active',
      created_at: new Date().toISOString(),
      updated_at: new Date().toISOString(),
      expires_at: new Date().toISOString(),
    });

    vi.mocked(api.uploadChunk).mockResolvedValueOnce({
      session_id: 'sess-retry-test',
      chunk_index: 0,
      chunk_bytes: 60 * 1024 * 1024,
      uploaded_bytes: 60 * 1024 * 1024,
      total_bytes: 120 * 1024 * 1024,
      uploaded_chunks: 1,
      total_chunks: 2,
      next_chunk_index: 1,
      progress_percentage: 50,
      is_complete: false,
      status: 'active',
    });

    vi.mocked(api.uploadChunk).mockResolvedValueOnce({
      session_id: 'sess-retry-test',
      chunk_index: 1,
      chunk_bytes: 60 * 1024 * 1024,
      uploaded_bytes: 120 * 1024 * 1024,
      total_bytes: 120 * 1024 * 1024,
      uploaded_chunks: 2,
      total_chunks: 2,
      next_chunk_index: 2,
      progress_percentage: 100,
      is_complete: true,
      status: 'active',
    });

    vi.mocked(api.finalizeUploadSession).mockResolvedValueOnce({
      id: 'job-12345',
      original_filename: 'lecture.mp4',
      file_size: 120 * 1024 * 1024,
      duration_seconds: 60,
      status: 'queued',
      progress_percentage: 0,
      current_stage: 'queued',
      selected_engine: 'qwen-cleo',
      selected_model: 'mohammedaly22/QwenCleo-ASR',
      selected_device: 'auto',
      selected_mode: 'clean',
      processing_mode: 'transcript_only',
      created_at: new Date().toISOString(),
      updated_at: new Date().toISOString(),
    });

    // Click resume button
    const resumeBtn = await screen.findByRole('button', { name: /resume/i });
    fireEvent.click(resumeBtn);

    await waitFor(() => {
      expect(api.resumeUploadSession).toHaveBeenCalledWith('sess-retry-test');
      expect(api.finalizeUploadSession).toHaveBeenCalledWith('sess-retry-test');
    });
  });
});
