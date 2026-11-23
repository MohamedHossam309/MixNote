import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { BrowserRouter } from 'react-router-dom';
import { ThemeProvider } from '../context/ThemeContext';
import { Dashboard } from '../pages/Dashboard';
import { NewTranscription } from '../pages/NewTranscription';
import { Settings } from '../pages/Settings';
import '../i18n';

vi.mock('../api/client', () => ({
  api: {
    getHealth: vi.fn().mockResolvedValue({ status: 'ok', service: 'MixNote' }),
    getSystemInfo: vi.fn().mockResolvedValue({
      service: 'MixNote',
      platform: { system: 'Windows', release: '11', machine: 'AMD64' },
      gpu: { available: true, name: 'Quadro T1000', vram_free_mb: 3000, vram_total_mb: 4096 },
      ffmpeg: {
        available: true,
        version: '7.1',
        path: 'C:\\Users\\84484\\AppData\\Local\\Microsoft\\WinGet\\Packages\\Gyan.FFmpeg\\bin\\ffmpeg.exe',
      },
      ram: { available_mb: 16000, total_mb: 32000, percent: 50 },
      disk: { free_gb: 150, total_gb: 500, percent: 70 },
    }),
    getModelStatus: vi.fn().mockResolvedValue({ loaded: false }),
    getEngines: vi.fn().mockResolvedValue([
      {
        engine_id: 'mock-asr',
        display_name: 'Mock ASR Engine',
        model_id: 'mock-v1',
        default_model: 'mock-v1',
        supported_devices: ['auto', 'cpu'],
        supported_precisions: ['float32'],
        supports_timestamps: true,
        timestamp_granularity: 'chunk',
        supported_languages: ['ar', 'en'],
        description: 'Mock',
        is_installed: true,
        weights_available: true,
        readiness_status: 'ready',
        status_message: 'Engine ready',
      },
    ]),
    getModels: vi.fn().mockResolvedValue([
      {
        engine: 'mock-asr',
        model_id: 'mock-v1',
        display_name: 'Mock Model',
        recommended: true,
        target: 'Testing',
        required_vram_mb: 0,
        supports_gpu: true,
        supports_cpu: true,
      },
    ]),
    getSettings: vi.fn().mockResolvedValue({
      default_engine: 'string',
      default_model: 'string',
      preferred_device: 'string',
      default_transcription_mode: 'clean',
      default_export_format: 'docx',
    }),
    listTranscriptions: vi.fn().mockResolvedValue({ items: [], total: 0 }),
    getTranscriptionJob: vi.fn().mockResolvedValue(null),
    updateSettings: vi.fn().mockResolvedValue({}),
  },
}));

describe('BUG-006: Sensitive Local File Path Exposure', () => {
  it('does not render personal windows username or absolute path in the dashboard', async () => {
    render(
      <ThemeProvider>
        <BrowserRouter>
          <Dashboard />
        </BrowserRouter>
      </ThemeProvider>
    );

    // Verify friendly status is shown
    expect(await screen.findByText(/System \/ WinGet Build \(Active\)/i)).toBeInTheDocument();

    // Verify personal local user path is NOT exposed in the document
    expect(screen.queryByText(/84484/)).toBeNull();
    expect(screen.queryByText(/Users\\84484/)).toBeNull();
  });
});

describe('BUG-001: Frontend Corrupted Engine Recovery', () => {
  it('does not select placeholder "string" in NewTranscription when corrupted settings are loaded', async () => {
    render(
      <ThemeProvider>
        <BrowserRouter>
          <NewTranscription />
        </BrowserRouter>
      </ThemeProvider>
    );

    // Wait for engines to populate
    const select = await screen.findByRole('combobox', { name: /(upload\.engine|engine|محرك)/i }).catch(() => {
      // Find by select tag or id if accessible label isn't directly bound
      return document.getElementById('engine-select') || document.querySelectorAll('select')[0];
    });

    expect(select).toBeDefined();
    // Verify value is a valid engine, never 'string'
    expect((select as HTMLSelectElement).value).not.toBe('string');
    expect(['mock-asr', 'qwen-cleo']).toContain((select as HTMLSelectElement).value);
  });

  it('does not select placeholder "string" in Settings when corrupted settings are loaded', async () => {
    render(
      <ThemeProvider>
        <BrowserRouter>
          <Settings />
        </BrowserRouter>
      </ThemeProvider>
    );

    // Verify default engine option loaded
    const option = await screen.findByRole('option', { name: /Mock ASR Engine/i });
    expect(option).toBeInTheDocument();

    const selects = document.querySelectorAll('select');
    const engineSelect = selects[0];
    expect((engineSelect as HTMLSelectElement).value).not.toBe('string');
  });
});
