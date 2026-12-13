import React, { useEffect, useState, useRef } from 'react';
import { useNavigate } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import {
  UploadCloud,
  FileAudio,
  FileVideo,
  X,
  AlertTriangle,
  AlertCircle,
  Sparkles,
  ArrowRight,
  ArrowLeft,
  Pause,
  Play,
  RotateCcw,
  CheckCircle2,
  Clock,
  HardDrive,
  Zap,
  Volume2,
  FileText,
  Cpu,
  Layers,
  Music,
  Sliders,
} from 'lucide-react';
import { useTheme } from '../context/ThemeContext';
import { api } from '../api/client';
import type {
  EngineCapability,
  MediaProbeResponse,
  ModelOption,
  ProcessingMode,
  ResourceProfile,
  SystemSummary,
} from '../api/types';

const ALLOWED_EXTENSIONS = [
  'mp3', 'wav', 'm4a', 'aac', 'flac', 'ogg', 'opus',
  'mp4', 'mkv', 'mov', 'webm', 'avi'
];

type UploadPhase =
  | 'idle'
  | 'preparing'
  | 'uploading'
  | 'paused'
  | 'interrupted'
  | 'resuming'
  | 'verifying'
  | 'completed'
  | 'failed';

interface SavedUploadSession {
  sessionId: string;
  filename: string;
  fileSize: number;
  totalChunks: number;
  uploadedChunks: number;
  chunkSize: number;
  engine: string;
  model: string;
  device: string;
  mode: string;
  processingMode?: ProcessingMode;
  outputAudioFormat?: 'mp3' | 'wav' | 'm4a';
  selectedAudioStreamIndex?: number;
  resourceProfile?: ResourceProfile;
}

export const NewTranscription: React.FC = () => {
  const { t, i18n } = useTranslation();
  const { theme } = useTheme();
  const navigate = useNavigate();
  const isRtl = i18n.language === 'ar';

  const [file, setFile] = useState<File | null>(null);
  const [dragOver, setDragOver] = useState(false);
  const [validationError, setValidationError] = useState<string | null>(null);

  // Engines & Models & System Info
  const [engines, setEngines] = useState<EngineCapability[]>([]);
  const [models, setModels] = useState<ModelOption[]>([]);
  const [systemInfo, setSystemInfo] = useState<SystemSummary | null>(null);

  // Smart Processing Modes (Prompt 4.4)
  const [processingMode, setProcessingMode] = useState<ProcessingMode>('transcript_only');
  const [outputAudioFormat, setOutputAudioFormat] = useState<'mp3' | 'wav' | 'm4a'>('mp3');
  const [selectedAudioStreamIndex, setSelectedAudioStreamIndex] = useState<number>(0);
  const [resourceProfile, setResourceProfile] = useState<ResourceProfile>('balanced');
  const [mediaProbe, setMediaProbe] = useState<MediaProbeResponse | null>(null);
  const [probingMedia, setProbingMedia] = useState<boolean>(false);

  // Form State
  const [selectedEngine, setSelectedEngine] = useState<string>('qwen-cleo');
  const [selectedModel, setSelectedModel] = useState<string>('mohammedaly22/QwenCleo-ASR');
  const [selectedDevice, setSelectedDevice] = useState<string>('auto');
  const [selectedMode, setSelectedMode] = useState<'clean' | 'verbatim'>('clean');

  // Chunked Upload Progress & State
  const [uploadPhase, setUploadPhase] = useState<UploadPhase>('idle');
  const [currentSessionId, setCurrentSessionId] = useState<string | null>(null);
  const [currentChunkIndex, setCurrentChunkIndex] = useState(0);
  const [totalChunks, setTotalChunks] = useState(0);
  const [uploadedBytes, setUploadedBytes] = useState(0);
  const [uploadPercent, setUploadPercent] = useState(0);
  const [uploadSpeedBps, setUploadSpeedBps] = useState(0);
  const [etaSeconds, setEtaSeconds] = useState<number | null>(null);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [savedSessionPrompt, setSavedSessionPrompt] = useState<SavedUploadSession | null>(null);

  // Refs for upload lifecycle control
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const abortControllerRef = useRef<AbortController | null>(null);
  const isPausedRef = useRef<boolean>(false);
  const isCancelledRef = useRef<boolean>(false);
  const isMountedRef = useRef<boolean>(true);
  const isUploadingRef = useRef<boolean>(false);

  // Model Download State
  const [modelDownloading, setModelDownloading] = useState(false);
  const [modelDownloadProgress, setModelDownloadProgress] = useState<{
    status: string;
    progress_percentage: number;
    downloaded_bytes: number;
    total_bytes: number;
    speed_kbps: number;
    error_message?: string | null;
  } | null>(null);

  // Effective limits from system configuration (default: 20 GB upload limit, 64 MB chunk size)
  const maxUploadSizeMb = systemInfo?.config?.max_upload_size_mb ?? 20480;
  const maxUploadSizeBytes = systemInfo?.config?.max_upload_size_bytes ?? maxUploadSizeMb * 1024 * 1024;
  const uploadChunkSizeMb = systemInfo?.config?.upload_chunk_size_mb ?? 64;
  const uploadChunkSizeBytes = (systemInfo?.config?.upload_chunk_size_mb ?? 64) * 1024 * 1024;

  const handleDownloadModel = async (modelId: string) => {
    try {
      setModelDownloading(true);
      setUploadError(null);
      await api.downloadModel(modelId);
      const pollTimer = setInterval(async () => {
        try {
          const prog = await api.getDownloadProgress(modelId);
          setModelDownloadProgress(prog);
          if (prog.status === 'ready') {
            clearInterval(pollTimer);
            setModelDownloading(false);
            const [engs, mods] = await Promise.all([
              api.getEngines().catch(() => []),
              api.getModels().catch(() => []),
            ]);
            setEngines(engs);
            setModels(mods);
          } else if (prog.status === 'failed' || prog.status === 'cancelled') {
            clearInterval(pollTimer);
            setModelDownloading(false);
            if (prog.error_message) {
              setUploadError(`Download error: ${prog.error_message}`);
            }
          }
        } catch {
          clearInterval(pollTimer);
          setModelDownloading(false);
        }
      }, 1000);
    } catch (e: any) {
      setModelDownloading(false);
      setUploadError(e.message || 'Failed to start download');
    }
  };

  // Component unmount lifecycle: cancel in-flight uploads and prevent zombie loops (Prompt 5.2D / P1-22)
  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
      if (abortControllerRef.current) {
        abortControllerRef.current.abort();
      }
    };
  }, []);

  useEffect(() => {
    async function loadConfigData() {
      try {
        const [engs, mods, sys, settings] = await Promise.all([
          api.getEngines().catch(() => []),
          api.getModels().catch(() => []),
          api.getSystemInfo().catch(() => null),
          api.getSettings().catch(() => null),
        ]);
        setEngines(engs);
        setModels(mods);
        setSystemInfo(sys);

        // 1. Resolve safe engine: prefer ready engine with weights downloaded
        let initialEngine = 'transformers-whisper';
        if (
          settings?.default_engine &&
          settings.default_engine !== 'string' &&
          engs.some((e) => e.engine_id === settings.default_engine)
        ) {
          initialEngine = settings.default_engine;
        } else if (engs.length > 0) {
          // Prefer ready production engines with weights available first
          const readyEngine = engs.find((e) => e.weights_available && e.engine_id !== 'mock-asr');
          if (readyEngine) {
            initialEngine = readyEngine.engine_id;
          } else {
            const hasTransformers = engs.some((e) => e.engine_id === 'transformers-whisper');
            const hasFaster = engs.some((e) => e.engine_id === 'faster-whisper');
            if (hasTransformers) initialEngine = 'transformers-whisper';
            else if (hasFaster) initialEngine = 'faster-whisper';
            else initialEngine = engs[0].engine_id;
          }
        }
        setSelectedEngine(initialEngine);

        // 2. Resolve safe model for initial engine
        const matchingModels = mods.filter((m) => m.engine === initialEngine);
        let initialModel = '';
        if (
          settings?.default_model &&
          settings.default_model !== 'string' &&
          matchingModels.some((m) => m.model_id === settings.default_model)
        ) {
          initialModel = settings.default_model;
        } else if (matchingModels.length > 0) {
          const rec = matchingModels.find((m) => m.recommended) || matchingModels[0];
          initialModel = rec.model_id;
        } else {
          const engCap = engs.find((e) => e.engine_id === initialEngine);
          initialModel = engCap?.default_model || engCap?.model_id || 'mohammedaly22/QwenCleo-ASR';
        }
        setSelectedModel(initialModel);

        // 3. Resolve device
        const validDevices = ['auto', 'cuda', 'cpu'];
        if (settings?.preferred_device && validDevices.includes(settings.preferred_device)) {
          setSelectedDevice(settings.preferred_device);
        } else {
          setSelectedDevice('auto');
        }

        // 4. Resolve mode
        if (
          settings?.default_transcription_mode === 'verbatim' ||
          settings?.default_transcription_mode === 'clean'
        ) {
          setSelectedMode(settings.default_transcription_mode);
        }
      } catch (e) {
        console.error('Error loading config data:', e);
      }
    }
    loadConfigData();
  }, []);

  // When engine changes, update default model reliably
  const handleEngineChange = (engineId: string) => {
    setSelectedEngine(engineId);
    const matchingModels = models.filter((m) => m.engine === engineId);
    if (matchingModels.length > 0) {
      const rec = matchingModels.find((m) => m.recommended) || matchingModels[0];
      setSelectedModel(rec.model_id);
    } else {
      const engCap = engines.find((e) => e.engine_id === engineId);
      setSelectedModel(engCap?.default_model || engCap?.model_id || '');
    }
  };

  const validateAndSetFile = async (candidate: File) => {
    setValidationError(null);
    setUploadError(null);
    setSavedSessionPrompt(null);

    const ext = candidate.name.split('.').pop()?.toLowerCase();
    if (!ext || !ALLOWED_EXTENSIONS.includes(ext)) {
      setValidationError(
        `File format '.${ext}' is not supported. Supported: ${ALLOWED_EXTENSIONS.join(', ')}`
      );
      return;
    }

    // Configurable Upload Limit Check (default 20 GB)
    if (candidate.size > maxUploadSizeBytes) {
      const sizeGb = (candidate.size / (1024 ** 3)).toFixed(2);
      const limitGb = (maxUploadSizeMb / 1024).toFixed(1);
      setValidationError(
        `File size (${sizeGb} GiB) exceeds maximum allowed upload size of ${limitGb} GB (${limitGb} GiB / ${maxUploadSizeMb} MiB).`
      );
      return;
    }

    setFile(candidate);

    // Asynchronously probe media container and streams via FFprobe
    if (typeof api.probeMediaFile === 'function') {
      setProbingMedia(true);
      api.probeMediaFile(candidate)
        .then((probe) => {
          setMediaProbe(probe);
          if (probe && probe.default_stream_index !== undefined) {
            setSelectedAudioStreamIndex(probe.default_stream_index);
          }
        })
        .catch((err) => {
          console.warn('Media probe fallback:', err);
          setMediaProbe(null);
        })
        .finally(() => {
          setProbingMedia(false);
        });
    }

    // Check for an active or resumable session stored in localStorage
    try {
      const rawSaved = localStorage.getItem('mixnote_resumable_upload_session');
      if (rawSaved) {
        const saved: SavedUploadSession = JSON.parse(rawSaved);
        if (saved.filename === candidate.name && saved.fileSize === candidate.size) {
          const backendSession = await api.getUploadSession(saved.sessionId).catch(() => null);
          if (
            backendSession &&
            backendSession.status !== 'cancelled' &&
            backendSession.status !== 'completed' &&
            backendSession.uploaded_chunks < backendSession.total_chunks
          ) {
            setSavedSessionPrompt({
              ...saved,
              uploadedChunks: backendSession.uploaded_chunks,
              totalChunks: backendSession.total_chunks,
            });
          } else {
            localStorage.removeItem('mixnote_resumable_upload_session');
          }
        }
      }
    } catch {
      // Ignore parse error
    }
  };

  const handleDrop = (e: React.DragEvent) => {
    e.preventDefault();
    setDragOver(false);
    if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {
      validateAndSetFile(e.dataTransfer.files[0]);
    }
  };

  const handleFileInputChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    if (e.target.files && e.target.files.length > 0) {
      validateAndSetFile(e.target.files[0]);
    }
  };

  // ── Chunked Resumable Upload Execution Loop ───────────────────────────────
  const executeChunkedUpload = async (
    targetFile: File,
    existingSessionId?: string,
    startChunk: number = 0,
    totalChunksCount?: number
  ) => {
    // Prevent duplicate upload loops (Prompt 5.2D / P1-22)
    if (isUploadingRef.current) {
      return;
    }
    isUploadingRef.current = true;

    try {
      isPausedRef.current = false;
      isCancelledRef.current = false;
      if (isMountedRef.current) setUploadError(null);

      let sessionId = existingSessionId;
      let nextChunk = startChunk;
      const chunkSize = uploadChunkSizeBytes;
      const computedTotalChunks = totalChunksCount || Math.max(1, Math.ceil(targetFile.size / chunkSize));
      if (isMountedRef.current) setTotalChunks(computedTotalChunks);

      // 1. Session Initialization (if not resuming)
      if (!sessionId) {
        if (isMountedRef.current) setUploadPhase('preparing');
        try {
          const sessionRes = await api.createUploadSession({
            filename: targetFile.name,
            file_size_bytes: targetFile.size,
            chunk_size_bytes: chunkSize,
            media_type: '.' + (targetFile.name.split('.').pop() || 'mp4').toLowerCase(),
            engine: selectedEngine,
            model: selectedModel,
            device: selectedDevice,
            mode: selectedMode,
            processing_mode: processingMode,
            output_audio_format: (processingMode === 'audio_only' || processingMode === 'audio_and_transcript') ? outputAudioFormat : undefined,
            selected_audio_stream_index: selectedAudioStreamIndex,
            resource_profile: resourceProfile,
          });

          if (!isMountedRef.current || isCancelledRef.current) {
            return;
          }

          sessionId = sessionRes.session_id;
          nextChunk = sessionRes.uploaded_chunks;
          setCurrentSessionId(sessionId);

          const savedData: SavedUploadSession = {
            sessionId,
            filename: targetFile.name,
            fileSize: targetFile.size,
            totalChunks: sessionRes.total_chunks,
            uploadedChunks: sessionRes.uploaded_chunks,
            chunkSize,
            engine: selectedEngine,
            model: selectedModel,
            device: selectedDevice,
            mode: selectedMode,
            processingMode,
            outputAudioFormat,
            selectedAudioStreamIndex,
            resourceProfile,
          };
          localStorage.setItem('mixnote_resumable_upload_session', JSON.stringify(savedData));
        } catch (err: any) {
          if (isMountedRef.current) {
            setUploadPhase('failed');
            setUploadError(err.message || 'Failed to initialize upload session on server.');
          }
          return;
        }
      } else {
        if (isMountedRef.current) setCurrentSessionId(sessionId);
      }

      if (!isMountedRef.current || isCancelledRef.current) {
        return;
      }

      setUploadPhase('uploading');

      let currentUploadedBytes = nextChunk * chunkSize;
      if (nextChunk === computedTotalChunks) {
        currentUploadedBytes = targetFile.size;
      }
      setUploadedBytes(currentUploadedBytes);
      setUploadPercent(Math.min(100, Math.round((currentUploadedBytes / targetFile.size) * 100)));

      let lastTime = Date.now();
      let lastBytesSample = currentUploadedBytes;
      let smoothedSpeed = 0;

      // 2. Sequential Chunk Upload Loop
      for (let chunkIdx = nextChunk; chunkIdx < computedTotalChunks; chunkIdx++) {
        if (!isMountedRef.current) {
          return;
        }

        if (isPausedRef.current) {
          setUploadPhase('paused');
          try {
            await api.pauseUploadSession(sessionId);
          } catch {}
          return;
        }

        if (isCancelledRef.current) {
          setUploadPhase('idle');
          return;
        }

        const start = chunkIdx * chunkSize;
        const end = Math.min(targetFile.size, start + chunkSize);
        const chunkBlob = targetFile.slice(start, end);

        setCurrentChunkIndex(chunkIdx);
        abortControllerRef.current = new AbortController();

        try {
          const chunkRes = await api.uploadChunk(
            sessionId,
            chunkIdx,
            chunkBlob,
            (loadedBytes) => {
              if (isMountedRef.current && !isPausedRef.current && !isCancelledRef.current) {
                const intraUploaded = start + loadedBytes;
                const intraPct = Math.min(99.9, Math.round((intraUploaded / targetFile.size) * 100));
                setUploadPercent(intraPct);
                setUploadedBytes(intraUploaded);

                const now = Date.now();
                const elapsed = (now - lastTime) / 1000;
                if (elapsed > 0.4) {
                  const speed = (intraUploaded - lastBytesSample) / elapsed;
                  smoothedSpeed = smoothedSpeed === 0 ? speed : 0.75 * smoothedSpeed + 0.25 * speed;
                  setUploadSpeedBps(smoothedSpeed);
                  const remaining = targetFile.size - intraUploaded;
                  setEtaSeconds(smoothedSpeed > 1024 ? remaining / smoothedSpeed : null);
                  lastTime = now;
                  lastBytesSample = intraUploaded;
                }
              }
            },
            abortControllerRef.current.signal
          );

          if (!isMountedRef.current || isCancelledRef.current) {
            return;
          }

          currentUploadedBytes = chunkRes.uploaded_bytes;
          setUploadedBytes(currentUploadedBytes);
          setCurrentChunkIndex(chunkRes.uploaded_chunks);
          setUploadPercent(Math.min(100, Math.round((currentUploadedBytes / targetFile.size) * 100)));

          // Update local storage progress
          try {
            const rawSaved = localStorage.getItem('mixnote_resumable_upload_session');
            if (rawSaved) {
              const saved = JSON.parse(rawSaved);
              saved.uploadedChunks = chunkRes.uploaded_chunks;
              localStorage.setItem('mixnote_resumable_upload_session', JSON.stringify(saved));
            }
          } catch {}
        } catch (err: any) {
          if (!isMountedRef.current) {
            return;
          }
          if (isPausedRef.current) {
            setUploadPhase('paused');
            try {
              await api.pauseUploadSession(sessionId);
            } catch {}
            return;
          }
          if (isCancelledRef.current) {
            setUploadPhase('idle');
            return;
          }
          if (abortControllerRef.current?.signal.aborted) {
            return;
          }

          // Interrupted by network error or server drop
          setUploadPhase('interrupted');
          setUploadError(
            err.message || 'Upload interrupted due to network issue. Click Resume to continue where you left off.'
          );
          return;
        }
      }

      if (!isMountedRef.current || isCancelledRef.current) {
        return;
      }

      // 3. Verifying media container & promoting file atomically
      setUploadPhase('verifying');
      try {
        const job = await api.finalizeUploadSession(sessionId);
        if (isMountedRef.current) {
          setUploadPhase('completed');
          localStorage.removeItem('mixnote_resumable_upload_session');
          navigate(`/queue?highlight=${job.id}`);
        }
      } catch (err: any) {
        if (isMountedRef.current) {
          setUploadPhase('failed');
          setUploadError(err.message || 'Failed to verify or finalize media file on server.');
        }
      }
    } finally {
      isUploadingRef.current = false;
    }
  };

  const handlePause = async () => {
    isPausedRef.current = true;
    abortControllerRef.current?.abort();
    setUploadPhase('paused');
    if (currentSessionId) {
      await api.pauseUploadSession(currentSessionId).catch(() => {});
    }
  };

  const handleResume = async () => {
    if (!file || !currentSessionId) return;
    setUploadPhase('resuming');
    setUploadError(null);
    try {
      const res = await api.resumeUploadSession(currentSessionId);
      executeChunkedUpload(file, currentSessionId, res.uploaded_chunks, res.total_chunks);
    } catch (err: any) {
      setUploadPhase('failed');
      setUploadError(err.message || 'Failed to resume upload session.');
    }
  };

  const handleCancel = async () => {
    isCancelledRef.current = true;
    abortControllerRef.current?.abort();
    if (currentSessionId) {
      await api.cancelUploadSession(currentSessionId).catch(() => {});
    }
    localStorage.removeItem('mixnote_resumable_upload_session');
    setUploadPhase('idle');
    setCurrentSessionId(null);
    setUploadPercent(0);
    setUploadedBytes(0);
    setUploadSpeedBps(0);
    setEtaSeconds(null);
    setUploadError(null);
    setFile(null);
    setMediaProbe(null);
    setProbingMedia(false);
    if (fileInputRef.current) fileInputRef.current.value = '';
  };

  const handleAcceptResume = () => {
    if (!file || !savedSessionPrompt) return;
    const {
      sessionId,
      uploadedChunks,
      totalChunks,
      engine,
      model,
      device,
      mode,
      processingMode: savedProcMode,
      outputAudioFormat: savedOutFormat,
      selectedAudioStreamIndex: savedStreamIdx,
      resourceProfile: savedResProfile,
    } = savedSessionPrompt;

    if (engine) setSelectedEngine(engine);
    if (model) setSelectedModel(model);
    if (device) setSelectedDevice(device);
    if (mode === 'clean' || mode === 'verbatim') setSelectedMode(mode);
    if (savedProcMode) setProcessingMode(savedProcMode);
    if (savedOutFormat) setOutputAudioFormat(savedOutFormat);
    if (savedStreamIdx !== undefined) setSelectedAudioStreamIndex(savedStreamIdx);
    if (savedResProfile) setResourceProfile(savedResProfile);

    setSavedSessionPrompt(null);
    executeChunkedUpload(file, sessionId, uploadedChunks, totalChunks);
  };

  const handleDiscardResume = async () => {
    if (savedSessionPrompt) {
      await api.cancelUploadSession(savedSessionPrompt.sessionId).catch(() => {});
      localStorage.removeItem('mixnote_resumable_upload_session');
    }
    setSavedSessionPrompt(null);
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!file) {
      setValidationError(t('upload.errorNoFile'));
      return;
    }

    if (processingMode !== 'audio_only') {
      if (!selectedEngine || selectedEngine === 'string') {
        setUploadError('Please select a valid ASR engine.');
        return;
      }

      const engObj = engines.find((e) => e.engine_id === selectedEngine);
      if (engObj && !engObj.is_installed) {
        setUploadError(`Selected engine '${engObj.display_name}' has missing dependencies and cannot run.`);
        return;
      }

      if (!selectedModel || selectedModel === 'string') {
        setUploadError('Please select a valid model.');
        return;
      }

      const curModelObj = models.find((m) => m.model_id === selectedModel);
      if (curModelObj && curModelObj.readiness_status === 'weights_missing') {
        setUploadError(
          `Model weights for '${curModelObj.display_name}' are not downloaded. Please click 'Download Model' below first.`
        );
        return;
      }

      if (!['auto', 'cuda', 'cpu'].includes(selectedDevice)) {
        setUploadError('Please select a valid compute device.');
        return;
      }
    }

    // Start resumable chunked upload
    await executeChunkedUpload(file);
  };

  const formatFileSize = (bytes: number): string => {
    if (bytes === 0) return '0 B';
    const k = 1024;
    const sizes = ['B', 'KiB', 'MiB', 'GiB', 'TiB'];
    const i = Math.floor(Math.log(bytes) / Math.log(k));
    return parseFloat((bytes / Math.pow(k, i)).toFixed(2)) + ' ' + sizes[i];
  };

  const formatEta = (seconds: number | null): string => {
    if (seconds === null || !isFinite(seconds) || seconds <= 0) return 'Calculating...';
    if (seconds < 60) return `${Math.round(seconds)}s`;
    if (seconds < 3600) {
      const m = Math.floor(seconds / 60);
      const s = Math.round(seconds % 60);
      return `${m}m ${s}s`;
    }
    const h = Math.floor(seconds / 3600);
    const m = Math.floor((seconds % 3600) / 60);
    return `${h}h ${m}m`;
  };

  const cardBg =
    theme === 'dark'
      ? 'bg-slate-900 border-slate-800'
      : 'bg-white border-slate-200 shadow-sm';

  const isVideo = file && file.name.match(/\.(mp4|mkv|mov|webm|avi)$/i);
  const isUploadingActive = uploadPhase !== 'idle';

  return (
    <div className="max-w-4xl mx-auto space-y-6">
      {/* Title */}
      <div>
        <h1 className="text-2xl font-bold text-slate-900 dark:text-white">
          {t('upload.title')}
        </h1>
        <p className="text-sm text-slate-500 dark:text-slate-400 mt-1">
          {t('upload.supportedFormats')}
        </p>
      </div>

      <form onSubmit={handleSubmit} className="space-y-6">
        {/* Drag & Drop Upload Zone */}
        <div
          onDragOver={(e) => {
            e.preventDefault();
            if (!isUploadingActive) setDragOver(true);
          }}
          onDragLeave={() => setDragOver(false)}
          onDrop={!isUploadingActive ? handleDrop : undefined}
          onClick={() => !file && !isUploadingActive && fileInputRef.current?.click()}
          className={`relative border-2 border-dashed rounded-2xl p-8 text-center transition-all ${
            file
              ? 'border-indigo-500/50 bg-indigo-500/5'
              : dragOver
              ? 'border-indigo-500 bg-indigo-500/10 cursor-pointer'
              : theme === 'dark'
              ? 'border-slate-800 hover:border-slate-700 bg-slate-900/50 cursor-pointer'
              : 'border-slate-300 hover:border-slate-400 bg-white cursor-pointer'
          } ${isUploadingActive ? 'cursor-default pointer-events-none' : ''}`}
        >
          <input
            ref={fileInputRef}
            type="file"
            accept=".mp3,.wav,.m4a,.aac,.flac,.ogg,.opus,.mp4,.mkv,.mov,.webm,.avi"
            onChange={handleFileInputChange}
            disabled={isUploadingActive}
            className="hidden"
          />

          {!file ? (
            <div className="space-y-4">
              <div className="w-16 h-16 rounded-2xl bg-indigo-500/10 border border-indigo-500/20 text-indigo-500 flex items-center justify-center mx-auto shadow-sm">
                <UploadCloud className="w-8 h-8" />
              </div>
              <div className="space-y-1">
                <p className="text-base font-semibold text-slate-800 dark:text-slate-200">
                  {t('upload.dragDrop')}
                </p>
                <p className="text-sm text-indigo-500 font-medium">
                  {t('upload.browse')}
                </p>
              </div>
              <p className="text-xs text-slate-400">
                Audio & Video up to {(maxUploadSizeMb / 1024).toFixed(0)} GB ({(maxUploadSizeMb / 1024).toFixed(0)} GiB) • Resumable chunked upload ({uploadChunkSizeMb} MiB chunks)
              </p>
            </div>
          ) : (
            <div className="flex items-center justify-between p-4 rounded-xl bg-slate-800/60 border border-slate-700 text-start">
              <div className="flex items-center gap-3 min-w-0">
                <div className="w-12 h-12 rounded-lg bg-indigo-600/20 text-indigo-400 flex items-center justify-center shrink-0">
                  {isVideo ? <FileVideo className="w-6 h-6" /> : <FileAudio className="w-6 h-6" />}
                </div>
                <div className="min-w-0">
                  <div className="font-semibold text-sm text-slate-100 truncate max-w-md">
                    {file.name}
                  </div>
                  <div className="text-xs text-slate-400 flex items-center gap-3 font-mono mt-0.5">
                    <span>{formatFileSize(file.size)}</span>
                    <span>•</span>
                    <span className="uppercase">{file.name.split('.').pop()}</span>
                    <span>•</span>
                    <span className="text-indigo-400">
                      {Math.max(1, Math.ceil(file.size / uploadChunkSizeBytes))} Chunks ({uploadChunkSizeMb} MB)
                    </span>
                  </div>
                  {probingMedia && (
                    <div className="flex items-center gap-2 text-xs text-indigo-400 font-mono mt-1.5">
                      <Sparkles className="w-3.5 h-3.5 animate-spin" />
                      <span>Probing media container & audio streams with FFprobe...</span>
                    </div>
                  )}
                  {mediaProbe && (
                    <div className="flex items-center gap-2 text-xs text-slate-300 font-mono mt-1.5 flex-wrap">
                      <span className="px-1.5 py-0.5 rounded bg-slate-700 text-slate-200 uppercase">{mediaProbe.container_format}</span>
                      {mediaProbe.has_video && (
                        <span className="px-1.5 py-0.5 rounded bg-slate-700 text-violet-300">
                          Video: {mediaProbe.video_codec || 'detected'}
                        </span>
                      )}
                      <span className="px-1.5 py-0.5 rounded bg-slate-700 text-emerald-300">
                        Audio: {mediaProbe.audio_stream_count} stream(s)
                      </span>
                      <span>Duration: {mediaProbe.duration_seconds.toFixed(1)}s</span>
                    </div>
                  )}
                </div>
              </div>

              {!isUploadingActive && (
                <button
                  type="button"
                  onClick={(e) => {
                    e.stopPropagation();
                    setFile(null);
                    setMediaProbe(null);
                    setProbingMedia(false);
                    setSavedSessionPrompt(null);
                    if (fileInputRef.current) fileInputRef.current.value = '';
                  }}
                  className="p-2 rounded-lg hover:bg-slate-700 text-slate-400 hover:text-rose-400 transition-colors"
                  title={t('upload.remove')}
                >
                  <X className="w-5 h-5" />
                </button>
              )}
            </div>
          )}
        </div>

        {/* Saved Session Resume Prompt Banner */}
        {savedSessionPrompt && !isUploadingActive && (
          <div className="p-4 rounded-xl border border-indigo-500/40 bg-indigo-500/10 flex items-center justify-between gap-4">
            <div className="flex items-center gap-3">
              <div className="w-10 h-10 rounded-lg bg-indigo-500/20 text-indigo-400 flex items-center justify-center shrink-0">
                <RotateCcw className="w-5 h-5" />
              </div>
              <div className="text-sm">
                <p className="font-semibold text-slate-200">
                  Unfinished Upload Session Detected
                </p>
                <p className="text-xs text-slate-400">
                  {savedSessionPrompt.uploadedChunks} of {savedSessionPrompt.totalChunks} chunks uploaded (
                  {Math.round((savedSessionPrompt.uploadedChunks / savedSessionPrompt.totalChunks) * 100)}%).
                  You can resume immediately without re-uploading completed parts.
                </p>
              </div>
            </div>
            <div className="flex items-center gap-2 shrink-0">
              <button
                type="button"
                onClick={handleDiscardResume}
                className="px-3 py-1.5 rounded-lg border border-slate-700 hover:bg-slate-800 text-xs text-slate-300 font-medium transition-colors"
              >
                Discard
              </button>
              <button
                type="button"
                onClick={handleAcceptResume}
                className="px-3.5 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-xs text-white font-medium shadow-sm transition-colors flex items-center gap-1.5"
              >
                <Play className="w-3.5 h-3.5" />
                <span>Resume Upload</span>
              </button>
            </div>
          </div>
        )}

        {/* Validation Error Message */}
        {validationError && (
          <div className="flex items-center gap-2 p-3.5 rounded-xl bg-rose-500/10 border border-rose-500/20 text-rose-400 text-sm">
            <AlertTriangle className="w-4 h-4 shrink-0" />
            <span>{validationError}</span>
          </div>
        )}

        {/* Upload Error Message */}
        {uploadError && (
          <div className="flex items-center gap-2 p-3.5 rounded-xl bg-rose-500/10 border border-rose-500/20 text-rose-400 text-sm">
            <AlertCircle className="w-4 h-4 shrink-0" />
            <span>{uploadError}</span>
          </div>
        )}

        {/* ── Multi-State Resumable Upload Progress Dashboard ────────────────── */}
        {isUploadingActive && (
          <div className="p-6 rounded-2xl border border-indigo-500/30 bg-slate-900/80 shadow-lg space-y-4">
            {/* Header: Phase badge & actions */}
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2.5">
                {uploadPhase === 'preparing' && (
                  <span className="flex items-center gap-1.5 text-xs font-semibold px-2.5 py-1 rounded-full bg-indigo-500/10 text-indigo-400 border border-indigo-500/20">
                    <Sparkles className="w-3.5 h-3.5 animate-spin" />
                    Preparing Session...
                  </span>
                )}
                {uploadPhase === 'uploading' && (
                  <span className="flex items-center gap-1.5 text-xs font-semibold px-2.5 py-1 rounded-full bg-indigo-500/10 text-indigo-400 border border-indigo-500/20">
                    <UploadCloud className="w-3.5 h-3.5 animate-pulse" />
                    Uploading Chunks ({uploadChunkSizeMb} MB)
                  </span>
                )}
                {uploadPhase === 'paused' && (
                  <span className="flex items-center gap-1.5 text-xs font-semibold px-2.5 py-1 rounded-full bg-amber-500/10 text-amber-400 border border-amber-500/20">
                    <Pause className="w-3.5 h-3.5" />
                    Upload Paused
                  </span>
                )}
                {uploadPhase === 'interrupted' && (
                  <span className="flex items-center gap-1.5 text-xs font-semibold px-2.5 py-1 rounded-full bg-amber-500/10 text-amber-400 border border-amber-500/20">
                    <AlertTriangle className="w-3.5 h-3.5" />
                    Network Interrupted
                  </span>
                )}
                {uploadPhase === 'resuming' && (
                  <span className="flex items-center gap-1.5 text-xs font-semibold px-2.5 py-1 rounded-full bg-indigo-500/10 text-indigo-400 border border-indigo-500/20">
                    <RotateCcw className="w-3.5 h-3.5 animate-spin" />
                    Resuming Offset...
                  </span>
                )}
                {uploadPhase === 'verifying' && (
                  <span className="flex items-center gap-1.5 text-xs font-semibold px-2.5 py-1 rounded-full bg-violet-500/10 text-violet-400 border border-violet-500/20">
                    <CheckCircle2 className="w-3.5 h-3.5 animate-pulse" />
                    Verifying Media (FFprobe)...
                  </span>
                )}
                {uploadPhase === 'completed' && (
                  <span className="flex items-center gap-1.5 text-xs font-semibold px-2.5 py-1 rounded-full bg-emerald-500/10 text-emerald-400 border border-emerald-500/20">
                    <CheckCircle2 className="w-3.5 h-3.5" />
                    Upload Complete
                  </span>
                )}
                {uploadPhase === 'failed' && (
                  <span className="flex items-center gap-1.5 text-xs font-semibold px-2.5 py-1 rounded-full bg-rose-500/10 text-rose-400 border border-rose-500/20">
                    <AlertCircle className="w-3.5 h-3.5" />
                    Upload Failed
                  </span>
                )}

                <span className="text-xs text-slate-400 font-mono">
                  Chunk {Math.min(currentChunkIndex + 1, totalChunks || 1)} / {totalChunks || 1}
                </span>
              </div>

              {/* Progress Percentage */}
              <div className="font-mono text-xl font-bold text-indigo-400">
                {uploadPercent}%
              </div>
            </div>

            {/* Glowing Multi-Color Progress Bar */}
            <div className="w-full bg-slate-800 h-3 rounded-full overflow-hidden p-0.5 border border-slate-700/50">
              <div
                className={`h-full rounded-full transition-all duration-200 ${
                  uploadPhase === 'paused' || uploadPhase === 'interrupted'
                    ? 'bg-amber-400'
                    : uploadPhase === 'verifying'
                    ? 'bg-gradient-to-r from-violet-500 to-fuchsia-400 animate-pulse'
                    : uploadPhase === 'failed'
                    ? 'bg-rose-500'
                    : uploadPhase === 'completed'
                    ? 'bg-emerald-400'
                    : 'bg-gradient-to-r from-indigo-500 via-violet-500 to-indigo-400'
                }`}
                style={{ width: `${Math.max(2, uploadPercent)}%` }}
              />
            </div>

            {/* Detailed Real-Time Metrics Grid */}
            <div className="grid grid-cols-2 md:grid-cols-4 gap-3 pt-1 text-xs">
              <div className="p-2.5 rounded-lg bg-slate-800/50 border border-slate-700/40">
                <span className="text-slate-400 flex items-center gap-1 text-[11px]">
                  <HardDrive className="w-3.5 h-3.5 text-indigo-400" /> Transferred
                </span>
                <span className="font-mono font-semibold text-slate-200 mt-1 block">
                  {formatFileSize(uploadedBytes)} / {formatFileSize(file?.size || 0)}
                </span>
              </div>

              <div className="p-2.5 rounded-lg bg-slate-800/50 border border-slate-700/40">
                <span className="text-slate-400 flex items-center gap-1 text-[11px]">
                  <Clock className="w-3.5 h-3.5 text-indigo-400" /> Remaining
                </span>
                <span className="font-mono font-semibold text-slate-200 mt-1 block">
                  {formatFileSize(Math.max(0, (file?.size || 0) - uploadedBytes))}
                </span>
              </div>

              <div className="p-2.5 rounded-lg bg-slate-800/50 border border-slate-700/40">
                <span className="text-slate-400 flex items-center gap-1 text-[11px]">
                  <Zap className="w-3.5 h-3.5 text-indigo-400" /> Speed
                </span>
                <span className="font-mono font-semibold text-slate-200 mt-1 block">
                  {uploadSpeedBps > 1024 * 1024
                    ? `${(uploadSpeedBps / (1024 * 1024)).toFixed(1)} MB/s`
                    : `${(uploadSpeedBps / 1024).toFixed(0)} KB/s`}
                </span>
              </div>

              <div className="p-2.5 rounded-lg bg-slate-800/50 border border-slate-700/40">
                <span className="text-slate-400 flex items-center gap-1 text-[11px]">
                  <Clock className="w-3.5 h-3.5 text-indigo-400" /> ETA
                </span>
                <span className="font-mono font-semibold text-slate-200 mt-1 block">
                  {formatEta(etaSeconds)}
                </span>
              </div>
            </div>

            {/* Interactive Control Buttons */}
            <div className="flex items-center justify-end gap-2.5 pt-2 border-t border-slate-800">
              {uploadPhase === 'uploading' && (
                <button
                  type="button"
                  onClick={handlePause}
                  className="px-4 py-1.5 rounded-lg border border-amber-500/30 hover:bg-amber-500/10 text-amber-300 text-xs font-medium transition-colors flex items-center gap-1.5"
                >
                  <Pause className="w-3.5 h-3.5" />
                  <span>Pause</span>
                </button>
              )}

              {(uploadPhase === 'paused' || uploadPhase === 'interrupted') && (
                <button
                  type="button"
                  onClick={handleResume}
                  className="px-4 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-medium shadow-sm transition-colors flex items-center gap-1.5"
                >
                  <Play className="w-3.5 h-3.5" />
                  <span>Resume</span>
                </button>
              )}

              {uploadPhase === 'failed' && (
                <button
                  type="button"
                  onClick={() => file && executeChunkedUpload(file, currentSessionId || undefined, currentChunkIndex, totalChunks)}
                  className="px-4 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-medium shadow-sm transition-colors flex items-center gap-1.5"
                >
                  <RotateCcw className="w-3.5 h-3.5" />
                  <span>Retry Upload</span>
                </button>
              )}

              {uploadPhase !== 'verifying' && uploadPhase !== 'completed' && (
                <button
                  type="button"
                  onClick={handleCancel}
                  className="px-4 py-1.5 rounded-lg border border-rose-500/30 hover:bg-rose-500/10 text-rose-300 text-xs font-medium transition-colors flex items-center gap-1.5"
                >
                  <X className="w-3.5 h-3.5" />
                  <span>Cancel Upload</span>
                </button>
              )}
            </div>
          </div>
        )}

        {/* ── Smart Processing Modes Selection (Prompt 4.4) ── */}
        <div className={`p-6 rounded-2xl border space-y-4 ${cardBg} ${isUploadingActive ? 'opacity-60 pointer-events-none' : ''}`}>
          <div className="flex items-center justify-between border-b border-inherit pb-3">
            <div className="flex items-center gap-2 font-bold text-base text-slate-900 dark:text-white">
              <Layers className="w-5 h-5 text-indigo-500" />
              <span>{t('upload.processingMode')}</span>
            </div>
            <span className="text-xs text-slate-400 font-medium">Choose pipeline deliverable</span>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-3 gap-3.5">
            {/* Mode A: TRANSCRIPT_ONLY */}
            <div
              onClick={() => setProcessingMode('transcript_only')}
              className={`relative p-4 rounded-xl border text-start cursor-pointer transition-all flex flex-col justify-between ${
                processingMode === 'transcript_only'
                  ? 'border-indigo-500 bg-indigo-500/10 shadow-sm shadow-indigo-500/20 ring-1 ring-indigo-500'
                  : 'border-slate-800 bg-slate-800/40 hover:border-slate-700'
              }`}
            >
              <div className="space-y-2">
                <div className="flex items-center justify-between">
                  <div className="w-9 h-9 rounded-lg bg-indigo-500/20 text-indigo-400 flex items-center justify-center">
                    <FileText className="w-5 h-5" />
                  </div>
                  <span className="px-2 py-0.5 rounded-full text-[10px] font-semibold bg-slate-700/60 text-slate-300">
                    Storage Saver
                  </span>
                </div>
                <div>
                  <h3 className="font-semibold text-sm text-slate-100">{t('upload.modeTranscriptOnly')}</h3>
                  <p className="text-xs text-slate-400 mt-1 leading-relaxed">{t('upload.modeTranscriptOnlyDesc')}</p>
                </div>
              </div>
              <div className="mt-3 pt-2 border-t border-slate-700/40 flex items-center gap-1.5 text-[11px] text-slate-400">
                <Cpu className="w-3.5 h-3.5 text-indigo-400" />
                <span>ASR Inference: Active</span>
              </div>
            </div>

            {/* Mode B: AUDIO_ONLY */}
            <div
              onClick={() => setProcessingMode('audio_only')}
              className={`relative p-4 rounded-xl border text-start cursor-pointer transition-all flex flex-col justify-between ${
                processingMode === 'audio_only'
                  ? 'border-emerald-500 bg-emerald-500/10 shadow-sm shadow-emerald-500/20 ring-1 ring-emerald-500'
                  : 'border-slate-800 bg-slate-800/40 hover:border-slate-700'
              }`}
            >
              <div className="space-y-2">
                <div className="flex items-center justify-between">
                  <div className="w-9 h-9 rounded-lg bg-emerald-500/20 text-emerald-400 flex items-center justify-center">
                    <Volume2 className="w-5 h-5" />
                  </div>
                  <span className="px-2 py-0.5 rounded-full text-[10px] font-semibold bg-emerald-500/20 text-emerald-300 border border-emerald-500/30">
                    Fast • 0% AI Load
                  </span>
                </div>
                <div>
                  <h3 className="font-semibold text-sm text-slate-100">{t('upload.modeAudioOnly')}</h3>
                  <p className="text-xs text-slate-400 mt-1 leading-relaxed">{t('upload.modeAudioOnlyDesc')}</p>
                </div>
              </div>
              <div className="mt-3 pt-2 border-t border-slate-700/40 flex items-center gap-1.5 text-[11px] text-emerald-400">
                <Zap className="w-3.5 h-3.5" />
                <span>Stream Copy / Transcode Only</span>
              </div>
            </div>

            {/* Mode C: AUDIO_AND_TRANSCRIPT */}
            <div
              onClick={() => setProcessingMode('audio_and_transcript')}
              className={`relative p-4 rounded-xl border text-start cursor-pointer transition-all flex flex-col justify-between ${
                processingMode === 'audio_and_transcript'
                  ? 'border-violet-500 bg-violet-500/10 shadow-sm shadow-violet-500/20 ring-1 ring-violet-500'
                  : 'border-slate-800 bg-slate-800/40 hover:border-slate-700'
              }`}
            >
              <div className="space-y-2">
                <div className="flex items-center justify-between">
                  <div className="w-9 h-9 rounded-lg bg-violet-500/20 text-violet-400 flex items-center justify-center">
                    <Sparkles className="w-5 h-5" />
                  </div>
                  <span className="px-2 py-0.5 rounded-full text-[10px] font-semibold bg-violet-500/20 text-violet-300 border border-violet-500/30">
                    Dual Deliverable
                  </span>
                </div>
                <div>
                  <h3 className="font-semibold text-sm text-slate-100">{t('upload.modeAudioAndTranscript')}</h3>
                  <p className="text-xs text-slate-400 mt-1 leading-relaxed">{t('upload.modeAudioAndTranscriptDesc')}</p>
                </div>
              </div>
              <div className="mt-3 pt-2 border-t border-slate-700/40 flex items-center gap-1.5 text-[11px] text-violet-400">
                <Layers className="w-3.5 h-3.5" />
                <span>Single-Pass Extract + ASR</span>
              </div>
            </div>
          </div>

          {/* Contextual Options: Deliverable format & audio streams & resource profile */}
          <div className="grid grid-cols-1 md:grid-cols-3 gap-4 pt-3 border-t border-slate-800">
            {/* Format selector (for audio_only and audio_and_transcript) */}
            {(processingMode === 'audio_only' || processingMode === 'audio_and_transcript') && (
              <div className="space-y-1.5">
                <label className="text-xs font-semibold text-slate-300 flex items-center gap-1.5">
                  <Music className="w-3.5 h-3.5 text-indigo-400" />
                  <span>{t('upload.deliverableFormat')}</span>
                </label>
                <select
                  value={outputAudioFormat}
                  onChange={(e) => setOutputAudioFormat(e.target.value as any)}
                  disabled={isUploadingActive}
                  className="w-full p-2.5 rounded-lg border border-slate-700 bg-slate-800 text-slate-200 text-sm focus:outline-none focus:border-indigo-500 font-mono"
                >
                  <option value="mp3">MP3 (Universal, 192k CBR)</option>
                  <option value="wav">WAV (Lossless PCM 16-bit)</option>
                  <option value="m4a">M4A (Efficient AAC / Stream Copy)</option>
                </select>
              </div>
            )}

            {/* Multi-stream audio selector if multiple tracks detected */}
            {mediaProbe && mediaProbe.audio_stream_count > 1 && (
              <div className="space-y-1.5">
                <label className="text-xs font-semibold text-slate-300 flex items-center gap-1.5">
                  <Volume2 className="w-3.5 h-3.5 text-indigo-400" />
                  <span>{t('upload.audioStream')}</span>
                </label>
                <select
                  value={selectedAudioStreamIndex}
                  onChange={(e) => setSelectedAudioStreamIndex(Number(e.target.value))}
                  disabled={isUploadingActive}
                  className="w-full p-2.5 rounded-lg border border-slate-700 bg-slate-800 text-slate-200 text-sm focus:outline-none focus:border-indigo-500 font-mono text-xs"
                >
                  {mediaProbe.audio_streams.map((s) => (
                    <option key={s.index} value={s.index}>
                      Track #{s.audio_index !== undefined ? s.audio_index : s.index} (Stream #{s.index}): {s.codec.toUpperCase()} • {s.channels}ch {s.language ? `[${s.language}]` : ''} {s.title ? `- ${s.title}` : ''}
                    </option>
                  ))}
                </select>
              </div>
            )}

            {/* Resource Profile Selector */}
            <div className="space-y-1.5">
              <label className="text-xs font-semibold text-slate-300 flex items-center gap-1.5">
                <Sliders className="w-3.5 h-3.5 text-indigo-400" />
                <span>{t('upload.resourceProfile')}</span>
              </label>
              <select
                value={resourceProfile}
                onChange={(e) => setResourceProfile(e.target.value as any)}
                disabled={isUploadingActive}
                className="w-full p-2.5 rounded-lg border border-slate-700 bg-slate-800 text-slate-200 text-sm focus:outline-none focus:border-indigo-500"
              >
                <option value="low">{t('upload.profileLow')}</option>
                <option value="balanced">{t('upload.profileBalanced')}</option>
                <option value="performance">{t('upload.profilePerformance')}</option>
              </select>
            </div>
          </div>
        </div>

        {/* Transcription Configuration Panel */}
        <div className={`p-6 rounded-2xl border space-y-5 ${cardBg} ${isUploadingActive ? 'opacity-60 pointer-events-none' : ''}`}>
          <div className="flex items-center gap-2 font-bold text-base text-slate-900 dark:text-white border-b border-inherit pb-3">
            <Sparkles className="w-5 h-5 text-indigo-500" />
            <span>{t('upload.configTitle')}</span>
          </div>

          {processingMode === 'audio_only' ? (
            <div className="p-4 rounded-xl bg-emerald-500/10 border border-emerald-500/20 text-emerald-300 text-xs flex items-center gap-3">
              <CheckCircle2 className="w-5 h-5 shrink-0 text-emerald-400" />
              <div>
                <p className="font-semibold text-emerald-200">{t('upload.modeAudioOnly')}</p>
                <p className="text-emerald-400/80 mt-0.5">{t('upload.audioOnlyNotice')}</p>
              </div>
            </div>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
              {/* ASR Engine */}
              <div className="space-y-1.5">
                <label htmlFor="engine-select" className="text-xs font-semibold text-slate-700 dark:text-slate-300">
                  {t('upload.engine')}
                </label>
                <select
                  id="engine-select"
                  aria-label={t('upload.engine')}
                  value={selectedEngine}
                  onChange={(e) => handleEngineChange(e.target.value)}
                  disabled={isUploadingActive}
                  className="w-full p-2.5 rounded-lg border border-slate-700 bg-slate-800 text-slate-200 text-sm focus:outline-none focus:border-indigo-500"
                >
                  {engines.map((eng) => (
                    <option
                      key={eng.engine_id}
                      value={eng.engine_id}
                      disabled={!eng.is_installed}
                    >
                      {eng.display_name}{' '}
                      {!eng.is_installed
                        ? '(Missing Dependencies)'
                        : !eng.weights_available && eng.engine_id !== 'mock-asr'
                        ? '(Download Required)'
                        : ''}{' '}
                      {eng.engine_id === 'qwen-cleo' ? '★' : ''}
                    </option>
                  ))}
                </select>
                {(() => {
                  const curEng = engines.find((e) => e.engine_id === selectedEngine);
                  if (!curEng) return null;
                  return (
                    <div className="flex items-center gap-2 pt-1 text-xs">
                      <span
                        className={`px-2 py-0.5 rounded-full text-[10px] font-medium border ${
                          !curEng.is_installed
                            ? 'bg-rose-500/10 text-rose-400 border-rose-500/20'
                            : curEng.weights_available || curEng.engine_id === 'mock-asr'
                            ? 'bg-emerald-500/10 text-emerald-400 border-emerald-500/20'
                            : 'bg-amber-500/10 text-amber-400 border-amber-500/20'
                        }`}
                      >
                        {!curEng.is_installed
                          ? 'Dependencies Missing'
                          : curEng.weights_available || curEng.engine_id === 'mock-asr'
                          ? 'Ready for Inference'
                          : 'Weights Download Required'}
                      </span>
                      <span className="text-[11px] text-slate-400">
                        {curEng.status_message}
                      </span>
                    </div>
                  );
                })()}
                <p className="text-[11px] text-slate-400">
                  {selectedEngine === 'qwen-cleo'
                    ? 'Fine-tuned specifically for Egyptian Arabic + English technical code-switching.'
                    : selectedEngine === 'faster-whisper'
                    ? 'CTranslate2 fast inference baseline.'
                    : selectedEngine === 'mock-asr'
                    ? 'Mock engine for instantaneous testing without VRAM.'
                    : 'Standard ASR model.'}
                </p>
              </div>

              {/* Model Selection */}
              <div className="space-y-1.5">
                <label className="text-xs font-semibold text-slate-700 dark:text-slate-300">
                  {t('upload.model')}
                </label>
                <select
                  value={selectedModel}
                  onChange={(e) => setSelectedModel(e.target.value)}
                  disabled={isUploadingActive || modelDownloading}
                  className="w-full p-2.5 rounded-lg border border-slate-700 bg-slate-800 text-slate-200 text-sm focus:outline-none focus:border-indigo-500 font-mono text-xs"
                >
                  {models.filter((m) => m.engine === selectedEngine).length > 0 ? (
                    models
                      .filter((m) => m.engine === selectedEngine)
                      .map((m) => (
                        <option key={m.model_id} value={m.model_id}>
                          {m.display_name} {m.recommended ? '(Recommended)' : ''}
                        </option>
                      ))
                  ) : (
                    <option value={selectedModel || ''}>
                      {selectedModel || 'Default Model'}
                    </option>
                  )}
                </select>
              </div>

              {/* Model Status & Download Banner */}
              {(() => {
                const curModel = models.find((m) => m.model_id === selectedModel);
                if (!curModel) return null;
                const isMissing =
                  curModel.readiness_status === 'weights_missing' ||
                  (!curModel.is_downloaded && curModel.engine !== 'mock-asr' && curModel.model_id.includes('whisper-large'));
                const isReady = curModel.is_downloaded || curModel.readiness_status === 'ready';

                return (
                  <div className="col-span-1 md:col-span-2 p-3.5 rounded-xl border border-slate-700/60 bg-slate-800/40 space-y-2">
                    <div className="flex items-center justify-between text-xs">
                      <div className="flex items-center gap-2">
                        <span className="font-semibold text-slate-200">{curModel.display_name}</span>
                        {curModel.size_display && (
                          <span className="px-2 py-0.5 rounded text-[10px] font-mono bg-slate-700 text-slate-300">
                            {curModel.size_display}
                          </span>
                        )}
                      </div>
                      {isReady ? (
                        <span className="px-2.5 py-0.5 rounded-full text-[10px] font-medium bg-emerald-500/10 text-emerald-400 border border-emerald-500/20">
                          ✓ Ready Locally
                        </span>
                      ) : (
                        <span className="px-2.5 py-0.5 rounded-full text-[10px] font-medium bg-amber-500/10 text-amber-400 border border-amber-500/20">
                          Download Required
                        </span>
                      )}
                    </div>

                    <p className="text-[11px] text-slate-400">{curModel.target}</p>

                    {/* Download Action or Progress */}
                    {isMissing && !modelDownloading && (
                      <div className="pt-2 flex items-center justify-between border-t border-slate-700/40">
                        <span className="text-[11px] text-amber-300/80">
                          Weights (~{curModel.size_display || '1.62 GB'}) must be downloaded before transcription.
                        </span>
                        <button
                          type="button"
                          onClick={() => handleDownloadModel(selectedModel)}
                          className="px-3.5 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-medium shadow-sm transition-all flex items-center gap-1.5"
                        >
                          <Sparkles className="w-3.5 h-3.5" />
                          <span>Download Model ({curModel.size_display || '1.62 GB'})</span>
                        </button>
                      </div>
                    )}

                    {modelDownloading && modelDownloadProgress && (
                      <div className="pt-2 space-y-2 border-t border-slate-700/40">
                        <div className="flex justify-between items-center text-xs">
                          <span className="text-indigo-300 flex items-center gap-1.5 font-medium">
                            <Sparkles className="w-3.5 h-3.5 animate-spin text-indigo-400" />
                            Downloading model weights...
                          </span>
                          <span className="font-mono text-indigo-400 font-bold">
                            {modelDownloadProgress.progress_percentage}%
                          </span>
                        </div>
                        <div className="w-full bg-slate-700 h-2 rounded-full overflow-hidden">
                          <div
                            className="bg-gradient-to-r from-indigo-500 to-emerald-400 h-full rounded-full transition-all duration-200"
                            style={{ width: `${modelDownloadProgress.progress_percentage}%` }}
                          />
                        </div>
                        <div className="flex justify-between text-[10px] text-slate-400 font-mono">
                          <span>
                            {(modelDownloadProgress.downloaded_bytes / (1024 * 1024)).toFixed(1)} MB /{' '}
                            {(modelDownloadProgress.total_bytes / (1024 * 1024)).toFixed(1)} MB
                          </span>
                          <span>{modelDownloadProgress.speed_kbps} KB/s</span>
                        </div>
                      </div>
                    )}
                  </div>
                );
              })()}

              {/* Compute Device */}
              <div className="space-y-1.5">
                <label className="text-xs font-semibold text-slate-700 dark:text-slate-300">
                  {t('upload.device')}
                </label>
                <select
                  value={selectedDevice}
                  onChange={(e) => setSelectedDevice(e.target.value)}
                  disabled={isUploadingActive}
                  className="w-full p-2.5 rounded-lg border border-slate-700 bg-slate-800 text-slate-200 text-sm focus:outline-none focus:border-indigo-500"
                >
                  <option value="auto">{t('upload.deviceAuto')}</option>
                  <option value="cuda" disabled={!systemInfo?.gpu?.available}>
                    {t('upload.deviceCuda')} {!systemInfo?.gpu?.available ? '(No GPU Detected)' : ''}
                  </option>
                  <option value="cpu">{t('upload.deviceCpu')}</option>
                </select>
              </div>

              {/* Mode selection (Clean vs Verbatim) */}
              <div className="space-y-1.5">
                <label className="text-xs font-semibold text-slate-700 dark:text-slate-300">
                  {t('upload.mode')}
                </label>
                <div className="grid grid-cols-2 gap-2">
                  <button
                    type="button"
                    onClick={() => setSelectedMode('clean')}
                    disabled={isUploadingActive}
                    className={`p-2.5 rounded-lg border text-xs font-medium text-center transition-all ${
                      selectedMode === 'clean'
                        ? 'border-indigo-500 bg-indigo-500/10 text-indigo-400 font-semibold'
                        : 'border-slate-700 bg-slate-800/50 text-slate-400 hover:text-slate-200'
                    }`}
                  >
                    {t('upload.modeClean')}
                  </button>
                  <button
                    type="button"
                    onClick={() => setSelectedMode('verbatim')}
                    disabled={isUploadingActive}
                    className={`p-2.5 rounded-lg border text-xs font-medium text-center transition-all ${
                      selectedMode === 'verbatim'
                        ? 'border-indigo-500 bg-indigo-500/10 text-indigo-400 font-semibold'
                        : 'border-slate-700 bg-slate-800/50 text-slate-400 hover:text-slate-200'
                    }`}
                  >
                    {t('upload.modeVerbatim')}
                  </button>
                </div>
                <p className="text-[11px] text-slate-400">
                  {selectedMode === 'clean'
                    ? t('upload.modeCleanDesc')
                    : t('upload.modeVerbatimDesc')}
                </p>
              </div>
            </div>
          )}
        </div>

        {/* Submit Button */}
        {(() => {
          const curModel = models.find((m) => m.model_id === selectedModel);
          const isWeightsMissing =
            processingMode !== 'audio_only' &&
            curModel &&
            (curModel.readiness_status === 'weights_missing' ||
              (!curModel.is_downloaded && curModel.engine !== 'mock-asr' && curModel.model_id.includes('whisper-large')));
          const isSubmittable =
            file &&
            !isUploadingActive &&
            (processingMode === 'audio_only' || (!modelDownloading && !isWeightsMissing));

          return (
            <div className="flex flex-col items-end gap-2">
              {isWeightsMissing && (
                <span className="text-xs text-amber-400 font-medium">
                  Model weights must be downloaded before starting transcription.
                </span>
              )}
              <button
                type="submit"
                disabled={!isSubmittable}
                className={`flex items-center gap-2 px-8 py-3.5 rounded-xl text-white font-medium text-sm shadow-md transition-all ${
                  !isSubmittable
                    ? 'bg-slate-700 opacity-50 cursor-not-allowed'
                    : processingMode === 'audio_only'
                    ? 'bg-emerald-600 hover:bg-emerald-500 shadow-emerald-600/30 hover:scale-[1.02] active:scale-[0.98]'
                    : 'bg-indigo-600 hover:bg-indigo-500 shadow-indigo-600/30 hover:scale-[1.02] active:scale-[0.98]'
                }`}
              >
                {processingMode === 'audio_only' ? <Volume2 className="w-5 h-5" /> : <UploadCloud className="w-5 h-5" />}
                <span>
                  {isUploadingActive
                    ? t('upload.uploading')
                    : processingMode === 'audio_only'
                    ? t('upload.modeAudioOnly')
                    : t('upload.startBtn')}
                </span>
                {isRtl ? <ArrowLeft className="w-4 h-4" /> : <ArrowRight className="w-4 h-4" />}
              </button>
            </div>
          );
        })()}
      </form>
    </div>
  );
};
