/**
 * MixNote – API Client
 * Robust client interacting directly with FastAPI /api/v1 backend
 */

import type {
  ApplicationSettings,
  CorrectionEngineStatus,
  CorrectionRun,
  CorrectionRunDetail,
  CorrectionSuggestion,
  EngineCapability,
  ExportFormat,
  MediaProbeResponse,
  ModelOption,
  ModelStatus,
  ResourceMonitorResponse,
  SettingsUpdatePayload,
  SystemSummary,
  Transcript,
  TranscriptionJobDetail,
  TranscriptionJobList,
  TranscriptionJobSummary,
  UploadChunkResponse,
  UploadSessionCreate,
  UploadSessionResponse,
} from './types';

const API_BASE = '/api/v1';

class ApiError extends Error {
  status: number;
  data: any;

  constructor(message: string, status: number, data: any) {
    super(message);
    this.status = status;
    this.data = data;
    this.name = 'ApiError';
  }
}

async function handleResponse<T>(res: Response): Promise<T> {
  if (!res.ok) {
    let errData: any = null;
    try {
      errData = await res.json();
    } catch {
      errData = await res.text();
    }
    const message = (errData && errData.detail) || `API Error: ${res.status} ${res.statusText}`;
    throw new ApiError(message, res.status, errData);
  }
  return res.json() as Promise<T>;
}

export const api = {
  // ── Health & System ─────────────────────────────────────────────
  async getHealth(): Promise<{ status: string; service: string }> {
    const res = await fetch(`${API_BASE}/health`);
    return handleResponse(res);
  },

  async getSystemInfo(): Promise<SystemSummary> {
    const res = await fetch(`${API_BASE}/system-info`);
    return handleResponse(res);
  },

  // ── Engines & Models ────────────────────────────────────────────
  async getEngines(): Promise<EngineCapability[]> {
    const res = await fetch(`${API_BASE}/engines`);
    return handleResponse(res);
  },

  async getModels(): Promise<ModelOption[]> {
    const res = await fetch(`${API_BASE}/models`);
    return handleResponse(res);
  },

  async getModelStatus(): Promise<ModelStatus> {
    const res = await fetch(`${API_BASE}/models/status`);
    return handleResponse(res);
  },

  async getModelInfo(modelId: string): Promise<any> {
    const res = await fetch(`${API_BASE}/models/info/${encodeURIComponent(modelId)}`);
    return handleResponse(res);
  },

  async downloadModel(modelId: string): Promise<any> {
    const res = await fetch(`${API_BASE}/models/download`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ model_id: modelId }),
    });
    return handleResponse(res);
  },

  async getDownloadProgress(modelId: string): Promise<{
    model_id: string;
    status: string;
    downloaded_bytes: number;
    total_bytes: number;
    progress_percentage: number;
    speed_kbps: number;
    elapsed_seconds: number;
    error_message?: string | null;
  }> {
    const res = await fetch(
      `${API_BASE}/models/download/progress?model_id=${encodeURIComponent(modelId)}`
    );
    return handleResponse(res);
  },

  async cancelDownload(modelId: string): Promise<any> {
    const res = await fetch(`${API_BASE}/models/download/cancel`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ model_id: modelId }),
    });
    return handleResponse(res);
  },

  // ── Settings ───────────────────────────────────────────────────
  async getSettings(): Promise<ApplicationSettings> {
    const res = await fetch(`${API_BASE}/settings`);
    return handleResponse(res);
  },

  async updateSettings(updates: SettingsUpdatePayload): Promise<ApplicationSettings> {
    const res = await fetch(`${API_BASE}/settings`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(updates),
    });
    return handleResponse(res);
  },

  // ── Transcriptions ──────────────────────────────────────────────
  async listTranscriptions(
    page: number = 1,
    pageSize: number = 20,
    statusFilter?: string
  ): Promise<TranscriptionJobList> {
    const params = new URLSearchParams({
      page: page.toString(),
      page_size: pageSize.toString(),
    });
    if (statusFilter && statusFilter !== 'all') {
      params.append('status', statusFilter);
    }
    const res = await fetch(`${API_BASE}/transcriptions?${params.toString()}`);
    return handleResponse(res);
  },

  async getTranscriptionJob(jobId: string): Promise<TranscriptionJobDetail> {
    const res = await fetch(`${API_BASE}/transcriptions/${jobId}`);
    return handleResponse(res);
  },

  /**
   * Upload media file with real upload progress tracking via XMLHttpRequest
   */
  uploadTranscriptionJob(
    formData: FormData,
    onProgress?: (percent: number, loaded: number, total: number) => void
  ): Promise<TranscriptionJobSummary> {
    return new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      xhr.open('POST', `${API_BASE}/transcriptions`);

      if (xhr.upload && onProgress) {
        xhr.upload.onprogress = (event) => {
          if (event.lengthComputable) {
            const percent = Math.round((event.loaded / event.total) * 100);
            onProgress(percent, event.loaded, event.total);
          }
        };
      }

      xhr.onload = () => {
        if (xhr.status >= 200 && xhr.status < 300) {
          try {
            const data = JSON.parse(xhr.responseText);
            resolve(data);
          } catch (e) {
            reject(new Error('Invalid JSON response from server'));
          }
        } else {
          let errorMsg = `Upload failed with status ${xhr.status}`;
          try {
            const err = JSON.parse(xhr.responseText);
            if (err.detail) errorMsg = err.detail;
          } catch {
            // Ignore parse error
          }
          reject(new ApiError(errorMsg, xhr.status, xhr.responseText));
        }
      };

      xhr.onerror = () => {
        reject(new Error('Network error during file upload'));
      };

      xhr.onabort = () => {
        reject(new Error('Upload aborted by user'));
      };

      xhr.send(formData);
    });
  },

  // ── Chunked Resumable Uploads (Large Files up to 20 GB) ────────────
  async createUploadSession(payload: UploadSessionCreate): Promise<UploadSessionResponse> {
    const res = await fetch(`${API_BASE}/uploads/sessions`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    return handleResponse(res);
  },

  async getUploadSession(sessionId: string): Promise<UploadSessionResponse> {
    const res = await fetch(`${API_BASE}/uploads/sessions/${sessionId}`);
    return handleResponse(res);
  },

  uploadChunk(
    sessionId: string,
    chunkIndex: number,
    chunkBlob: Blob,
    onProgress?: (loaded: number, total: number) => void,
    signal?: AbortSignal
  ): Promise<UploadChunkResponse> {
    return new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      xhr.open('PUT', `${API_BASE}/uploads/sessions/${sessionId}/chunks/${chunkIndex}`);
      xhr.setRequestHeader('Content-Type', 'application/octet-stream');

      if (signal) {
        if (signal.aborted) {
          reject(new DOMException('Upload aborted', 'AbortError'));
          return;
        }
        signal.addEventListener('abort', () => {
          xhr.abort();
          reject(new DOMException('Upload aborted', 'AbortError'));
        });
      }

      if (xhr.upload && onProgress) {
        xhr.upload.onprogress = (event) => {
          if (event.lengthComputable) {
            onProgress(event.loaded, event.total);
          }
        };
      }

      xhr.onload = () => {
        if (xhr.status >= 200 && xhr.status < 300) {
          try {
            const data = JSON.parse(xhr.responseText);
            resolve(data);
          } catch {
            reject(new Error('Invalid JSON response from server'));
          }
        } else {
          let errorMsg = `Chunk upload failed with status ${xhr.status}`;
          try {
            const err = JSON.parse(xhr.responseText);
            if (err.detail) errorMsg = err.detail;
          } catch {
            // Ignore
          }
          reject(new ApiError(errorMsg, xhr.status, xhr.responseText));
        }
      };

      xhr.onerror = () => {
        reject(new Error('Network error during chunk upload'));
      };

      xhr.onabort = () => {
        reject(new DOMException('Upload aborted', 'AbortError'));
      };

      xhr.send(chunkBlob);
    });
  },

  async finalizeUploadSession(sessionId: string): Promise<TranscriptionJobSummary> {
    const res = await fetch(`${API_BASE}/uploads/sessions/${sessionId}/finalize`, {
      method: 'POST',
    });
    return handleResponse(res);
  },

  async pauseUploadSession(sessionId: string): Promise<UploadSessionResponse> {
    const res = await fetch(`${API_BASE}/uploads/sessions/${sessionId}/pause`, {
      method: 'POST',
    });
    return handleResponse(res);
  },

  async resumeUploadSession(sessionId: string): Promise<UploadSessionResponse> {
    const res = await fetch(`${API_BASE}/uploads/sessions/${sessionId}/resume`, {
      method: 'POST',
    });
    return handleResponse(res);
  },

  async cancelUploadSession(sessionId: string): Promise<{ status: string; message: string }> {
    const res = await fetch(`${API_BASE}/uploads/sessions/${sessionId}`, {
      method: 'DELETE',
    });
    return handleResponse(res);
  },

  async cancelTranscriptionJob(jobId: string): Promise<{ status: string; message: string }> {
    const res = await fetch(`${API_BASE}/transcriptions/${jobId}/cancel`, {
      method: 'POST',
    });
    return handleResponse(res);
  },

  async pauseTranscriptionJob(jobId: string): Promise<{ status: string; message: string }> {
    const res = await fetch(`${API_BASE}/transcriptions/${jobId}/pause`, {
      method: 'POST',
    });
    return handleResponse(res);
  },

  async resumeTranscriptionJob(jobId: string): Promise<{ status: string; message: string }> {
    const res = await fetch(`${API_BASE}/transcriptions/${jobId}/resume`, {
      method: 'POST',
    });
    return handleResponse(res);
  },

  async deleteTranscriptionJob(jobId: string): Promise<void> {
    const res = await fetch(`${API_BASE}/transcriptions/${jobId}`, {
      method: 'DELETE',
    });
    if (!res.ok) {
      const err = await res.text();
      throw new ApiError(`Failed to delete job: ${err}`, res.status, err);
    }
  },

  // ── Media Probing & Inspection ─────────────────────────────────
  async probeMediaSession(sessionId: string): Promise<MediaProbeResponse> {
    const res = await fetch(`${API_BASE}/uploads/sessions/${sessionId}/probe`);
    return handleResponse(res);
  },

  async probeMediaFile(file: File): Promise<MediaProbeResponse> {
    const formData = new FormData();
    formData.append('file', file);
    const res = await fetch(`${API_BASE}/media/probe`, {
      method: 'POST',
      body: formData,
    });
    return handleResponse(res);
  },

  async probeJobMedia(jobId: string): Promise<MediaProbeResponse> {
    const res = await fetch(`${API_BASE}/transcriptions/${jobId}/probe`);
    return handleResponse(res);
  },

  // ── Resource Monitoring & Lifecycle ─────────────────────────────
  async getResourceMonitor(): Promise<ResourceMonitorResponse> {
    const res = await fetch(`${API_BASE}/system/monitor`);
    return handleResponse(res);
  },

  async unloadModel(): Promise<{ message: string }> {
    const res = await fetch(`${API_BASE}/models/unload`, {
      method: 'POST',
    });
    return handleResponse(res);
  },

  // ── Transcript Retrieval & Edit ────────────────────────────────
  async getTranscript(jobId: string): Promise<Transcript> {
    const res = await fetch(`${API_BASE}/transcriptions/${jobId}/transcript`);
    return handleResponse(res);
  },

  async updateTranscript(jobId: string, editedText: string): Promise<Transcript> {
    const res = await fetch(`${API_BASE}/transcriptions/${jobId}/transcript`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ edited_text: editedText }),
    });
    return handleResponse(res);
  },

  async getGlossarySuggestions(jobId: string): Promise<{
    job_id: string;
    text_length: number;
    suggestions_count: number;
    suggestions: Array<{
      canonical: string;
      original: string;
      start: number;
      end: number;
      confidence: number;
      category: string;
    }>;
  }> {
    const res = await fetch(`${API_BASE}/transcriptions/${jobId}/glossary/suggestions`);
    return handleResponse(res);
  },

  async applyGlossarySuggestions(
    jobId: string,
    confirmedSuggestions: Array<any>
  ): Promise<{ job_id: string; version: number; corrected_text: string }> {
    const res = await fetch(`${API_BASE}/transcriptions/${jobId}/glossary/apply`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ confirmed_suggestions: confirmedSuggestions }),
    });
    return handleResponse(res);
  },

  // ── Media Playback & Audio Deliverables ──────────────────────────
  getMediaUrl(jobId: string): string {
    return `${API_BASE}/transcriptions/${jobId}/media`;
  },

  getJobAudioUrl(jobId: string): string {
    return `${API_BASE}/transcriptions/${jobId}/audio`;
  },

  async downloadJobAudio(jobId: string, customFilename?: string): Promise<void> {
    const url = this.getJobAudioUrl(jobId);
    const res = await fetch(url);
    if (!res.ok) {
      let detail = 'Audio download failed';
      try {
        const err = await res.json();
        detail = err.detail || detail;
      } catch {
        // fallback
      }
      throw new Error(detail);
    }
    const blob = await res.blob();
    const downloadUrl = window.URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = downloadUrl;
    link.download = customFilename || `audio_${jobId.slice(0, 8)}.mp3`;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    window.URL.revokeObjectURL(downloadUrl);
  },

  // ── AI Transcript Correction (Prompt 5.0) ────────────────────────
  async getCorrectionEngineStatus(): Promise<CorrectionEngineStatus> {
    const res = await fetch(`${API_BASE}/transcriptions/correction-engine/status`);
    return handleResponse(res);
  },

  async startCorrection(
    jobId: string,
    provider: 'auto' | 'rule-based' | 'ollama' = 'auto',
    modelName?: string
  ): Promise<CorrectionRun> {
    const res = await fetch(`${API_BASE}/transcriptions/${jobId}/correct`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ provider, model_name: modelName }),
    });
    return handleResponse(res);
  },

  async getCorrectionRuns(jobId: string): Promise<CorrectionRun[]> {
    const res = await fetch(`${API_BASE}/transcriptions/${jobId}/corrections`);
    return handleResponse(res);
  },

  async getCorrectionRunDetail(jobId: string, runId: string): Promise<CorrectionRunDetail> {
    const res = await fetch(`${API_BASE}/transcriptions/${jobId}/corrections/${runId}`);
    return handleResponse(res);
  },

  async acceptCorrectionSuggestion(
    jobId: string,
    runId: string,
    suggestionId: string
  ): Promise<CorrectionSuggestion> {
    const res = await fetch(
      `${API_BASE}/transcriptions/${jobId}/corrections/${runId}/suggestions/${suggestionId}/accept`,
      { method: 'POST' }
    );
    return handleResponse(res);
  },

  async rejectCorrectionSuggestion(
    jobId: string,
    runId: string,
    suggestionId: string
  ): Promise<CorrectionSuggestion> {
    const res = await fetch(
      `${API_BASE}/transcriptions/${jobId}/corrections/${runId}/suggestions/${suggestionId}/reject`,
      { method: 'POST' }
    );
    return handleResponse(res);
  },

  async acceptAllCorrections(
    jobId: string,
    runId: string,
    excludeSuspicious: boolean = false
  ): Promise<{ job_id: string; run_id: string; accepted_count: number }> {
    const res = await fetch(
      `${API_BASE}/transcriptions/${jobId}/corrections/${runId}/accept-all?exclude_suspicious=${excludeSuspicious}`,
      { method: 'POST' }
    );
    return handleResponse(res);
  },

  async revertCorrectionRun(
    jobId: string,
    runId: string
  ): Promise<{ job_id: string; run_id: string; reverted: boolean }> {
    const res = await fetch(
      `${API_BASE}/transcriptions/${jobId}/corrections/${runId}/revert`,
      { method: 'POST' }
    );
    return handleResponse(res);
  },

  // ── Export Downloads ────────────────────────────────────────────
  getExportUrl(
    jobId: string,
    format: ExportFormat,
    textSource: 'edited' | 'reviewed' | 'formatted' | 'raw' | 'suggested' = 'edited'
  ): string {
    return `${API_BASE}/transcriptions/${jobId}/export?format=${format}&text_source=${textSource}`;
  },

  async downloadExport(
    jobId: string,
    format: ExportFormat,
    textSource: 'edited' | 'reviewed' | 'formatted' | 'raw' | 'suggested' = 'edited',
    customFilename?: string
  ): Promise<void> {
    const url = this.getExportUrl(jobId, format, textSource);
    const res = await fetch(url);
    if (!res.ok) {
      let detail = 'Export failed';
      try {
        const err = await res.json();
        detail = err.detail || detail;
      } catch {
        // fallback
      }
      throw new Error(detail);
    }

    const blob = await res.blob();
    const downloadUrl = window.URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = downloadUrl;
    link.download = customFilename || `transcript_${jobId.slice(0, 8)}.${format}`;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    window.URL.revokeObjectURL(downloadUrl);
  },
};
