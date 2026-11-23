import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen } from '@testing-library/react';
import { BrowserRouter } from 'react-router-dom';
import { ThemeProvider } from '../context/ThemeContext';
import { Sidebar } from '../components/layout/Sidebar';
import { Dashboard } from '../pages/Dashboard';
import { NewTranscription } from '../pages/NewTranscription';
import { Settings } from '../pages/Settings';
import '../i18n';

// Mock API client
vi.mock('../api/client', () => ({
  api: {
    getHealth: vi.fn().mockResolvedValue({ status: 'ok', service: 'MixNote' }),
    getSystemInfo: vi.fn().mockResolvedValue({
      service: 'MixNote',
      platform: { system: 'Windows', release: '11', machine: 'AMD64' },
      gpu: { available: true, name: 'Quadro T1000', vram_free_mb: 3000, vram_total_mb: 4096 },
      ffmpeg: { available: true, version: '9.0.2' },
      ram: { available_mb: 16000, total_mb: 32000, percent: 50 },
      disk: { free_gb: 150, total_gb: 500, percent: 70 },
    }),
    getModelStatus: vi.fn().mockResolvedValue({ loaded: false }),
    getEngines: vi.fn().mockResolvedValue([
      {
        engine_id: 'qwen-cleo',
        display_name: 'QwenCleo-ASR',
        model_id: 'mohammedaly22/QwenCleo-ASR',
        is_installed: true,
        is_loaded: false,
      },
      {
        engine_id: 'mock-asr',
        display_name: 'Mock ASR Engine',
        model_id: 'mock-v1',
        is_installed: true,
        is_loaded: false,
      },
    ]),
    getModels: vi.fn().mockResolvedValue([
      {
        engine: 'qwen-cleo',
        model_id: 'mohammedaly22/QwenCleo-ASR',
        display_name: 'QwenCleo-ASR 1.7B',
        recommended: true,
      },
    ]),
    listTranscriptions: vi.fn().mockResolvedValue({
      items: [
        {
          id: 'test-job-1',
          original_filename: 'lecture_arabic.mp3',
          file_size: 1048576,
          duration_seconds: 120.5,
          selected_engine: 'qwen-cleo',
          selected_device: 'cuda',
          selected_mode: 'clean',
          status: 'completed',
          progress_percentage: 100,
          total_chunks: 6,
          completed_chunks: 6,
          current_stage: 'completed',
          created_at: new Date().toISOString(),
        },
      ],
      total: 1,
      page: 1,
      page_size: 20,
    }),
    getSettings: vi.fn().mockResolvedValue({
      default_engine: 'qwen-cleo',
      default_model: 'mohammedaly22/QwenCleo-ASR',
      preferred_device: 'auto',
      default_transcription_mode: 'clean',
      default_export_format: 'docx',
    }),
    updateSettings: vi.fn().mockResolvedValue({}),
  },
}));

describe('Frontend UI Components Integration', () => {
  beforeEach(() => {
    localStorage.clear();
  });

  it('renders Sidebar with branding and navigation links', () => {
    render(
      <ThemeProvider>
        <BrowserRouter>
          <Sidebar activeJobsCount={2} />
        </BrowserRouter>
      </ThemeProvider>
    );

    expect(screen.getByText('MixNote')).toBeInTheDocument();
    expect(screen.getByText('لوحة التحكم')).toBeInTheDocument();
    expect(screen.getByText('تفريغ جديد')).toBeInTheDocument();
    expect(screen.getByText('طابور المعالجة')).toBeInTheDocument();
    expect(screen.getByText('2')).toBeInTheDocument(); // active badge
  });

  it('renders Dashboard with real hardware and job statistics', async () => {
    render(
      <ThemeProvider>
        <BrowserRouter>
          <Dashboard />
        </BrowserRouter>
      </ThemeProvider>
    );

    expect(await screen.findByText('مرحباً بك في MixNote Studio')).toBeInTheDocument();
    expect(await screen.findByText('lecture_arabic.mp3')).toBeInTheDocument();
  });

  it('renders NewTranscription upload dropzone and controls', async () => {
    render(
      <ThemeProvider>
        <BrowserRouter>
          <NewTranscription />
        </BrowserRouter>
      </ThemeProvider>
    );

    expect(await screen.findByText('رفع تسجيل صوتي أو مرئي')).toBeInTheDocument();
    expect(await screen.findByText('اسحب وأفلت الملف الصوتي أو المرئي هنا')).toBeInTheDocument();
  });

  it('renders Settings page with persistent options', async () => {
    render(
      <ThemeProvider>
        <BrowserRouter>
          <Settings />
        </BrowserRouter>
      </ThemeProvider>
    );

    expect(await screen.findByText('إعدادات الاستوديو')).toBeInTheDocument();
    expect(await screen.findByText('العربية (Arabic - RTL)')).toBeInTheDocument();
  });
});
