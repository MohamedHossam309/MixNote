import React, { useEffect, useState, useCallback } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import {
  Layers,
  CheckCircle2,
  AlertOctagon,
  XCircle,
  PlayCircle,
  Trash2,
  FileText,
  Radio,
  RefreshCw,
  Sparkles,
  Pause,
  Music,
} from 'lucide-react';
import { useTheme } from '../context/ThemeContext';
import { api } from '../api/client';
import { useJobProgress } from '../hooks/useJobProgress';
import type { TranscriptionJobSummary } from '../api/types';

export const ProcessingQueue: React.FC = () => {
  const { t, i18n } = useTranslation();
  const { theme } = useTheme();
  const [searchParams] = useSearchParams();
  const highlightId = searchParams.get('highlight');

  const [jobs, setJobs] = useState<TranscriptionJobSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [activeJobId, setActiveJobId] = useState<string | null>(highlightId);

  // Hook for real-time WebSocket progress on highlighted/primary active job
  const { progress, connectionMode, refreshJob } = useJobProgress(activeJobId);

  const fetchJobs = useCallback(async () => {
    try {
      const data = await api.listTranscriptions(1, 50);
      setJobs(data.items);

      // If no active job explicitly selected, pick first in-progress job
      if (!activeJobId) {
        const inProgress = data.items.find(
          (j) =>
            j.status !== 'completed' &&
            j.status !== 'failed' &&
            j.status !== 'cancelled'
        );
        if (inProgress) {
          setActiveJobId(inProgress.id);
        } else if (data.items.length > 0) {
          setActiveJobId(data.items[0].id);
        }
      }
    } catch (e) {
      console.error('Failed to load queue:', e);
    } finally {
      setLoading(false);
    }
  }, [activeJobId]);

  useEffect(() => {
    fetchJobs();
    const interval = setInterval(fetchJobs, 4000);
    return () => clearInterval(interval);
  }, [fetchJobs]);

  // Update local job state when real-time progress event arrives
  useEffect(() => {
    if (progress) {
      setJobs((prev) =>
        prev.map((j) => {
          if (j.id === progress.job_id) {
            return {
              ...j,
              status: progress.status,
              current_stage: progress.current_stage,
              progress_percentage: progress.progress_percentage,
              total_chunks: progress.total_chunks,
              completed_chunks: progress.completed_chunks,
              error_message: progress.error_message,
            };
          }
          return j;
        })
      );
    }
  }, [progress]);

  const handleCancel = async (jobId: string) => {
    try {
      await api.cancelTranscriptionJob(jobId);
      await fetchJobs();
      await refreshJob();
    } catch (e) {
      console.error('Cancel failed:', e);
    }
  };

  const handleResume = async (jobId: string) => {
    try {
      await api.resumeTranscriptionJob(jobId);
      setActiveJobId(jobId);
      await fetchJobs();
      await refreshJob();
    } catch (e) {
      console.error('Resume failed:', e);
    }
  };

  const handlePause = async (jobId: string) => {
    try {
      await api.pauseTranscriptionJob(jobId);
      await fetchJobs();
      await refreshJob();
    } catch (e) {
      console.error('Pause failed:', e);
    }
  };

  const handleDelete = async (jobId: string) => {
    if (!window.confirm(t('history.confirmDelete'))) return;
    try {
      await api.deleteTranscriptionJob(jobId);
      if (activeJobId === jobId) setActiveJobId(null);
      await fetchJobs();
    } catch (e) {
      console.error('Delete failed:', e);
    }
  };

  const getStageLabel = (stage: string) => {
    const key = `queue.stages.${stage}`;
    return i18n.exists(key) ? t(key) : stage.replace('_', ' ');
  };

  const cardBg =
    theme === 'dark'
      ? 'bg-slate-900 border-slate-800'
      : 'bg-white border-slate-200 shadow-sm';

  return (
    <div className="max-w-6xl mx-auto space-y-6">
      {/* Header and Connection Mode */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900 dark:text-white flex items-center gap-2">
            <Layers className="w-6 h-6 text-indigo-500" />
            <span>{t('queue.title')}</span>
          </h1>
          <p className="text-sm text-slate-500 dark:text-slate-400 mt-1">
            {t('queue.subtitle')}
          </p>
        </div>

        <div className="flex items-center gap-3">
          {/* Live WebSocket indicator */}
          <div
            className={`flex items-center gap-2 px-3 py-1.5 rounded-full text-xs font-medium border ${
              connectionMode === 'websocket'
                ? 'bg-emerald-500/10 text-emerald-400 border-emerald-500/20'
                : connectionMode === 'polling'
                ? 'bg-amber-500/10 text-amber-400 border-amber-500/20'
                : 'bg-slate-700/50 text-slate-400 border-slate-700'
            }`}
          >
            <Radio
              className={`w-3.5 h-3.5 ${
                connectionMode === 'websocket' ? 'animate-pulse text-emerald-400' : ''
              }`}
            />
            <span>
              {connectionMode === 'websocket'
                ? t('queue.wsConnected')
                : connectionMode === 'polling'
                ? t('queue.wsPolling')
                : 'Disconnected'}
            </span>
          </div>

          <button
            onClick={() => fetchJobs()}
            className={`p-2 rounded-xl border text-slate-400 hover:text-slate-200 transition-colors ${
              theme === 'dark' ? 'border-slate-800 hover:bg-slate-800' : 'border-slate-200 hover:bg-slate-100'
            }`}
            title="Refresh Queue"
          >
            <RefreshCw className={`w-4 h-4 ${loading ? 'animate-spin' : ''}`} />
          </button>
        </div>
      </div>

      {/* Jobs List */}
      {jobs.length === 0 ? (
        <div className={`p-12 text-center rounded-2xl border space-y-4 ${cardBg}`}>
          <div className="w-16 h-16 rounded-2xl bg-indigo-500/10 text-indigo-400 flex items-center justify-center mx-auto">
            <Layers className="w-8 h-8" />
          </div>
          <p className="text-base font-semibold text-slate-300">{t('queue.empty')}</p>
          <Link
            to="/upload"
            className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-white text-sm font-medium transition-colors"
          >
            <span>{t('dashboard.newAction')}</span>
          </Link>
        </div>
      ) : (
        <div className="space-y-4">
          {jobs.map((job) => {
            const isHighlighted = job.id === activeJobId;
            const isInProgress =
              job.status !== 'completed' &&
              job.status !== 'failed' &&
              job.status !== 'cancelled';

            return (
              <div
                key={job.id}
                onClick={() => setActiveJobId(job.id)}
                className={`p-5 rounded-2xl border transition-all cursor-pointer ${cardBg} ${
                  isHighlighted ? 'ring-2 ring-indigo-500/50' : 'hover:border-slate-700'
                }`}
              >
                <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
                  {/* Job info */}
                  <div className="space-y-2 min-w-0">
                    <div className="flex items-center gap-2 flex-wrap">
                      <span className="font-bold text-base text-slate-100 truncate max-w-lg">
                        {job.original_filename}
                      </span>

                      {/* Status Badge */}
                      <span
                        className={`inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-semibold ${
                          job.status === 'completed'
                            ? 'bg-emerald-500/10 text-emerald-400 border border-emerald-500/20'
                            : job.status === 'paused'
                            ? 'bg-amber-500/10 text-amber-400 border border-amber-500/20'
                            : job.status === 'failed' || job.status === 'cancelled'
                            ? 'bg-rose-500/10 text-rose-400 border border-rose-500/20'
                            : 'bg-indigo-500/10 text-indigo-400 border border-indigo-500/20'
                        }`}
                      >
                        {job.status === 'completed' && <CheckCircle2 className="w-3.5 h-3.5" />}
                        {job.status === 'paused' && <Pause className="w-3.5 h-3.5" />}
                        {job.status === 'failed' && <AlertOctagon className="w-3.5 h-3.5" />}
                        {job.status === 'cancelled' && <XCircle className="w-3.5 h-3.5" />}
                        {isInProgress && job.status !== 'paused' && <Sparkles className="w-3.5 h-3.5 animate-spin" />}
                        <span>{job.status.toUpperCase()}</span>
                      </span>

                      {/* Mode Badge */}
                      {job.processing_mode && (
                        <span className="px-2 py-0.5 rounded text-[10px] font-mono font-medium bg-slate-800 border border-slate-700 text-slate-300">
                          {job.processing_mode === 'audio_only'
                            ? 'Audio Only'
                            : job.processing_mode === 'audio_and_transcript'
                            ? 'Audio + Text'
                            : 'Text Only'}
                        </span>
                      )}

                      {isHighlighted && (
                        <span className="px-2 py-0.5 rounded text-[10px] font-mono bg-indigo-500/20 text-indigo-300">
                          Live Monitor
                        </span>
                      )}
                    </div>

                    {/* Metadata tags */}
                    <div className="flex items-center gap-4 text-xs text-slate-400 font-mono flex-wrap">
                      <span>Engine: {job.selected_engine}</span>
                      <span>•</span>
                      <span>Device: {job.selected_device}</span>
                      <span>•</span>
                      <span>Mode: {job.selected_mode}</span>
                      {job.output_audio_format && (
                        <>
                          <span>•</span>
                          <span className="text-emerald-400 uppercase">Audio: {job.output_audio_format}</span>
                        </>
                      )}
                      {job.duration_seconds && (
                        <>
                          <span>•</span>
                          <span>{job.duration_seconds.toFixed(1)}s</span>
                        </>
                      )}
                    </div>
                  </div>

                  {/* Actions buttons */}
                  <div className="flex items-center gap-2 shrink-0 flex-wrap">
                    {/* Open Transcript */}
                    {job.status === 'completed' && job.processing_mode !== 'audio_only' && (
                      <Link
                        to={`/transcript/${job.id}`}
                        onClick={(e) => e.stopPropagation()}
                        className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-medium shadow-sm transition-colors"
                      >
                        <FileText className="w-3.5 h-3.5" />
                        <span>{t('queue.openTranscript')}</span>
                      </Link>
                    )}

                    {/* Download Audio Deliverable */}
                    {job.output_audio_path && (
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          const ext = job.output_audio_format || 'mp3';
                          const name = `${job.original_filename.replace(/\.[^/.]+$/, '')}_audio.${ext}`;
                          api.downloadJobAudio(job.id, name);
                        }}
                        className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-emerald-500/10 hover:bg-emerald-500/20 text-emerald-400 text-xs font-medium border border-emerald-500/20 transition-colors"
                        title="Download extracted audio deliverable"
                      >
                        <Music className="w-3.5 h-3.5" />
                        <span>Audio ({(job.output_audio_format || 'mp3').toUpperCase()})</span>
                      </button>
                    )}

                    {/* Pause button if running */}
                    {isInProgress && job.status !== 'paused' && (
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          handlePause(job.id);
                        }}
                        className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-amber-500/10 hover:bg-amber-500/20 text-amber-400 text-xs font-medium border border-amber-500/20 transition-colors"
                        title="Safe pause at next chunk boundary"
                      >
                        <Pause className="w-3.5 h-3.5" />
                        <span>Pause</span>
                      </button>
                    )}

                    {/* Resume button if paused, cancelled, or failed */}
                    {(job.status === 'paused' || job.status === 'cancelled' || job.status === 'failed') && (
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          handleResume(job.id);
                        }}
                        className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-indigo-500/10 hover:bg-indigo-500/20 text-indigo-400 text-xs font-medium border border-indigo-500/20 transition-colors"
                      >
                        <PlayCircle className="w-3.5 h-3.5" />
                        <span>{t('queue.resume')}</span>
                      </button>
                    )}

                    {/* Cancel button if running */}
                    {isInProgress && (
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          handleCancel(job.id);
                        }}
                        className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-rose-500/10 hover:bg-rose-500/20 text-rose-400 text-xs font-medium border border-rose-500/20 transition-colors"
                      >
                        <XCircle className="w-3.5 h-3.5" />
                        <span>{t('queue.cancel')}</span>
                      </button>
                    )}

                    {/* Delete button */}
                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation();
                        handleDelete(job.id);
                      }}
                      className="p-1.5 rounded-lg hover:bg-slate-800 text-slate-500 hover:text-rose-400 transition-colors"
                      title={t('queue.delete')}
                    >
                      <Trash2 className="w-4 h-4" />
                    </button>
                  </div>
                </div>

                {/* Progress bar and Stage info */}
                <div className="mt-4 pt-4 border-t border-inherit space-y-2">
                  <div className="flex items-center justify-between text-xs">
                    <span className="text-slate-300 font-medium flex items-center gap-2">
                      <span className="text-slate-500">{t('queue.stage')}:</span>
                      <span className="text-indigo-400 font-semibold">{getStageLabel(job.current_stage)}</span>
                    </span>

                    <span className="font-mono text-slate-400 flex items-center gap-3">
                      {job.total_chunks > 0 && (
                        <span>
                          {t('queue.chunks')}: {job.completed_chunks}/{job.total_chunks}
                        </span>
                      )}
                      <span className="font-bold text-slate-200">
                        {Math.round(job.progress_percentage)}%
                      </span>
                    </span>
                  </div>

                  <div className="w-full bg-slate-800 h-2 rounded-full overflow-hidden">
                    <div
                      className={`h-full rounded-full transition-all duration-300 ${
                        job.status === 'completed'
                          ? 'bg-emerald-500'
                          : job.status === 'failed' || job.status === 'cancelled'
                          ? 'bg-rose-500'
                          : 'bg-gradient-to-r from-indigo-500 to-violet-500'
                      }`}
                      style={{ width: `${Math.min(100, Math.max(0, job.progress_percentage))}%` }}
                    />
                  </div>

                  {job.error_message && (
                    <div className="p-2.5 rounded-lg bg-rose-500/10 border border-rose-500/20 text-rose-400 text-xs mt-2 font-mono">
                      Error: {job.error_message}
                    </div>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
};
