import React, { useEffect, useState } from 'react';
import { Outlet, useLocation } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { AlertCircle, RefreshCw } from 'lucide-react';
import { Sidebar } from './Sidebar';
import { Header } from './Header';
import { useTheme } from '../../context/ThemeContext';
import { api } from '../../api/client';
import type { SystemSummary } from '../../api/types';

export const AppLayout: React.FC = () => {
  const { t } = useTranslation();
  const { theme } = useTheme();
  const location = useLocation();

  const [systemInfo, setSystemInfo] = useState<SystemSummary | null>(null);
  const [backendConnected, setBackendConnected] = useState<boolean>(true);
  const [activeJobsCount, setActiveJobsCount] = useState<number>(0);
  const [checkingBackend, setCheckingBackend] = useState<boolean>(false);

  const checkBackendHealth = async () => {
    setCheckingBackend(true);
    try {
      const [health, sys, jobs] = await Promise.all([
        api.getHealth(),
        api.getSystemInfo(),
        api.listTranscriptions(1, 100),
      ]);
      if (health && health.status === 'ok') {
        setBackendConnected(true);
        setSystemInfo(sys);
        const inProgress = jobs.items.filter(
          (j) =>
            j.status !== 'completed' &&
            j.status !== 'failed' &&
            j.status !== 'cancelled'
        ).length;
        setActiveJobsCount(inProgress);
      }
    } catch (e) {
      setBackendConnected(false);
    } finally {
      setCheckingBackend(false);
    }
  };

  useEffect(() => {
    checkBackendHealth();
    const interval = setInterval(checkBackendHealth, 10000);
    return () => clearInterval(interval);
  }, [location.pathname]);

  return (
    <div
      className={`min-h-screen flex flex-row overflow-hidden ${
        theme === 'dark' ? 'bg-slate-950 text-slate-100' : 'bg-slate-50 text-slate-900'
      }`}
    >
      {/* Sidebar */}
      <Sidebar activeJobsCount={activeJobsCount} />

      {/* Main Layout Area */}
      <div className="flex-1 flex flex-col min-w-0 h-screen overflow-hidden">
        {/* Header */}
        <Header systemInfo={systemInfo} backendConnected={backendConnected} />

        {/* Backend Disconnected Warning Banner */}
        {!backendConnected && (
          <div className="bg-rose-500/15 border-b border-rose-500/30 px-6 py-2.5 flex items-center justify-between text-rose-300 text-sm">
            <div className="flex items-center gap-2">
              <AlertCircle className="w-4 h-4 shrink-0 text-rose-400" />
              <span>{t('common.backendDisconnected')}</span>
            </div>
            <button
              onClick={checkBackendHealth}
              disabled={checkingBackend}
              className="flex items-center gap-1.5 px-3 py-1 rounded bg-rose-500/20 hover:bg-rose-500/30 text-rose-200 text-xs font-medium transition-colors"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${checkingBackend ? 'animate-spin' : ''}`} />
              <span>{t('common.retry')}</span>
            </button>
          </div>
        )}

        {/* Content Body */}
        <main className="flex-1 overflow-y-auto p-4 md:p-6 lg:p-8">
          <Outlet context={{ systemInfo, backendConnected, refreshSystem: checkBackendHealth }} />
        </main>
      </div>
    </div>
  );
};
