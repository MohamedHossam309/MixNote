import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import {
  UploadCloud,
  CheckCircle2,
  Clock,
  AlertOctagon,
  Cpu,
  Activity,
  HardDrive,
  Sparkles,
  ArrowRight,
  ArrowLeft,
  ChevronRight,
  ChevronLeft,
  RefreshCw,
  Layers,
} from 'lucide-react';
import { useTheme } from '../context/ThemeContext';
import { api } from '../api/client';
import type {
  EngineCapability,
  ModelStatus,
  SystemSummary,
  TranscriptionJobSummary,
} from '../api/types';

export const Dashboard: React.FC = () => {
  const { t, i18n } = useTranslation();
  const { theme } = useTheme();
  const isRtl = i18n.language === 'ar';

  const [loading, setLoading] = useState(true);
  const [systemInfo, setSystemInfo] = useState<SystemSummary | null>(null);
  const [modelStatus, setModelStatus] = useState<ModelStatus | null>(null);
  const [engines, setEngines] = useState<EngineCapability[]>([]);
  const [recentJobs, setRecentJobs] = useState<TranscriptionJobSummary[]>([]);
  const [jobStats, setJobStats] = useState({
    active: 0,
    completed: 0,
    failed: 0,
    total: 0,
  });

  const loadDashboardData = async () => {
    setLoading(true);
    try {
      const [sys, modStatus, engList, jobs] = await Promise.all([
        api.getSystemInfo().catch(() => null),
        api.getModelStatus().catch(() => null),
        api.getEngines().catch(() => []),
        api.listTranscriptions(1, 10).catch(() => ({ items: [], total: 0 })),
      ]);

      setSystemInfo(sys);
      setModelStatus(modStatus);
      setEngines(engList);
      setRecentJobs(jobs.items);

      let active = 0;
      let completed = 0;
      let failed = 0;

      jobs.items.forEach((j) => {
        if (j.status === 'completed') completed++;
        else if (j.status === 'failed' || j.status === 'cancelled') failed++;
        else active++;
      });

      setJobStats({
        active,
        completed,
        failed,
        total: jobs.total,
      });
    } catch (e) {
      console.error('Failed to load dashboard:', e);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadDashboardData();
  }, []);

  const cardBg =
    theme === 'dark'
      ? 'bg-slate-900 border-slate-800'
      : 'bg-white border-slate-200 shadow-sm';

  return (
    <div className="max-w-7xl mx-auto space-y-6">
      {/* Welcome Banner */}
      <div
        className={`relative overflow-hidden rounded-2xl border p-6 md:p-8 ${
          theme === 'dark'
            ? 'bg-gradient-to-r from-slate-900 via-indigo-950/40 to-slate-900 border-slate-800'
            : 'bg-gradient-to-r from-indigo-50/80 via-white to-slate-50 border-slate-200 shadow-sm'
        }`}
      >
        <div className="relative z-10 max-w-3xl space-y-3">
          <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full text-xs font-semibold bg-indigo-500/10 text-indigo-400 border border-indigo-500/20">
            <Sparkles className="w-3.5 h-3.5" />
            <span>MixNote Studio v1.0 • Local-First Architecture</span>
          </div>
          <h1 className="text-2xl md:text-3xl font-bold tracking-tight text-slate-900 dark:text-white">
            {t('dashboard.welcome')}
          </h1>
          <p className="text-sm md:text-base text-slate-600 dark:text-slate-300 leading-relaxed">
            {t('dashboard.description')}
          </p>

          <div className="pt-2 flex flex-wrap items-center gap-3">
            <Link
              to="/upload"
              className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-white font-medium text-sm shadow-md shadow-indigo-600/30 transition-all hover:scale-[1.02]"
            >
              <UploadCloud className="w-4 h-4" />
              <span>{t('dashboard.newAction')}</span>
              {isRtl ? <ArrowLeft className="w-4 h-4" /> : <ArrowRight className="w-4 h-4" />}
            </Link>

            <Link
              to="/queue"
              className={`inline-flex items-center gap-2 px-4 py-2.5 rounded-xl border text-sm font-medium transition-colors ${
                theme === 'dark'
                  ? 'border-slate-700 bg-slate-800/60 hover:bg-slate-800 text-slate-200'
                  : 'border-slate-300 bg-white hover:bg-slate-50 text-slate-700'
              }`}
            >
              <Layers className="w-4 h-4 text-indigo-400" />
              <span>{t('nav.queue')}</span>
            </Link>

            <button
              onClick={loadDashboardData}
              disabled={loading}
              className={`p-2.5 rounded-xl border transition-colors ${
                theme === 'dark'
                  ? 'border-slate-800 hover:bg-slate-800 text-slate-400'
                  : 'border-slate-200 hover:bg-slate-100 text-slate-600'
              }`}
              title="Refresh Dashboard"
            >
              <RefreshCw className={`w-4 h-4 ${loading ? 'animate-spin' : ''}`} />
            </button>
          </div>
        </div>
      </div>

      {/* Stats Cards Grid */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        {/* Active Jobs */}
        <div className={`p-5 rounded-xl border flex items-center justify-between ${cardBg}`}>
          <div className="space-y-1">
            <span className="text-xs font-medium text-slate-500 dark:text-slate-400">
              {t('dashboard.activeJobs')}
            </span>
            <div className="text-2xl font-bold font-mono-numbers text-amber-500">
              {jobStats.active}
            </div>
          </div>
          <div className="w-12 h-12 rounded-xl bg-amber-500/10 border border-amber-500/20 flex items-center justify-center text-amber-500">
            <Clock className="w-6 h-6" />
          </div>
        </div>

        {/* Completed Jobs */}
        <div className={`p-5 rounded-xl border flex items-center justify-between ${cardBg}`}>
          <div className="space-y-1">
            <span className="text-xs font-medium text-slate-500 dark:text-slate-400">
              {t('dashboard.completedJobs')}
            </span>
            <div className="text-2xl font-bold font-mono-numbers text-emerald-500">
              {jobStats.completed}
            </div>
          </div>
          <div className="w-12 h-12 rounded-xl bg-emerald-500/10 border border-emerald-500/20 flex items-center justify-center text-emerald-500">
            <CheckCircle2 className="w-6 h-6" />
          </div>
        </div>

        {/* Failed Jobs */}
        <div className={`p-5 rounded-xl border flex items-center justify-between ${cardBg}`}>
          <div className="space-y-1">
            <span className="text-xs font-medium text-slate-500 dark:text-slate-400">
              {t('dashboard.failedJobs')}
            </span>
            <div className="text-2xl font-bold font-mono-numbers text-rose-500">
              {jobStats.failed}
            </div>
          </div>
          <div className="w-12 h-12 rounded-xl bg-rose-500/10 border border-rose-500/20 flex items-center justify-center text-rose-500">
            <AlertOctagon className="w-6 h-6" />
          </div>
        </div>

        {/* Total Jobs */}
        <div className={`p-5 rounded-xl border flex items-center justify-between ${cardBg}`}>
          <div className="space-y-1">
            <span className="text-xs font-medium text-slate-500 dark:text-slate-400">
              {t('dashboard.totalJobs')}
            </span>
            <div className="text-2xl font-bold font-mono-numbers text-slate-900 dark:text-white">
              {jobStats.total}
            </div>
          </div>
          <div className="w-12 h-12 rounded-xl bg-indigo-500/10 border border-indigo-500/20 flex items-center justify-center text-indigo-500">
            <Layers className="w-6 h-6" />
          </div>
        </div>
      </div>

      {/* System Hardware and ASR Engine Details */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        {/* Hardware Status Panel */}
        <div className={`p-6 rounded-xl border lg:col-span-2 space-y-5 ${cardBg}`}>
          <div className="flex items-center justify-between border-b border-inherit pb-3">
            <div className="flex items-center gap-2 font-semibold text-base text-slate-900 dark:text-white">
              <Cpu className="w-5 h-5 text-indigo-500" />
              <span>{t('dashboard.systemStatus')}</span>
            </div>
            <span className="text-xs text-slate-500 font-mono">
              {systemInfo?.platform?.system} {systemInfo?.platform?.release} ({systemInfo?.platform?.machine})
            </span>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            {/* GPU Card & VRAM */}
            <div className="p-4 rounded-lg bg-slate-800/40 dark:bg-slate-800/50 border border-slate-700/50 space-y-2">
              <div className="flex items-center justify-between text-xs text-slate-400">
                <span className="font-medium flex items-center gap-1.5">
                  <Activity className="w-4 h-4 text-emerald-400" />
                  {t('dashboard.gpuStatus')}
                </span>
                <span className="font-mono text-emerald-400">
                  {systemInfo?.gpu?.available ? 'Available' : 'CPU Only'}
                </span>
              </div>
              <div className="text-sm font-semibold truncate text-slate-200">
                {systemInfo?.gpu?.name || 'Integrated / Host Processor'}
              </div>
              {systemInfo?.gpu?.available && (
                <div className="text-xs text-slate-400 flex justify-between pt-1 border-t border-slate-700/50 font-mono">
                  <span>{t('dashboard.free')}: {Math.round(systemInfo.gpu.vram_free_mb || 0)} MB</span>
                  <span>{t('dashboard.total')}: {Math.round(systemInfo.gpu.vram_total_mb || 0)} MB</span>
                </div>
              )}
            </div>

            {/* RAM Memory */}
            <div className="p-4 rounded-lg bg-slate-800/40 dark:bg-slate-800/50 border border-slate-700/50 space-y-2">
              <div className="flex items-center justify-between text-xs text-slate-400">
                <span className="font-medium flex items-center gap-1.5">
                  <Cpu className="w-4 h-4 text-indigo-400" />
                  {t('dashboard.ramUsage')}
                </span>
                <span className="font-mono text-indigo-300">
                  {systemInfo?.ram ? `${systemInfo.ram.percent}% Used` : 'N/A'}
                </span>
              </div>
              <div className="text-sm font-semibold truncate text-slate-200">
                {systemInfo?.ram
                  ? `${Math.round(systemInfo.ram.available_mb / 1024)} GB Free of ${Math.round(
                      systemInfo.ram.total_mb / 1024
                    )} GB`
                  : 'System Memory Managed'}
              </div>
              {systemInfo?.ram && (
                <div className="w-full bg-slate-700 h-1.5 rounded-full overflow-hidden mt-2">
                  <div
                    className="bg-indigo-500 h-full rounded-full transition-all"
                    style={{ width: `${systemInfo.ram.percent}%` }}
                  />
                </div>
              )}
            </div>

            {/* FFmpeg Audio Engine */}
            <div className="p-4 rounded-lg bg-slate-800/40 dark:bg-slate-800/50 border border-slate-700/50 space-y-2">
              <div className="flex items-center justify-between text-xs text-slate-400">
                <span className="font-medium flex items-center gap-1.5">
                  <HardDrive className="w-4 h-4 text-cyan-400" />
                  {t('dashboard.ffmpegStatus')}
                </span>
                <span
                  className={`font-mono text-xs ${
                    systemInfo?.ffmpeg?.available ? 'text-emerald-400' : 'text-rose-400'
                  }`}
                >
                  {systemInfo?.ffmpeg?.available ? t('dashboard.installed') : t('dashboard.notInstalled')}
                </span>
              </div>
              <div className="text-sm font-semibold truncate text-slate-200">
                {systemInfo?.ffmpeg?.version ? `FFmpeg ${systemInfo.ffmpeg.version}` : 'FFmpeg Audio Pipeline'}
              </div>
              <div className="text-xs text-slate-400 font-medium truncate">
                {systemInfo?.ffmpeg?.available ? 'System / WinGet Build (Active)' : 'Executable Not Detected'}
              </div>
            </div>

            {/* Storage Free Disk Space */}
            <div className="p-4 rounded-lg bg-slate-800/40 dark:bg-slate-800/50 border border-slate-700/50 space-y-2">
              <div className="flex items-center justify-between text-xs text-slate-400">
                <span className="font-medium flex items-center gap-1.5">
                  <HardDrive className="w-4 h-4 text-amber-400" />
                  Disk Storage
                </span>
                <span className="font-mono text-amber-400">
                  {systemInfo?.disk ? `${systemInfo.disk.free_gb} GB Free` : 'Safe'}
                </span>
              </div>
              <div className="text-sm font-semibold truncate text-slate-200">
                Local Workspace Storage
              </div>
              {systemInfo?.disk && (
                <div className="w-full bg-slate-700 h-1.5 rounded-full overflow-hidden mt-2">
                  <div
                    className="bg-amber-500 h-full rounded-full transition-all"
                    style={{ width: `${systemInfo.disk.percent}%` }}
                  />
                </div>
              )}
            </div>
          </div>
        </div>

        {/* Active Engine & Loaded Models */}
        <div className={`p-6 rounded-xl border space-y-4 ${cardBg}`}>
          <div className="flex items-center justify-between border-b border-inherit pb-3">
            <div className="flex items-center gap-2 font-semibold text-base text-slate-900 dark:text-white">
              <Sparkles className="w-5 h-5 text-indigo-400" />
              <span>{t('dashboard.activeEngine')}</span>
            </div>
            <span
              className={`text-xs px-2 py-0.5 rounded-full font-medium ${
                modelStatus?.loaded
                  ? 'bg-emerald-500/10 text-emerald-400 border border-emerald-500/20'
                  : 'bg-slate-500/10 text-slate-400 border border-slate-500/20'
              }`}
            >
              {modelStatus?.loaded ? 'Loaded in Memory' : 'Idle (Loads on Job)'}
            </span>
          </div>

          {modelStatus?.loaded ? (
            <div className="p-4 rounded-lg bg-indigo-500/10 border border-indigo-500/20 space-y-2 text-xs">
              <div className="font-bold text-sm text-indigo-300">{modelStatus.engine}</div>
              <div className="text-slate-300 font-mono truncate">{modelStatus.model_id}</div>
              <div className="flex justify-between text-slate-400 pt-2 border-t border-indigo-500/20">
                <span>Device: {modelStatus.device}</span>
                <span>Precision: {modelStatus.precision}</span>
              </div>
            </div>
          ) : (
            <div className="p-4 rounded-lg bg-slate-800/40 border border-slate-700/50 text-xs text-slate-400 text-center">
              No weights loaded currently. When a job runs, the engine registry automatically loads the required model and frees VRAM afterward.
            </div>
          )}

          {/* Engine Registry List */}
          <div className="space-y-2 pt-2">
            <span className="text-xs font-semibold text-slate-400 block">
              {t('dashboard.availableEngines')}
            </span>
            <div className="space-y-1.5 max-h-48 overflow-y-auto">
              {engines.map((eng) => (
                <div
                  key={eng.engine_id}
                  className="flex items-center justify-between p-2 rounded-lg bg-slate-800/30 border border-slate-700/40 text-xs"
                >
                  <div className="flex flex-col min-w-0">
                    <span className="font-medium text-slate-200 truncate">
                      {eng.display_name}
                    </span>
                    <span className="text-slate-400 font-mono text-[10px] truncate">
                      {eng.engine_id}
                    </span>
                  </div>
                  <span
                    className={`px-1.5 py-0.5 rounded text-[10px] font-medium ${
                      eng.is_installed
                        ? 'bg-emerald-500/10 text-emerald-400'
                        : 'bg-slate-700 text-slate-400'
                    }`}
                  >
                    {eng.is_installed ? 'Installed' : 'Offline'}
                  </span>
                </div>
              ))}
            </div>
          </div>
        </div>
      </div>

      {/* Recent Transcriptions Table */}
      <div className={`p-6 rounded-xl border space-y-4 ${cardBg}`}>
        <div className="flex items-center justify-between border-b border-inherit pb-3">
          <div className="flex items-center gap-2 font-semibold text-base text-slate-900 dark:text-white">
            <Layers className="w-5 h-5 text-indigo-500" />
            <span>{t('dashboard.recentTranscriptions')}</span>
          </div>
          <Link
            to="/history"
            className="text-xs text-indigo-500 hover:text-indigo-400 font-medium inline-flex items-center gap-1"
          >
            <span>{t('dashboard.viewAll')}</span>
            {isRtl ? <ChevronLeft className="w-3.5 h-3.5" /> : <ChevronRight className="w-3.5 h-3.5" />}
          </Link>
        </div>

        {recentJobs.length === 0 ? (
          <div className="text-center py-10 space-y-3">
            <div className="w-12 h-12 rounded-full bg-slate-800/50 flex items-center justify-center mx-auto text-slate-500">
              <UploadCloud className="w-6 h-6" />
            </div>
            <p className="text-sm text-slate-400">{t('dashboard.emptyHistory')}</p>
            <Link
              to="/upload"
              className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-medium"
            >
              <UploadCloud className="w-3.5 h-3.5" />
              <span>{t('dashboard.newAction')}</span>
            </Link>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-start text-xs">
              <thead>
                <tr className="border-b border-inherit text-slate-500">
                  <th className="py-2.5 px-3 text-start font-medium">{t('history.colFile')}</th>
                  <th className="py-2.5 px-3 text-start font-medium">{t('history.colEngine')}</th>
                  <th className="py-2.5 px-3 text-start font-medium">{t('history.colStatus')}</th>
                  <th className="py-2.5 px-3 text-start font-medium">{t('history.colDate')}</th>
                  <th className="py-2.5 px-3 text-end font-medium">{t('history.colActions')}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-inherit">
                {recentJobs.map((job) => (
                  <tr key={job.id} className="hover:bg-slate-800/20 transition-colors">
                    <td className="py-3 px-3 font-medium text-slate-200 max-w-xs truncate">
                      {job.original_filename}
                    </td>
                    <td className="py-3 px-3 text-slate-400 font-mono">
                      {job.selected_engine}
                    </td>
                    <td className="py-3 px-3">
                      <span
                        className={`inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-medium ${
                          job.status === 'completed'
                            ? 'bg-emerald-500/10 text-emerald-400 border border-emerald-500/20'
                            : job.status === 'failed' || job.status === 'cancelled'
                            ? 'bg-rose-500/10 text-rose-400 border border-rose-500/20'
                            : 'bg-amber-500/10 text-amber-400 border border-amber-500/20'
                        }`}
                      >
                        {job.status}
                      </span>
                    </td>
                    <td className="py-3 px-3 text-slate-400 font-mono">
                      {new Date(job.created_at).toLocaleDateString()}
                    </td>
                    <td className="py-3 px-3 text-end">
                      <Link
                        to={`/transcript/${job.id}`}
                        className="inline-flex items-center gap-1 px-2.5 py-1 rounded bg-indigo-500/10 hover:bg-indigo-500/20 text-indigo-400 text-xs font-medium transition-colors"
                      >
                        <span>{t('history.open')}</span>
                        {isRtl ? <ChevronLeft className="w-3 h-3" /> : <ChevronRight className="w-3 h-3" />}
                      </Link>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
};
