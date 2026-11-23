/**
 * MixNote – API Types and Data Contracts
 * Matched strictly to backend Pydantic models in app/models/schemas.py
 */

export type JobStatus =
  | 'queued'
  | 'validating'
  | 'extracting_audio'
  | 'segmenting'
  | 'loading_model'
  | 'transcribing'
  | 'assembling'
  | 'formatting'
  | 'exporting'
  | 'completed'
  | 'paused'
  | 'failed'
  | 'cancelled';

export type ChunkStatus =
  | 'pending'
  | 'processing'
  | 'completed'
  | 'failed'
  | 'skipped';

export type TranscriptionMode = 'verbatim' | 'clean';

export type ExportFormat = 'docx' | 'txt' | 'json' | 'srt' | 'vtt';

export type ProcessingMode = 'transcript_only' | 'audio_only' | 'audio_and_transcript';

export type ResourceProfile = 'low' | 'balanced' | 'performance';

export type AudioDeliverableFormat = 'mp3' | 'wav' | 'm4a';

export interface AudioStreamInfo {
  index: number;
  audio_index?: number;
  codec: string;
  sample_rate: number;
  channels: number;
  channel_layout?: string | null;
  bit_rate?: number | null;
  title?: string | null;
  language?: string | null;
}

export interface MediaProbeResponse {
  duration_seconds: number;
  container_format: string;
  file_size_bytes: number;
  has_video: boolean;
  video_codec?: string | null;
  audio_stream_count: number;
  audio_streams: AudioStreamInfo[];
  default_stream_index: number;
}

export interface ResourceMonitorResponse {
  timestamp: string;
  process_cpu_percent: number;
  process_ram_mb: number;
  system_cpu_percent: number;
  system_ram_total_mb: number;
  system_ram_available_mb: number;
  system_ram_percent: number;
  gpu?: GPUInfo | null;
  active_jobs_count: number;
  loaded_model_id?: string | null;
  loaded_engine_id?: string | null;
  model_lifecycle_state: 'not_loaded' | 'loading' | 'loaded' | 'inference_active' | 'idle' | 'unloading' | 'failed' | string;
  idle_timeout_seconds: number;
}

export interface AudioChunk {
  id: string;
  chunk_index: number;
  start_time: number;
  end_time: number;
  status: ChunkStatus | string;
  raw_text?: string | null;
  error_message?: string | null;
  retry_count: number;
  created_at: string;
  processed_at?: string | null;
}

export interface Transcript {
  id: string;
  job_id: string;
  raw_text?: string | null;
  formatted_text?: string | null;
  edited_text?: string | null;
  version: number;
  created_at: string;
  updated_at: string;
}

export interface TranscriptionJobSummary {
  id: string;
  original_filename: string;
  file_size: number;
  duration_seconds?: number | null;
  media_type: string;
  selected_engine: string;
  selected_model: string;
  selected_device: string;
  selected_mode: TranscriptionMode | string;
  processing_mode?: ProcessingMode | string;
  output_audio_format?: string | null;
  output_audio_path?: string | null;
  output_audio_size?: number | null;
  selected_audio_stream_index?: number;
  resource_profile?: ResourceProfile | string;
  status: JobStatus | string;
  progress_percentage: number;
  total_chunks: number;
  completed_chunks: number;
  failed_chunks: number;
  current_stage: string;
  error_message?: string | null;
  created_at: string;
  started_at?: string | null;
  completed_at?: string | null;
  updated_at: string;
}

export interface TranscriptionJobDetail extends TranscriptionJobSummary {
  chunks: AudioChunk[];
  transcript?: Transcript | null;
}

export interface TranscriptionJobList {
  items: TranscriptionJobSummary[];
  total: number;
  page: number;
  page_size: number;
}

export interface EngineCapability {
  engine_id: string;
  display_name: string;
  model_id: string;
  default_model?: string;
  supported_devices: string[];
  supported_precisions: string[];
  supports_timestamps: boolean;
  timestamp_granularity: 'chunk' | 'word' | 'none';
  supported_languages: string[];
  description?: string;
  is_installed: boolean;
  is_downloaded?: boolean;
  weights_available?: boolean;
  is_loaded?: boolean;
  is_active?: boolean;
  readiness_status?: 'ready' | 'weights_missing' | 'dependencies_missing' | 'loaded' | string;
  status_message?: string;
}

export interface ModelOption {
  engine: string;
  model_id: string;
  display_name: string;
  recommended: boolean;
  target: string;
  required_vram_mb: number;
  supports_gpu: boolean;
  supports_cpu: boolean;
  size_display?: string;
  architecture?: string;
  is_downloaded?: boolean;
  readiness_status?: string;
  status_message?: string;
  download_progress?: any;
}

export interface GPUInfo {
  available: boolean;
  name?: string | null;
  vram_total_mb?: number | null;
  vram_free_mb?: number | null;
  vram_used_mb?: number | null;
  compute_capability?: string | null;
  supports_fp16?: boolean;
  supports_bf16?: boolean;
}

export interface ModelStatus {
  loaded: boolean;
  engine?: string | null;
  model_id?: string | null;
  device?: string | null;
  precision?: string | null;
  gpu?: GPUInfo | null;
}

export interface SystemSummary {
  service: string;
  platform: {
    system: string;
    release: string;
    machine: string;
    processor: string;
  };
  python: {
    version: string;
    executable: string;
  };
  gpu: GPUInfo;
  ffmpeg: {
    available: boolean;
    version?: string | null;
    path?: string | null;
  };
  ram?: {
    total_mb: number;
    available_mb: number;
    used_mb: number;
    percent: number;
  };
  disk?: {
    total_gb: number;
    free_gb: number;
    used_gb: number;
    percent: number;
  };
  config?: {
    max_upload_size_mb: number;
    max_upload_size_bytes: number;
    upload_chunk_size_mb: number;
    upload_safety_margin_mb: number;
  };
}

export type UploadSessionState =
  | 'active'
  | 'paused'
  | 'interrupted'
  | 'verifying'
  | 'completed'
  | 'cancelled'
  | 'failed';

export interface UploadSessionCreate {
  filename: string;
  file_size_bytes: number;
  chunk_size_bytes?: number;
  media_type: string;
  engine: string;
  model: string;
  device: string;
  mode: TranscriptionMode | string;
  processing_mode?: ProcessingMode | string;
  output_audio_format?: string | null;
  selected_audio_stream_index?: number;
  resource_profile?: ResourceProfile | string;
}

export interface UploadSessionResponse {
  session_id: string;
  original_filename: string;
  file_size_bytes: number;
  chunk_size_bytes: number;
  total_chunks: number;
  uploaded_chunks: number;
  uploaded_bytes: number;
  next_chunk_index: number;
  progress_percentage: number;
  status: UploadSessionState | string;
  processing_mode?: ProcessingMode | string;
  output_audio_format?: string | null;
  selected_audio_stream_index?: number;
  resource_profile?: ResourceProfile | string;
  error_message?: string | null;
  created_job_id?: string | null;
  created_at: string;
  updated_at: string;
  expires_at?: string | null;
}

export interface UploadChunkResponse {
  session_id: string;
  chunk_index: number;
  chunk_bytes: number;
  uploaded_bytes: number;
  total_bytes: number;
  uploaded_chunks: number;
  total_chunks: number;
  next_chunk_index: number;
  progress_percentage: number;
  is_complete: boolean;
  status: string;
}

export interface ApplicationSettings {
  default_engine: string;
  default_model: string;
  preferred_device: string;
  default_transcription_mode: string;
  default_export_format: string;
  ffmpeg_path?: string | null;
  data_directory?: string | null;
}

export interface SettingsUpdatePayload {
  default_engine?: string;
  default_model?: string;
  preferred_device?: string;
  default_transcription_mode?: string;
  default_export_format?: string;
  ffmpeg_path?: string;
}

export interface JobProgressEvent {
  job_id: string;
  status: JobStatus | string;
  current_stage: string;
  progress_percentage: number;
  total_chunks: number;
  completed_chunks: number;
  current_chunk_index?: number | null;
  error_message?: string | null;
  estimated_seconds_remaining?: number | null;
}

// ── AI Transcript Correction Types (Prompt 5.0) ─────────────────────

export interface CorrectionSuggestion {
  id: string;
  run_id: string;
  job_id: string;
  chunk_index?: number | null;
  chunk_id?: string | null;
  original_text: string;
  suggested_text: string;
  category: 'spelling' | 'dialect' | 'code_switching' | 'cybersecurity' | 'formatting' | 'hallucination_suspicious' | string;
  explanation: string;
  confidence: 'High' | 'Medium' | 'Low' | string;
  requires_audio_review: boolean;
  status: 'pending' | 'accepted' | 'rejected' | string;
  start_char: number;
  end_char: number;
  audio_start_time?: number | null;
  audio_end_time?: number | null;
  created_at: string;
  reviewed_at?: string | null;
}

export interface CorrectionRun {
  id: string;
  job_id: string;
  provider: string;
  model_name: string;
  model_version: string;
  status: 'pending' | 'running' | 'completed' | 'failed' | 'cancelled' | string;
  total_suggestions: number;
  accepted_count: number;
  rejected_count: number;
  applied_count: number;
  reverted: boolean;
  error_message?: string | null;
  processing_time_seconds?: number | null;
  peak_ram_mb?: number | null;
  peak_cpu_percent?: number | null;
  created_at: string;
  completed_at?: string | null;
}

export interface CorrectionRunDetail extends CorrectionRun {
  suggestions: CorrectionSuggestion[];
}

export interface CorrectionEngineStatus {
  llm_available: boolean;
  llm_provider?: string | null;
  available_models: string[];
  active_engine: string;
  engine_description: string;
  status_details?: string;
  system_memory_mb: number;
  system_cpu_percent: number;
}

