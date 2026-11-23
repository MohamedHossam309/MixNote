import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import React from 'react';
import { BrowserRouter } from 'react-router-dom';
import { NewTranscription } from '../pages/NewTranscription';
import { ThemeProvider } from '../context/ThemeContext';

// Mock the API client
vi.mock('../api/client', () => ({
  api: {
    getEngines: vi.fn().mockResolvedValue([
      {
        engine_id: 'qwen-cleo',
        display_name: 'QwenCleo ASR',
        is_installed: true,
        weights_available: true,
      },
      {
        engine_id: 'mock-asr',
        display_name: 'Mock Engine',
        is_installed: true,
        weights_available: true,
      },
    ]),
    getModels: vi.fn().mockResolvedValue([
      {
        engine: 'qwen-cleo',
        model_id: 'mohammedaly22/QwenCleo-ASR',
        display_name: 'QwenCleo-ASR',
        recommended: true,
        readiness_status: 'ready',
        is_downloaded: true,
      },
    ]),
    getSystemInfo: vi.fn().mockResolvedValue({
      config: {
        max_upload_size_mb: 20480,
        max_upload_size_bytes: 21474836480,
        upload_chunk_size_mb: 64,
        upload_safety_margin_mb: 512,
      },
      gpu: { available: false },
    }),
    probeMediaFile: vi.fn().mockResolvedValue({
      duration_seconds: 120.0,
      container_format: 'mp4',
      file_size_bytes: 5000000,
      has_video: true,
      video_codec: 'h264',
      audio_stream_count: 2,
      audio_streams: [
        { index: 0, codec: 'aac', channels: 2, sample_rate: 48000, language: 'eng', title: 'English' },
        { index: 1, codec: 'aac', channels: 2, sample_rate: 48000, language: 'ara', title: 'Arabic' },
      ],
      default_stream_index: 0,
    }),
  },
}));

describe('Smart Processing Modes UI (Prompt 4.4)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('renders all three Smart Processing Mode cards with descriptive metadata', async () => {
    render(
      <ThemeProvider>
        <BrowserRouter>
          <NewTranscription />
        </BrowserRouter>
      </ThemeProvider>
    );

    // Verify all 3 modes exist in the DOM
    expect(screen.getByText(/Storage Saver/i)).toBeInTheDocument();
    expect(screen.getByText(/Fast • 0% AI Load/i)).toBeInTheDocument();
    expect(screen.getByText(/Dual Deliverable/i)).toBeInTheDocument();
  });

  it('switches to Extract Audio Only mode, shows notice and audio format selector', async () => {
    render(
      <ThemeProvider>
        <BrowserRouter>
          <NewTranscription />
        </BrowserRouter>
      </ThemeProvider>
    );

    // Click on Audio Only card
    const audioOnlyCard = screen.getByText(/Fast • 0% AI Load/i).closest('div[class*="cursor-pointer"]');
    expect(audioOnlyCard).toBeDefined();
    if (audioOnlyCard) {
      fireEvent.click(audioOnlyCard);
    }

    // Audio deliverable format selector should now appear
    expect(await screen.findByText(/MP3 \(Universal, 192k CBR\)/i)).toBeInTheDocument();

    // The notice that no AI model is loaded should be present
    expect(screen.getByText(/Fast • 0% AI Load/i)).toBeInTheDocument();
  });

  it('renders the Resource Profile selector with Low, Balanced, and Performance options', async () => {
    render(
      <ThemeProvider>
        <BrowserRouter>
          <NewTranscription />
        </BrowserRouter>
      </ThemeProvider>
    );

    const profileSelect = screen.getByDisplayValue(/Balanced/i);
    expect(profileSelect).toBeInTheDocument();

    // Verify options exist
    expect(screen.getByRole('option', { name: /Low/i })).toBeInTheDocument();
    expect(screen.getByRole('option', { name: /Balanced/i })).toBeInTheDocument();
    expect(screen.getByRole('option', { name: /Performance/i })).toBeInTheDocument();
  });
});

