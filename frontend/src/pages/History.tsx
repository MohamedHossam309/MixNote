import React, { useEffect, useState, useMemo } from 'react';
import { Link } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import {
  FileText,
  Search,
  Trash2,
  Download,
  RotateCcw,
  CheckCircle2,
  AlertOctagon,
  XCircle,
  Sparkles,
  ChevronLeft,
  ChevronRight,
  Music,
} from 'lucide-react';
import { useTheme } from '../context/ThemeContext';
import { api } from '../api/client';
import type { TranscriptionJobSummary } from '../api/types';

export const History: React.FC = () => {
  const { t, i18n } = useTranslation();
  const { theme } = useTheme();
  const isRtl = i18n.language === 'ar';

  const [jobs, setJobs] = useState<TranscriptionJobSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState('');
  const [statusFilter, setStatusFilter] = useState<string>('all');
  const [page, setPage] = useState(1);
  const [total, setTotal] = useState(0);

  const fetchJobs = async () => {
    setLoading(true);
    try {
      const data = await api.listTranscriptions(page, 20, statusFilter);
      setJobs(data.items);
      setTotal(data.total);
    } catch (e) {
      console.error('Failed to load history:', e);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchJobs();
  }, [page, statusFilter]);

  const handleDelete = async (id: string) => {
    if (!window.confirm(t('history.confirmDelete'))) return;
    try {
      await api.deleteTranscriptionJob(id);
      await fetchJobs();
    } catch (e) {
      console.error('Delete failed:', e);
    }
  };

  const handleResume = async (id: string) => {
    try {
      await api.resumeTranscriptionJob(id);
      await fetchJobs();
    } catch (e) {
      console.error('Resume failed:', e);
    }
  };

  const handleQuickDownload = async (job: TranscriptionJobSummary) => {
    try {
      const name = job.original_filename.replace(/\.[^/.]+$/, '') + '.docx';
      await api.downloadExport(job.id, 'docx', 'edited', name);
    } catch (e) {
      alert(t('export.error'));
    }
  };

  // Filter jobs by search term locally
  const filteredJobs = useMemo(() => {
    if (!search.trim()) return jobs;
    return jobs.filter((j) =>
      j.original_filename.toLowerCase().includes(search.toLowerCase())
    );
  }, [jobs, search]);

  const cardBg =
    theme === 'dark'
      ? 'bg-slate-900 border-slate-800'
      : 'bg-white border-slate-200 shadow-sm';

  return (
    <div className="max-w-7xl mx-auto space-y-6">
      {/* Title & Stats */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900 dark:text-white flex items-center gap-2">
            <FileText className="w-6 h-6 text-indigo-500" />
            <span>{t('history.title')}</span>
          </h1>
          <p className="text-sm text-slate-500 dark:text-slate-400 mt-1">
            {total} {t('dashboard.totalJobs')}
          </p>
        </div>

        <Link
          to="/upload"
          className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-medium shadow-sm transition-all"
        >
          <span>{t('dashboard.newAction')}</span>
        </Link>
      </div>

      {/* Search and Filters Bar */}
      <div className={`p-4 rounded-2xl border flex flex-col md:flex-row gap-4 items-center justify-between ${cardBg}`}>
        {/* Search Input */}
        <div className="relative w-full md:w-80">
          <Search className="w-4 h-4 absolute start-3 top-1/2 -translate-y-1/2 text-slate-400" />
          <input
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder={t('history.search')}
            className="w-full ps-9 pe-3 py-2 text-xs rounded-xl border border-slate-700 bg-slate-800 text-slate-200 focus:outline-none focus:border-indigo-500"
          />
        </div>

        {/* Status Filter Tabs */}
        <div className="flex items-center gap-1.5 bg-slate-800/60 p-1 rounded-xl border border-slate-700 text-xs w-full md:w-auto overflow-x-auto">
          {[
            { id: 'all', label: t('history.all') },
            { id: 'completed', label: t('history.completed') },
            { id: 'failed', label: t('history.failed') },
            { id: 'cancelled', label: t('history.cancelled') },
          ].map((st) => (
            <button
              key={st.id}
              onClick={() => {
                setStatusFilter(st.id);
                setPage(1);
              }}
              className={`px-3 py-1.5 rounded-lg font-medium transition-colors whitespace-nowrap ${
                statusFilter === st.id
                  ? 'bg-indigo-600 text-white shadow-sm'
                  : 'text-slate-400 hover:text-slate-200'
              }`}
            >
              {st.label}
            </button>
          ))}
        </div>
      </div>

      {/* Table of Records */}
      <div className={`rounded-2xl border overflow-hidden ${cardBg}`}>
        {loading ? (
          <div className="py-20 text-center space-y-3">
            <Sparkles className="w-6 h-6 text-indigo-500 animate-spin mx-auto" />
            <p className="text-xs text-slate-400">{t('common.loading')}</p>
          </div>
        ) : filteredJobs.length === 0 ? (
          <div className="py-16 text-center space-y-3">
            <div className="w-12 h-12 rounded-full bg-slate-800 flex items-center justify-center mx-auto text-slate-500">
              <FileText className="w-6 h-6" />
            </div>
            <p className="text-sm text-slate-400">{t('history.empty')}</p>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-start text-xs">
              <thead>
                <tr className="border-b border-inherit bg-slate-800/40 text-slate-400">
                  <th className="py-3 px-4 text-start font-medium">{t('history.colFile')}</th>
                  <th className="py-3 px-4 text-start font-medium">{t('history.colDuration')}</th>
                  <th className="py-3 px-4 text-start font-medium">{t('history.colEngine')}</th>
                  <th className="py-3 px-4 text-start font-medium">{t('history.colStatus')}</th>
                  <th className="py-3 px-4 text-start font-medium">{t('history.colDate')}</th>
                  <th className="py-3 px-4 text-end font-medium">{t('history.colActions')}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-inherit">
                {filteredJobs.map((job) => (
                  <tr key={job.id} className="hover:bg-slate-800/30 transition-colors">
                    <td className="py-3 px-4 font-semibold text-slate-100 max-w-sm truncate">
                      <Link
                        to={`/transcript/${job.id}`}
                        className="hover:text-indigo-400 transition-colors"
                      >
                        {job.original_filename}
                      </Link>
                    </td>
                    <td className="py-3 px-4 text-slate-400 font-mono">
                      {job.duration_seconds
                        ? `${job.duration_seconds.toFixed(1)}s`
                        : t('common.durationUnknown')}
                    </td>
                    <td className="py-3 px-4 text-slate-400 font-mono">
                      <span className="px-2 py-0.5 rounded bg-slate-800 border border-slate-700">
                        {job.selected_engine}
                      </span>
                    </td>
                    <td className="py-3 px-4">
                      <span
                        className={`inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-[11px] font-medium ${
                          job.status === 'completed'
                            ? 'bg-emerald-500/10 text-emerald-400 border border-emerald-500/20'
                            : job.status === 'failed' || job.status === 'cancelled'
                            ? 'bg-rose-500/10 text-rose-400 border border-rose-500/20'
                            : 'bg-indigo-500/10 text-indigo-400 border border-indigo-500/20'
                        }`}
                      >
                        {job.status === 'completed' && <CheckCircle2 className="w-3 h-3" />}
                        {job.status === 'failed' && <AlertOctagon className="w-3 h-3" />}
                        {job.status === 'cancelled' && <XCircle className="w-3 h-3" />}
                        <span>{job.status}</span>
                      </span>
                    </td>
                    <td className="py-3 px-4 text-slate-400 font-mono">
                      {new Date(job.created_at).toLocaleString()}
                    </td>
                    <td className="py-3 px-4 text-end">
                      <div className="flex items-center justify-end gap-1.5">
                        {/* Open */}
                        <Link
                          to={`/transcript/${job.id}`}
                          className="px-2.5 py-1 rounded-lg bg-indigo-600/20 hover:bg-indigo-600/30 text-indigo-300 font-medium transition-colors"
                          title={t('history.open')}
                        >
                          {t('history.open')}
                        </Link>

                        {/* Quick DOCX export */}
                        {job.status === 'completed' && job.processing_mode !== 'audio_only' && (
                          <button
                            type="button"
                            onClick={() => handleQuickDownload(job)}
                            className="p-1 rounded-lg hover:bg-slate-800 text-slate-400 hover:text-indigo-400 transition-colors"
                            title="Download Word (.docx)"
                          >
                            <Download className="w-3.5 h-3.5" />
                          </button>
                        )}

                        {/* Quick Audio Deliverable download */}
                        {job.output_audio_path && (
                          <button
                            type="button"
                            onClick={() => {
                              const ext = job.output_audio_format || 'mp3';
                              const name = `${job.original_filename.replace(/\.[^/.]+$/, '')}_audio.${ext}`;
                              api.downloadJobAudio(job.id, name);
                            }}
                            className="p-1 rounded-lg hover:bg-slate-800 text-slate-400 hover:text-emerald-400 transition-colors"
                            title={`Download Audio (${(job.output_audio_format || 'mp3').toUpperCase()})`}
                          >
                            <Music className="w-3.5 h-3.5" />
                          </button>
                        )}

                        {/* Retry/Resume if failed or cancelled */}
                        {(job.status === 'failed' || job.status === 'cancelled') && (
                          <button
                            type="button"
                            onClick={() => handleResume(job.id)}
                            className="p-1 rounded-lg hover:bg-slate-800 text-slate-400 hover:text-amber-400 transition-colors"
                            title={t('queue.resume')}
                          >
                            <RotateCcw className="w-3.5 h-3.5" />
                          </button>
                        )}

                        {/* Delete */}
                        <button
                          type="button"
                          onClick={() => handleDelete(job.id)}
                          className="p-1 rounded-lg hover:bg-slate-800 text-slate-500 hover:text-rose-400 transition-colors"
                          title={t('history.delete')}
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {/* Pagination Controls */}
        {total > 20 && (
          <div className="p-4 border-t border-inherit flex items-center justify-between text-xs text-slate-400">
            <span>
              Page {page} of {Math.ceil(total / 20)}
            </span>
            <div className="flex items-center gap-2">
              <button
                disabled={page <= 1}
                onClick={() => setPage(page - 1)}
                className="p-1.5 rounded-lg border border-slate-700 disabled:opacity-40 disabled:cursor-not-allowed hover:bg-slate-800"
              >
                {isRtl ? <ChevronRight className="w-4 h-4" /> : <ChevronLeft className="w-4 h-4" />}
              </button>
              <button
                disabled={page * 20 >= total}
                onClick={() => setPage(page + 1)}
                className="p-1.5 rounded-lg border border-slate-700 disabled:opacity-40 disabled:cursor-not-allowed hover:bg-slate-800"
              >
                {isRtl ? <ChevronLeft className="w-4 h-4" /> : <ChevronRight className="w-4 h-4" />}
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
};
