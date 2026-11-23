import React, { useEffect, useState, useRef, useMemo } from 'react';
import { useParams, Link } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import {
  Save,
  Copy,
  Check,
  Search,
  Download,
  Play,
  Pause,
  Volume2,
  VolumeX,
  Clock,
  Sparkles,
  ArrowLeft,
  ArrowRight,
  AlertCircle,
  Music,
  RotateCcw,
  CheckCheck,
  Wand2,
  X,
} from 'lucide-react';
import { useTheme } from '../context/ThemeContext';
import { api } from '../api/client';
import type {
  AudioChunk,
  CorrectionRun,
  CorrectionSuggestion,
  ExportFormat,
  Transcript,
  TranscriptionJobDetail,
} from '../api/types';

export const TranscriptView: React.FC = () => {
  const { id } = useParams<{ id: string }>();
  const { t, i18n } = useTranslation();
  const { theme } = useTheme();
  const isRtl = i18n.language === 'ar';

  const [job, setJob] = useState<TranscriptionJobDetail | null>(null);
  const [transcript, setTranscript] = useState<Transcript | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Tab: 'edited' | 'formatted' | 'raw'
  const [activeTab, setActiveTab] = useState<'edited' | 'formatted' | 'raw'>('edited');
  const [editedText, setEditedText] = useState<string>('');
  const [lastSavedText, setLastSavedText] = useState<string>('');
  const [saving, setSaving] = useState(false);
  const [saveSuccess, setSaveSuccess] = useState(false);
  const [copied, setCopied] = useState(false);

  // Technical Glossary state (Prompt 4.6)
  const [glossaryModalOpen, setGlossaryModalOpen] = useState(false);
  const [glossarySuggestions, setGlossarySuggestions] = useState<any[]>([]);
  const [selectedSuggestions, setSelectedSuggestions] = useState<Set<number>>(new Set());
  const [loadingGlossary, setLoadingGlossary] = useState(false);

  // AI Transcript Review state (Prompt 5.0)
  const [aiModalOpen, setAiModalOpen] = useState(false);
  const [aiRun, setAiRun] = useState<CorrectionRun | null>(null);
  const [aiSuggestions, setAiSuggestions] = useState<CorrectionSuggestion[]>([]);
  const [loadingAi, setLoadingAi] = useState(false);
  const [aiFilterCategory, setAiFilterCategory] = useState<string>('all');
  const [aiFilterConfidence, setAiFilterConfidence] = useState<string>('all');
  const [revertingAi, setRevertingAi] = useState(false);

  // Dirty state tracking for unsaved edits
  const isDirty = activeTab === 'edited' && editedText !== lastSavedText;

  // Search in transcript
  const [searchQuery, setSearchQuery] = useState('');

  // Audio Playback State
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const [isPlaying, setIsPlaying] = useState(false);
  const [currentTime, setCurrentTime] = useState(0);
  const [duration, setDuration] = useState(0);
  const [playbackRate, setPlaybackRate] = useState(1);
  const [volume, setVolume] = useState(1);
  const [isMuted, setIsMuted] = useState(false);

  // Export Modal / State
  const [exportModalOpen, setExportModalOpen] = useState(false);
  const [exportFormat, setExportFormat] = useState<ExportFormat>('docx');
  const [exportSource, setExportSource] = useState<'edited' | 'reviewed' | 'formatted' | 'raw' | 'suggested'>('edited');
  const [exporting, setExporting] = useState(false);

  const filteredAiSuggestions = useMemo(() => {
    return aiSuggestions.filter((s) => {
      if (aiFilterCategory !== 'all' && s.category !== aiFilterCategory) return false;
      if (aiFilterConfidence !== 'all' && s.confidence !== aiFilterConfidence) return false;
      return true;
    });
  }, [aiSuggestions, aiFilterCategory, aiFilterConfidence]);

  const loadJobData = async () => {
    if (!id) return;
    setLoading(true);
    try {
      const jobData = await api.getTranscriptionJob(id);
      setJob(jobData);

      if (jobData.transcript) {
        setTranscript(jobData.transcript);
        // Default edited text to existing edited text, or formatted text, or raw text
        const initialText =
          jobData.transcript.edited_text ||
          jobData.transcript.formatted_text ||
          jobData.transcript.raw_text ||
          '';
        setEditedText(initialText);
        setLastSavedText(initialText);
      }
    } catch (err: any) {
      setError(err?.message || 'Failed to load transcript data');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadJobData();
  }, [id]);

  // Warn before browser reload or tab close if unsaved changes exist
  useEffect(() => {
    const handleBeforeUnload = (e: BeforeUnloadEvent) => {
      if (isDirty) {
        e.preventDefault();
        e.returnValue = '';
        return '';
      }
    };
    window.addEventListener('beforeunload', handleBeforeUnload);
    return () => {
      window.removeEventListener('beforeunload', handleBeforeUnload);
    };
  }, [isDirty]);

  // Audio element listeners
  useEffect(() => {
    const audio = audioRef.current;
    if (!audio) return;

    const onTimeUpdate = () => setCurrentTime(audio.currentTime);
    const onLoadedMetadata = () => setDuration(audio.duration || 0);
    const onEnded = () => setIsPlaying(false);

    audio.addEventListener('timeupdate', onTimeUpdate);
    audio.addEventListener('loadedmetadata', onLoadedMetadata);
    audio.addEventListener('ended', onEnded);

    return () => {
      audio.removeEventListener('timeupdate', onTimeUpdate);
      audio.removeEventListener('loadedmetadata', onLoadedMetadata);
      audio.removeEventListener('ended', onEnded);
    };
  }, [job]);

  const togglePlay = () => {
    if (!audioRef.current) return;
    if (isPlaying) {
      audioRef.current.pause();
      setIsPlaying(false);
    } else {
      audioRef.current.play().then(() => setIsPlaying(true)).catch(console.error);
    }
  };

  const handleSeek = (time: number) => {
    if (!audioRef.current) return;
    audioRef.current.currentTime = time;
    setCurrentTime(time);
  };

  const handleRateChange = (rate: number) => {
    if (!audioRef.current) return;
    audioRef.current.playbackRate = rate;
    setPlaybackRate(rate);
  };

  const toggleMute = () => {
    if (!audioRef.current) return;
    const nextMuted = !isMuted;
    audioRef.current.muted = nextMuted;
    setIsMuted(nextMuted);
  };

  const handleVolumeChange = (vol: number) => {
    if (!audioRef.current) return;
    audioRef.current.volume = vol;
    setVolume(vol);
    if (vol === 0) setIsMuted(true);
    else setIsMuted(false);
  };

  // Seek to chunk start time
  const handleChunkClick = (chunk: AudioChunk) => {
    handleSeek(chunk.start_time);
    if (audioRef.current && !isPlaying) {
      audioRef.current.play().then(() => setIsPlaying(true)).catch(console.error);
    }
  };

  // Save manual edits
  const handleSaveEdits = async () => {
    if (!id || saving) return;
    setSaving(true);
    setSaveSuccess(false);
    try {
      const updated = await api.updateTranscript(id, editedText);
      setTranscript(updated);
      setLastSavedText(editedText);
      setSaveSuccess(true);
      setTimeout(() => setSaveSuccess(false), 3000);
    } catch (err: any) {
      alert(`Save error: ${err.message || 'Could not save edits'}`);
    } finally {
      setSaving(false);
    }
  };

  // Technical Glossary handlers (Prompt 4.6)
  const handleOpenGlossary = async () => {
    if (!id) return;
    setLoadingGlossary(true);
    try {
      const res = await api.getGlossarySuggestions(id);
      setGlossarySuggestions(res.suggestions || []);
      setSelectedSuggestions(new Set((res.suggestions || []).map((_: any, idx: number) => idx)));
      setGlossaryModalOpen(true);
    } catch (err: any) {
      alert(`Could not load glossary suggestions: ${err.message || 'Unknown error'}`);
    } finally {
      setLoadingGlossary(false);
    }
  };

  const handleApplyGlossary = async () => {
    if (!id) return;
    const toApply = glossarySuggestions.filter((_, idx) => selectedSuggestions.has(idx));
    if (toApply.length === 0) {
      setGlossaryModalOpen(false);
      return;
    }
    try {
      const res = await api.applyGlossarySuggestions(id, toApply);
      setEditedText(res.corrected_text);
      setActiveTab('edited');
      setGlossaryModalOpen(false);
      setSaveSuccess(true);
      setTimeout(() => setSaveSuccess(false), 3000);
    } catch (err: any) {
      alert(`Could not apply corrections: ${err.message || 'Unknown error'}`);
    }
  };

  // AI Transcript Review Handlers (Prompt 5.0)
  const handleOpenAiReview = async () => {
    if (!id) return;
    setLoadingAi(true);
    try {
      const existingRuns = await api.getCorrectionRuns(id);
      let runDetail: any;
      if (existingRuns && existingRuns.length > 0) {
        runDetail = await api.getCorrectionRunDetail(id, existingRuns[0].id);
      } else {
        const newRun = await api.startCorrection(id, 'auto');
        runDetail = await api.getCorrectionRunDetail(id, newRun.id);
      }
      setAiRun(runDetail);
      setAiSuggestions(runDetail.suggestions || []);
      setAiModalOpen(true);
    } catch (err: any) {
      alert(`Could not run AI transcript review: ${err.message || 'Unknown error'}`);
    } finally {
      setLoadingAi(false);
    }
  };

  const handleRerunAiCorrection = async () => {
    if (!id) return;
    setLoadingAi(true);
    try {
      const newRun = await api.startCorrection(id, 'auto');
      const runDetail = await api.getCorrectionRunDetail(id, newRun.id);
      setAiRun(runDetail);
      setAiSuggestions(runDetail.suggestions || []);
    } catch (err: any) {
      alert(`Could not start new correction run: ${err.message || 'Unknown error'}`);
    } finally {
      setLoadingAi(false);
    }
  };

  const handleAcceptSuggestion = async (sugId: string) => {
    if (!id || !aiRun) return;
    try {
      const updatedSug = await api.acceptCorrectionSuggestion(id, aiRun.id, sugId);
      setAiSuggestions((prev) =>
        prev.map((s) => (s.id === sugId ? updatedSug : s))
      );
      await loadJobData();
    } catch (err: any) {
      alert(`Error accepting suggestion: ${err.message || 'Unknown error'}`);
    }
  };

  const handleRejectSuggestion = async (sugId: string) => {
    if (!id || !aiRun) return;
    try {
      const updatedSug = await api.rejectCorrectionSuggestion(id, aiRun.id, sugId);
      setAiSuggestions((prev) =>
        prev.map((s) => (s.id === sugId ? updatedSug : s))
      );
      await loadJobData();
    } catch (err: any) {
      alert(`Error rejecting suggestion: ${err.message || 'Unknown error'}`);
    }
  };

  const handleAcceptAllAiSuggestions = async (excludeSuspicious = false) => {
    if (!id || !aiRun) return;
    try {
      await api.acceptAllCorrections(id, aiRun.id, excludeSuspicious);
      const runDetail = await api.getCorrectionRunDetail(id, aiRun.id);
      setAiRun(runDetail);
      setAiSuggestions(runDetail.suggestions || []);
      await loadJobData();
      setActiveTab('edited');
    } catch (err: any) {
      alert(`Error accepting suggestions: ${err.message || 'Unknown error'}`);
    }
  };

  const handleRevertAiRun = async () => {
    if (!id || !aiRun) return;
    setRevertingAi(true);
    try {
      await api.revertCorrectionRun(id, aiRun.id);
      const runDetail = await api.getCorrectionRunDetail(id, aiRun.id);
      setAiRun(runDetail);
      setAiSuggestions(runDetail.suggestions || []);
      await loadJobData();
      alert(t('editor.revertedSuccess'));
    } catch (err: any) {
      alert(`Error reverting transcript: ${err.message || 'Unknown error'}`);
    } finally {
      setRevertingAi(false);
    }
  };

  const handlePlaySuggestionAudio = (startTime?: number | null) => {
    if (startTime == null || !audioRef.current) return;
    audioRef.current.currentTime = Math.max(0, startTime - 0.5);
    audioRef.current.play().then(() => setIsPlaying(true)).catch(console.error);
  };

  // Copy full current text
  const handleCopy = () => {
    const textToCopy =
      activeTab === 'edited'
        ? editedText
        : activeTab === 'formatted'
        ? transcript?.formatted_text || ''
        : transcript?.raw_text || '';

    navigator.clipboard.writeText(textToCopy);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  // Trigger export download
  const handleDownloadExport = async () => {
    if (!id || !job) return;
    setExporting(true);
    try {
      await api.downloadExport(
        id,
        exportFormat,
        exportSource,
        `${job.original_filename.replace(/\.[^/.]+$/, '')}.${exportFormat}`
      );
      setExportModalOpen(false);
    } catch (err: any) {
      alert(`Export error: ${err.message || t('export.error')}`);
    } finally {
      setExporting(false);
    }
  };

  // Statistics calculation
  const stats = useMemo(() => {
    const text =
      activeTab === 'edited'
        ? editedText
        : activeTab === 'formatted'
        ? transcript?.formatted_text || ''
        : transcript?.raw_text || '';

    const words = text.trim() ? text.trim().split(/\s+/).length : 0;
    const chars = text.length;

    let searchMatches = 0;
    if (searchQuery.trim()) {
      const regex = new RegExp(searchQuery.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'), 'gi');
      const matches = text.match(regex);
      searchMatches = matches ? matches.length : 0;
    }

    return { words, chars, searchMatches };
  }, [editedText, transcript, activeTab, searchQuery]);

  const formatTime = (secs: number) => {
    const m = Math.floor(secs / 60);
    const s = Math.floor(secs % 60);
    return `${m}:${s < 10 ? '0' : ''}${s}`;
  };

  const cardBg =
    theme === 'dark'
      ? 'bg-slate-900 border-slate-800'
      : 'bg-white border-slate-200 shadow-sm';

  if (loading) {
    return (
      <div className="flex flex-col items-center justify-center py-20 space-y-3">
        <Sparkles className="w-8 h-8 text-indigo-500 animate-spin" />
        <p className="text-sm text-slate-400">{t('common.loading')}</p>
      </div>
    );
  }

  if (error || !job) {
    return (
      <div className="max-w-2xl mx-auto p-8 rounded-2xl border border-rose-500/20 bg-rose-500/10 text-center space-y-4">
        <AlertCircle className="w-10 h-10 text-rose-400 mx-auto" />
        <h2 className="text-lg font-bold text-rose-300">
          {error || 'Transcript not found'}
        </h2>
        <Link
          to="/queue"
          className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-slate-800 text-slate-200 text-sm font-medium"
        >
          {isRtl ? <ArrowRight className="w-4 h-4" /> : <ArrowLeft className="w-4 h-4" />}
          <span>{t('nav.queue')}</span>
        </Link>
      </div>
    );
  }

  return (
    <div className="max-w-7xl mx-auto space-y-6">
      {/* Top Bar: Title, Job Details, Export & Copy Actions */}
      <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
        <div className="space-y-1 min-w-0">
          <div className="flex items-center gap-2">
            <Link
              to="/history"
              onClick={(e) => {
                if (isDirty) {
                  const confirmed = window.confirm(
                    'You have unsaved changes in your transcript. Are you sure you want to leave without saving?'
                  );
                  if (!confirmed) e.preventDefault();
                }
              }}
              className="p-1 rounded-lg hover:bg-slate-800 text-slate-400 hover:text-slate-200 transition-colors"
              title="Back to History"
            >
              {isRtl ? <ArrowRight className="w-4 h-4" /> : <ArrowLeft className="w-4 h-4" />}
            </Link>
            <h1 className="text-xl md:text-2xl font-bold text-slate-900 dark:text-white truncate max-w-2xl">
              {job.original_filename}
            </h1>
          </div>
          <div className="flex items-center gap-3 text-xs text-slate-400 font-mono flex-wrap">
            <span>Engine: {job.selected_engine}</span>
            <span>•</span>
            <span>Mode: {job.selected_mode}</span>
            <span>•</span>
            <span>
              {t('editor.duration')}: {job.duration_seconds ? `${job.duration_seconds.toFixed(1)}s` : t('common.durationUnknown')}
            </span>
            {transcript && (
              <>
                <span>•</span>
                <span>{t('editor.version')}: v{transcript.version}</span>
              </>
            )}
          </div>
        </div>

        {/* Action buttons */}
        <div className="flex items-center gap-2 shrink-0 flex-wrap">
          <button
            type="button"
            onClick={handleCopy}
            className={`flex items-center gap-1.5 px-3.5 py-2 rounded-xl text-xs font-medium border transition-colors ${
              copied
                ? 'bg-emerald-500/10 text-emerald-400 border-emerald-500/30'
                : theme === 'dark'
                ? 'bg-slate-800 border-slate-700 text-slate-200 hover:bg-slate-750'
                : 'bg-white border-slate-300 text-slate-700 hover:bg-slate-50'
            }`}
          >
            {copied ? <Check className="w-4 h-4" /> : <Copy className="w-4 h-4" />}
            <span>{copied ? t('editor.copied') : t('editor.copyAll')}</span>
          </button>

          <button
            type="button"
            onClick={handleOpenGlossary}
            disabled={loadingGlossary}
            className="flex items-center gap-1.5 px-3 py-2 rounded-xl text-xs font-medium border border-indigo-500/30 bg-indigo-500/10 text-indigo-400 hover:bg-indigo-500/20 transition-all"
            title="Scan and correct technical terms (e.g. OmniRoute, MCP Servers, Task Observer)"
          >
            {loadingGlossary ? <Sparkles className="w-4 h-4 animate-spin" /> : <Sparkles className="w-4 h-4 text-indigo-400" />}
            <span>Glossary</span>
          </button>

          <button
            type="button"
            onClick={handleOpenAiReview}
            disabled={loadingAi}
            className="flex items-center gap-1.5 px-3 py-2 rounded-xl text-xs font-medium border border-purple-500/30 bg-purple-500/10 text-purple-400 hover:bg-purple-500/20 transition-all shadow-xs"
            title={t('editor.aiReviewDesc')}
          >
            {loadingAi ? <Sparkles className="w-4 h-4 animate-spin text-purple-400" /> : <Wand2 className="w-4 h-4 text-purple-400" />}
            <span>{t('editor.aiReviewBtn')}</span>
          </button>

          {activeTab === 'edited' && (
            <div className="flex items-center gap-2">
              {isDirty && (
                <span className="hidden sm:inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-[11px] font-medium bg-amber-500/10 text-amber-400 border border-amber-500/20">
                  <span className="w-1.5 h-1.5 rounded-full bg-amber-400 animate-pulse" />
                  Unsaved changes
                </span>
              )}
              <button
                type="button"
                onClick={handleSaveEdits}
                disabled={saving}
                className={`flex items-center gap-1.5 px-4 py-2 rounded-xl text-xs font-medium text-white shadow-sm transition-all ${
                  saveSuccess
                    ? 'bg-emerald-600 hover:bg-emerald-500'
                    : isDirty
                    ? 'bg-amber-600 hover:bg-amber-500 shadow-amber-600/30'
                    : 'bg-indigo-600 hover:bg-indigo-500 shadow-indigo-600/30'
                }`}
              >
                {saving ? (
                  <Sparkles className="w-4 h-4 animate-spin" />
                ) : saveSuccess ? (
                  <Check className="w-4 h-4" />
                ) : (
                  <Save className="w-4 h-4" />
                )}
                <span>
                  {saving
                    ? t('editor.saving')
                    : saveSuccess
                    ? t('editor.saved')
                    : t('editor.save')}
                </span>
              </button>
            </div>
          )}

          {job.output_audio_path && (
            <button
              type="button"
              onClick={() => {
                const ext = job.output_audio_format || 'mp3';
                const name = `${job.original_filename.replace(/\.[^/.]+$/, '')}_audio.${ext}`;
                api.downloadJobAudio(job.id, name);
              }}
              className="flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-medium shadow-sm shadow-emerald-600/30 transition-all hover:scale-[1.02]"
              title="Download standalone extracted audio file"
            >
              <Music className="w-4 h-4" />
              <span>Download Audio ({(job.output_audio_format || 'mp3').toUpperCase()})</span>
            </button>
          )}

          <button
            type="button"
            onClick={() => setExportModalOpen(true)}
            className="flex items-center gap-1.5 px-4 py-2 rounded-xl bg-violet-600 hover:bg-violet-500 text-white text-xs font-medium shadow-sm shadow-violet-600/30 transition-all hover:scale-[1.02]"
          >
            <Download className="w-4 h-4" />
            <span>{t('export.title')}</span>
          </button>
        </div>
      </div>

      {/* Embedded Audio Player */}
      <div className={`p-4 rounded-2xl border space-y-3 ${cardBg}`}>
        <audio ref={audioRef} src={api.getMediaUrl(job.id)} preload="metadata" />

        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          {/* Controls: Play/Pause, Seek, Current Time */}
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={togglePlay}
              className="w-10 h-10 rounded-full bg-indigo-600 hover:bg-indigo-500 text-white flex items-center justify-center shadow-md shadow-indigo-600/30 transition-all hover:scale-105"
            >
              {isPlaying ? <Pause className="w-5 h-5" /> : <Play className="w-5 h-5 ms-0.5" />}
            </button>

            <span className="font-mono text-xs text-slate-300">
              {formatTime(currentTime)} / {formatTime(duration)}
            </span>

            {/* Playback Speed selector */}
            <div className="flex items-center gap-1 bg-slate-800/80 rounded-lg p-1 border border-slate-700 text-xs">
              {[0.75, 1, 1.25, 1.5, 2].map((rate) => (
                <button
                  key={rate}
                  type="button"
                  onClick={() => handleRateChange(rate)}
                  className={`px-1.5 py-0.5 rounded text-[11px] font-mono transition-colors ${
                    playbackRate === rate
                      ? 'bg-indigo-600 text-white font-bold'
                      : 'text-slate-400 hover:text-slate-200'
                  }`}
                >
                  {rate}x
                </button>
              ))}
            </div>
          </div>

          {/* Volume Control */}
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={toggleMute}
              className="p-1.5 text-slate-400 hover:text-slate-200 transition-colors"
            >
              {isMuted ? <VolumeX className="w-4 h-4" /> : <Volume2 className="w-4 h-4" />}
            </button>
            <input
              type="range"
              min="0"
              max="1"
              step="0.05"
              value={isMuted ? 0 : volume}
              onChange={(e) => handleVolumeChange(parseFloat(e.target.value))}
              className="w-20 accent-indigo-500 h-1.5 bg-slate-700 rounded-lg cursor-pointer"
            />
          </div>
        </div>

        {/* Timeline Progress Bar */}
        <div className="relative w-full">
          <input
            type="range"
            min="0"
            max={duration || 100}
            step="0.1"
            value={currentTime}
            onChange={(e) => handleSeek(parseFloat(e.target.value))}
            className="w-full accent-indigo-500 h-2 bg-slate-800 rounded-lg cursor-pointer"
          />
        </div>
      </div>

      {/* Workspace Area: Transcript Editor & Chunks List */}
      <div className="grid grid-cols-1 lg:grid-cols-4 gap-6">
        {/* Main Transcript Tabs & Text Workspace (3 cols) */}
        <div className={`p-6 rounded-2xl border lg:col-span-3 space-y-4 ${cardBg}`}>
          {/* Tabs bar and Search input */}
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 border-b border-inherit pb-3">
            {/* Version Tabs */}
            <div className="flex items-center gap-1.5 bg-slate-800/80 p-1 rounded-xl border border-slate-700/60 text-xs">
              <button
                type="button"
                onClick={() => setActiveTab('edited')}
                className={`px-3 py-1.5 rounded-lg font-medium transition-colors ${
                  activeTab === 'edited'
                    ? 'bg-indigo-600 text-white shadow-sm'
                    : 'text-slate-400 hover:text-slate-200'
                }`}
              >
                {t('editor.editedTab')}
              </button>
              <button
                type="button"
                onClick={() => setActiveTab('formatted')}
                className={`px-3 py-1.5 rounded-lg font-medium transition-colors ${
                  activeTab === 'formatted'
                    ? 'bg-indigo-600 text-white shadow-sm'
                    : 'text-slate-400 hover:text-slate-200'
                }`}
              >
                {t('editor.formattedTab')}
              </button>
              <button
                type="button"
                onClick={() => setActiveTab('raw')}
                className={`px-3 py-1.5 rounded-lg font-medium transition-colors ${
                  activeTab === 'raw'
                    ? 'bg-indigo-600 text-white shadow-sm'
                    : 'text-slate-400 hover:text-slate-200'
                }`}
              >
                {t('editor.rawTab')}
              </button>
            </div>

            {/* Search Input */}
            <div className="relative">
              <Search className="w-3.5 h-3.5 absolute start-2.5 top-1/2 -translate-y-1/2 text-slate-400" />
              <input
                type="text"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder={t('editor.search')}
                className="w-48 sm:w-60 ps-8 pe-3 py-1.5 text-xs rounded-lg border border-slate-700 bg-slate-800 text-slate-200 focus:outline-none focus:border-indigo-500"
              />
              {searchQuery && (
                <span className="absolute end-2 top-1/2 -translate-y-1/2 text-[10px] font-mono text-indigo-400">
                  {stats.searchMatches} {t('editor.matches')}
                </span>
              )}
            </div>
          </div>

          {/* Transcript Content Area: Mixed Arabic-English Rendering */}
          <div className="relative min-h-[450px]">
            {activeTab === 'edited' ? (
              <textarea
                value={editedText}
                onChange={(e) => setEditedText(e.target.value)}
                dir="auto"
                className="transcript-editor w-full min-h-[450px] p-4 rounded-xl border border-slate-700/80 bg-slate-950/60 text-slate-100 text-base focus:outline-none focus:border-indigo-500 font-sans resize-y selection:bg-indigo-600 selection:text-white"
                placeholder="Type or edit transcript here..."
              />
            ) : (
              <div
                dir="auto"
                className="transcript-content w-full min-h-[450px] p-4 rounded-xl border border-slate-800 bg-slate-950/40 text-slate-200 text-base select-text"
              >
                {activeTab === 'formatted'
                  ? transcript?.formatted_text || t('editor.emptyTranscript')
                  : transcript?.raw_text || t('editor.emptyTranscript')}
              </div>
            )}
          </div>

          {/* Transcript Footer Stats & Integrity Notice */}
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 pt-3 border-t border-inherit text-xs text-slate-400">
            <div className="flex items-center gap-3 font-mono">
              <span>{stats.words} {t('editor.words')}</span>
              <span>•</span>
              <span>{stats.chars} {t('editor.characters')}</span>
            </div>
            <p className="text-[11px] text-slate-500 italic">
              {t('editor.saveNotice')}
            </p>
          </div>
        </div>

        {/* Chunks Navigation Panel (1 col) */}
        <div className={`p-5 rounded-2xl border space-y-4 ${cardBg}`}>
          <div className="flex items-center gap-2 font-semibold text-sm text-slate-900 dark:text-white border-b border-inherit pb-2.5">
            <Clock className="w-4 h-4 text-indigo-500" />
            <span>{t('editor.playerTitle')}</span>
          </div>
          <p className="text-[11px] text-slate-400 leading-normal">
            {t('editor.seekToChunk')}
          </p>

          <div className="space-y-2 max-h-[500px] overflow-y-auto pe-1">
            {job.chunks && job.chunks.length > 0 ? (
              job.chunks.map((chunk) => {
                const isCurrent =
                  currentTime >= chunk.start_time && currentTime <= chunk.end_time;
                return (
                  <div
                    key={chunk.id}
                    onClick={() => handleChunkClick(chunk)}
                    className={`p-2.5 rounded-xl border text-xs cursor-pointer transition-all ${
                      isCurrent
                        ? 'border-indigo-500 bg-indigo-500/15 text-indigo-300 font-medium shadow-sm'
                        : 'border-slate-800 bg-slate-800/40 hover:bg-slate-800/70 text-slate-300'
                    }`}
                  >
                    <div className="flex items-center justify-between font-mono text-[11px] text-slate-400 mb-1">
                      <span className="flex items-center gap-1">
                        <Play className="w-3 h-3 text-indigo-400" />
                        #{chunk.chunk_index + 1}
                      </span>
                      <span>
                        {formatTime(chunk.start_time)} - {formatTime(chunk.end_time)}
                      </span>
                    </div>
                    <div dir="auto" className="line-clamp-2 text-start text-xs font-normal">
                      {chunk.raw_text || <span className="italic text-slate-500">Audio chunk</span>}
                    </div>
                  </div>
                );
              })
            ) : (
              <div className="text-center py-8 text-xs text-slate-500">
                No chunk timestamps available.
              </div>
            )}
          </div>
        </div>
      </div>

      {/* Export Modal Dialog */}
      {exportModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/70 backdrop-blur-xs">
          <div
            className={`w-full max-w-lg rounded-2xl border p-6 space-y-5 shadow-2xl ${cardBg}`}
          >
            <div className="flex items-center justify-between border-b border-inherit pb-3">
              <div className="flex items-center gap-2 font-bold text-base text-slate-100">
                <Download className="w-5 h-5 text-violet-400" />
                <span>{t('export.title')}</span>
              </div>
              <button
                type="button"
                onClick={() => setExportModalOpen(false)}
                className="p-1 rounded-lg hover:bg-slate-800 text-slate-400 hover:text-slate-200"
              >
                ✕
              </button>
            </div>

            {/* Export Format Options */}
            <div className="space-y-2">
              <label className="text-xs font-semibold text-slate-300 block">
                Format
              </label>
              <div className="space-y-2">
                {[
                  { id: 'docx', label: t('export.docx') },
                  { id: 'txt', label: t('export.txt') },
                  { id: 'json', label: t('export.json') },
                  { id: 'srt', label: t('export.srt') },
                  { id: 'vtt', label: t('export.vtt') },
                ].map((fmt) => (
                  <label
                    key={fmt.id}
                    className={`flex items-center gap-3 p-3 rounded-xl border text-xs cursor-pointer transition-colors ${
                      exportFormat === fmt.id
                        ? 'border-indigo-500 bg-indigo-500/10 text-indigo-300 font-semibold'
                        : 'border-slate-800 hover:bg-slate-800/50 text-slate-300'
                    }`}
                  >
                    <input
                      type="radio"
                      name="export_format"
                      value={fmt.id}
                      checked={exportFormat === fmt.id}
                      onChange={() => setExportFormat(fmt.id as ExportFormat)}
                      className="accent-indigo-500"
                    />
                    <span>{fmt.label}</span>
                  </label>
                ))}
              </div>
            </div>

            {/* Text Source (Edited vs Suggested vs Formatted vs Raw) */}
            <div className="space-y-2">
              <label className="text-xs font-semibold text-slate-300 block">
                {t('export.source')}
              </label>
              <div className="grid grid-cols-4 gap-2">
                {(['edited', 'suggested', 'formatted', 'raw'] as const).map((src) => (
                  <button
                    key={src}
                    type="button"
                    onClick={() => setExportSource(src)}
                    className={`p-2 rounded-lg border text-xs font-medium capitalize transition-colors ${
                      exportSource === src
                        ? 'border-indigo-500 bg-indigo-500/15 text-indigo-300'
                        : 'border-slate-800 bg-slate-800/40 text-slate-400 hover:text-slate-200'
                    }`}
                  >
                    {src}
                  </button>
                ))}
              </div>
            </div>

            {/* Modal Actions */}
            <div className="flex justify-end gap-3 pt-3 border-t border-inherit">
              <button
                type="button"
                onClick={() => setExportModalOpen(false)}
                className="px-4 py-2 rounded-xl text-xs font-medium text-slate-400 hover:text-slate-200"
              >
                {t('common.cancel')}
              </button>
              <button
                type="button"
                onClick={handleDownloadExport}
                disabled={exporting}
                className="flex items-center gap-2 px-5 py-2.5 rounded-xl bg-violet-600 hover:bg-violet-500 text-white text-xs font-medium shadow-md shadow-violet-600/30 transition-all hover:scale-105"
              >
                {exporting ? (
                  <Sparkles className="w-4 h-4 animate-spin" />
                ) : (
                  <Download className="w-4 h-4" />
                )}
                <span>{exporting ? t('export.downloading') : t('export.btn')}</span>
              </button>
            </div>
          </div>
        </div>
      )}
      {/* Technical Glossary Modal Dialog (Prompt 4.6) */}
      {glossaryModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/70 backdrop-blur-xs">
          <div className={`w-full max-w-lg rounded-2xl border p-6 space-y-5 shadow-2xl ${cardBg}`}>
            <div className="flex items-center justify-between border-b border-inherit pb-3">
              <div className="flex items-center gap-2 font-bold text-base text-slate-100">
                <Sparkles className="w-5 h-5 text-indigo-400" />
                <span>Technical Glossary Corrections</span>
              </div>
              <button
                type="button"
                onClick={() => setGlossaryModalOpen(false)}
                className="text-slate-400 hover:text-slate-200"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <p className="text-xs text-slate-400">
              Conservative term correction for code-switching speech. Raw transcript is preserved; confirmed corrections will update your edited transcript.
            </p>

            <div className="space-y-2 max-h-60 overflow-y-auto pe-1">
              {glossarySuggestions.length > 0 ? (
                glossarySuggestions.map((s, idx) => {
                  const isChecked = selectedSuggestions.has(idx);
                  return (
                    <label
                      key={idx}
                      className={`flex items-center justify-between p-3 rounded-xl border text-xs cursor-pointer transition-colors ${
                        isChecked
                          ? 'border-indigo-500/50 bg-indigo-500/10 text-slate-200'
                          : 'border-slate-800 bg-slate-800/30 text-slate-400'
                      }`}
                    >
                      <div className="flex items-center gap-3">
                        <input
                          type="checkbox"
                          checked={isChecked}
                          onChange={(e) => {
                            const next = new Set(selectedSuggestions);
                            if (e.target.checked) next.add(idx);
                            else next.delete(idx);
                            setSelectedSuggestions(next);
                          }}
                          className="rounded border-slate-700 text-indigo-600 focus:ring-indigo-500 bg-slate-800"
                        />
                        <div>
                          <span className="line-through text-rose-400 font-mono text-[11px] me-2">
                            {s.original}
                          </span>
                          <span className="text-emerald-400 font-semibold font-mono text-xs">
                            â†’ {s.canonical}
                          </span>
                        </div>
                      </div>
                      <span className="text-[10px] uppercase font-mono px-2 py-0.5 rounded bg-slate-800 text-slate-400">
                        {s.category}
                      </span>
                    </label>
                  );
                })
              ) : (
                <div className="text-center py-6 text-xs text-slate-500">
                  No technical terminology suggestions found in current transcript.
                </div>
              )}
            </div>

            <div className="flex justify-end gap-3 pt-3 border-t border-inherit">
              <button
                type="button"
                onClick={() => setGlossaryModalOpen(false)}
                className="px-4 py-2 rounded-xl text-xs font-medium text-slate-400 hover:text-slate-200"
              >
                {t('common.cancel')}
              </button>
              <button
                type="button"
                onClick={handleApplyGlossary}
                disabled={glossarySuggestions.length === 0 || selectedSuggestions.size === 0}
                className="flex items-center gap-2 px-5 py-2.5 rounded-xl bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 text-white text-xs font-medium shadow-md shadow-indigo-600/30 transition-all hover:scale-105"
              >
                <Check className="w-4 h-4" />
                <span>Apply Selected ({selectedSuggestions.size})</span>
              </button>
            </div>
          </div>
        </div>
      )}

      {/* AI Transcript Review Modal Dialog (Prompt 5.0) */}
      {aiModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/75 backdrop-blur-xs">
          <div className={`w-full max-w-4xl max-h-[90vh] flex flex-col rounded-2xl border p-6 space-y-4 shadow-2xl ${cardBg}`}>
            {/* Header */}
            <div className="flex items-center justify-between border-b border-inherit pb-3">
              <div className="flex items-center gap-3">
                <div className="w-9 h-9 rounded-xl bg-purple-500/20 border border-purple-500/30 flex items-center justify-center text-purple-400">
                  <Wand2 className="w-5 h-5" />
                </div>
                <div>
                  <h3 className="font-bold text-base text-slate-100 flex items-center gap-2">
                    {t('editor.aiReviewTitle')}
                    {aiRun && (
                      <span className="text-[10px] font-mono px-2 py-0.5 rounded bg-purple-500/20 text-purple-300 border border-purple-500/30">
                        {aiRun.provider}: {aiRun.model_name}
                      </span>
                    )}
                  </h3>
                  <p className="text-xs text-slate-400">
                    {t('editor.aiReviewDesc')}
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setAiModalOpen(false)}
                className="text-slate-400 hover:text-slate-200 p-1.5 rounded-lg hover:bg-slate-800 transition-colors"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            {/* Run Metrics & Global Actions */}
            <div className="flex items-center justify-between flex-wrap gap-2 p-3 rounded-xl bg-slate-900/40 border border-slate-800/80 text-xs">
              <div className="flex items-center gap-4 text-slate-300">
                <span>المقترحات: <strong>{aiSuggestions.length}</strong></span>
                <span className="text-emerald-400">مقبول: <strong>{aiSuggestions.filter((s) => s.status === 'accepted').length}</strong></span>
                <span className="text-rose-400">مرفوض: <strong>{aiSuggestions.filter((s) => s.status === 'rejected').length}</strong></span>
                <span className="text-amber-400">قيد المراجعة: <strong>{aiSuggestions.filter((s) => s.status === 'pending').length}</strong></span>
              </div>

              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => handleAcceptAllAiSuggestions(false)}
                  className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-emerald-600/20 text-emerald-300 border border-emerald-500/30 hover:bg-emerald-600/30 text-xs font-medium transition-all"
                >
                  <CheckCheck className="w-3.5 h-3.5" />
                  <span>{t('editor.acceptAll')}</span>
                </button>
                <button
                  type="button"
                  onClick={() => handleAcceptAllAiSuggestions(true)}
                  className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-indigo-600/20 text-indigo-300 border border-indigo-500/30 hover:bg-indigo-600/30 text-xs font-medium transition-all"
                  title="قبول التعديلات الآمنة فقط واستثناء المقاطع المشبوهة"
                >
                  <span>قبول الآمن فقط</span>
                </button>
                <button
                  type="button"
                  onClick={handleRevertAiRun}
                  disabled={revertingAi}
                  className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-rose-600/20 text-rose-300 border border-rose-500/30 hover:bg-rose-600/30 text-xs font-medium transition-all"
                  title="استرجاع النص الأصلي دون أي تعديلات"
                >
                  <RotateCcw className={`w-3.5 h-3.5 ${revertingAi ? 'animate-spin' : ''}`} />
                  <span>{t('editor.revertOriginal')}</span>
                </button>
                <button
                  type="button"
                  onClick={handleRerunAiCorrection}
                  disabled={loadingAi}
                  className="px-2.5 py-1.5 rounded-lg bg-slate-800 text-slate-300 hover:bg-slate-700 text-xs transition-colors"
                >
                  إعادة الفحص
                </button>
              </div>
            </div>

            {/* Filter Tabs */}
            <div className="flex items-center justify-between flex-wrap gap-2 text-xs border-b border-inherit pb-2">
              <div className="flex items-center gap-1.5 flex-wrap">
                <span className="text-slate-400 me-1">التصنيف:</span>
                {[
                  { id: 'all', label: 'الكل' },
                  { id: 'cybersecurity', label: 'أمن سيبراني' },
                  { id: 'code_switching', label: 'إنجليزي/عربي' },
                  { id: 'dialect', label: 'لهجة مصرية' },
                  { id: 'spelling', label: 'إملاء' },
                  { id: 'hallucination_suspicious', label: 'مشبوه في صمت' },
                ].map((cat) => (
                  <button
                    key={cat.id}
                    type="button"
                    onClick={() => setAiFilterCategory(cat.id)}
                    className={`px-2.5 py-1 rounded-lg transition-colors ${
                      aiFilterCategory === cat.id
                        ? 'bg-purple-600 text-white font-medium'
                        : 'bg-slate-800/60 text-slate-400 hover:text-slate-200'
                    }`}
                  >
                    {cat.label}
                  </button>
                ))}
              </div>

              <div className="flex items-center gap-1.5">
                <span className="text-slate-400 me-1">الدقة:</span>
                {[
                  { id: 'all', label: 'الكل' },
                  { id: 'High', label: 'عالي (High)' },
                  { id: 'Medium', label: 'متوسط (Medium)' },
                  { id: 'Low', label: 'منخفض (Low)' },
                ].map((conf) => (
                  <button
                    key={conf.id}
                    type="button"
                    onClick={() => setAiFilterConfidence(conf.id)}
                    className={`px-2 py-0.5 rounded text-[11px] transition-colors ${
                      aiFilterConfidence === conf.id
                        ? 'bg-slate-700 text-white font-medium'
                        : 'bg-slate-800/40 text-slate-400 hover:text-slate-200'
                    }`}
                  >
                    {conf.label}
                  </button>
                ))}
              </div>
            </div>

            {/* Suggestions List */}
            <div className="flex-1 overflow-y-auto space-y-2.5 pe-1 max-h-[50vh]">
              {filteredAiSuggestions.length > 0 ? (
                filteredAiSuggestions.map((s) => (
                  <div
                    key={s.id}
                    className={`p-3.5 rounded-xl border transition-all ${
                      s.status === 'accepted'
                        ? 'border-emerald-500/40 bg-emerald-500/5'
                        : s.status === 'rejected'
                        ? 'border-rose-500/20 bg-rose-500/5 opacity-60'
                        : s.requires_audio_review
                        ? 'border-amber-500/40 bg-amber-500/5'
                        : 'border-slate-800/80 bg-slate-800/30'
                    }`}
                  >
                    <div className="flex items-start justify-between gap-3">
                      <div className="space-y-1.5 flex-1">
                        {/* Word diff */}
                        <div className="flex items-center gap-2 flex-wrap text-sm">
                          <span className="line-through text-rose-400 font-mono text-xs px-1.5 py-0.5 rounded bg-rose-500/10">
                            {s.original_text}
                          </span>
                          <span className="text-slate-500">→</span>
                          <span className="text-emerald-400 font-bold font-mono text-sm px-2 py-0.5 rounded bg-emerald-500/10">
                            {s.suggested_text}
                          </span>
                        </div>

                        {/* Explanation */}
                        <p className="text-xs text-slate-300">
                          {s.explanation}
                        </p>

                        {/* Badges */}
                        <div className="flex items-center gap-2 flex-wrap text-[10px]">
                          <span className="px-2 py-0.5 rounded uppercase font-mono bg-slate-800 text-slate-400">
                            {s.category}
                          </span>
                          <span
                            className={`px-2 py-0.5 rounded font-medium ${
                              s.confidence === 'High'
                                ? 'bg-emerald-500/10 text-emerald-400 border border-emerald-500/20'
                                : s.confidence === 'Medium'
                                ? 'bg-amber-500/10 text-amber-400 border border-amber-500/20'
                                : 'bg-rose-500/10 text-rose-400 border border-rose-500/20'
                            }`}
                          >
                            ثقة: {s.confidence}
                          </span>
                          {s.requires_audio_review && (
                            <span className="px-2 py-0.5 rounded bg-amber-500/20 text-amber-300 border border-amber-500/30 flex items-center gap-1">
                              <AlertCircle className="w-3 h-3" />
                              يتطلب مراجعة صوتية
                            </span>
                          )}
                          {s.audio_start_time != null && (
                            <span className="font-mono text-slate-400">
                              ⏱ {s.audio_start_time.toFixed(1)}s
                            </span>
                          )}
                        </div>
                      </div>

                      {/* Controls per suggestion */}
                      <div className="flex items-center gap-1.5 shrink-0">
                        {s.audio_start_time != null && (
                          <button
                            type="button"
                            onClick={() => handlePlaySuggestionAudio(s.audio_start_time)}
                            className="p-1.5 rounded-lg bg-slate-800 text-indigo-400 hover:bg-slate-700 transition-colors"
                            title={t('editor.playAudio')}
                          >
                            <Play className="w-4 h-4" />
                          </button>
                        )}
                        <button
                          type="button"
                          onClick={() => handleAcceptSuggestion(s.id)}
                          className={`flex items-center gap-1 px-2.5 py-1.5 rounded-lg text-xs font-medium transition-all ${
                            s.status === 'accepted'
                              ? 'bg-emerald-600 text-white'
                              : 'bg-emerald-600/20 text-emerald-300 hover:bg-emerald-600/30 border border-emerald-500/30'
                          }`}
                        >
                          <Check className="w-3.5 h-3.5" />
                          <span>{t('editor.accept')}</span>
                        </button>
                        <button
                          type="button"
                          onClick={() => handleRejectSuggestion(s.id)}
                          className={`flex items-center gap-1 px-2.5 py-1.5 rounded-lg text-xs font-medium transition-all ${
                            s.status === 'rejected'
                              ? 'bg-rose-600 text-white'
                              : 'bg-rose-600/20 text-rose-300 hover:bg-rose-600/30 border border-rose-500/30'
                          }`}
                        >
                          <X className="w-3.5 h-3.5" />
                          <span>{t('editor.reject')}</span>
                        </button>
                      </div>
                    </div>
                  </div>
                ))
              ) : (
                <div className="text-center py-12 text-xs text-slate-500">
                  {t('editor.noSuggestions')}
                </div>
              )}
            </div>

            {/* Footer */}
            <div className="flex justify-end pt-3 border-t border-inherit">
              <button
                type="button"
                onClick={() => setAiModalOpen(false)}
                className="px-5 py-2 rounded-xl text-xs font-medium bg-slate-800 text-slate-300 hover:bg-slate-700 transition-colors"
              >
                {t('common.cancel')}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
