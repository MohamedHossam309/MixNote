import React, { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router-dom';
import { PlusCircle, Activity, AlertTriangle, Cpu, HardDrive, PowerOff } from 'lucide-react';
import { useTheme } from '../../context/ThemeContext';
import { api } from '../../api/client';
import type { ResourceMonitorResponse, SystemSummary } from '../../api/types';

interface HeaderProps {
  systemInfo: SystemSummary | null;
  backendConnected: boolean;
}

export const Header: React.FC<HeaderProps> = ({ systemInfo, backendConnected }) => {
  const { t } = useTranslation();
  const { theme } = useTheme();

  const [monitor, setMonitor] = useState<ResourceMonitorResponse | null>(null);
  const [unloading, setUnloading] = useState(false);

  useEffect(() => {
    if (!backendConnected) return;

    let isMounted = true;
    const fetchMonitor = async () => {
      try {
        const data = await api.getResourceMonitor();
        if (isMounted) setMonitor(data);
      } catch {
        // Ignore monitor poll errors
      }
    };

    fetchMonitor();
    const interval = setInterval(fetchMonitor, 5000);
    return () => {
      isMounted = false;
      clearInterval(interval);
    };
  }, [backendConnected]);

  const handleUnloadModel = async () => {
    try {
      setUnloading(true);
      await api.unloadModel();
      const updated = await api.getResourceMonitor();
      setMonitor(updated);
    } catch (e) {
      console.error('Failed to unload model:', e);
    } finally {
      setUnloading(false);
    }
  };

  return (
    <header
      className={`h-16 px-6 border-b flex items-center justify-between shrink-0 transition-colors z-20 ${
        theme === 'dark'
          ? 'bg-slate-900/80 border-slate-800 backdrop-blur-sm'
          : 'bg-white/80 border-slate-200 backdrop-blur-sm'
      }`}
    >
      {/* System Status Indicators */}
      <div className="flex items-center gap-3 flex-wrap">
        {/* Backend Connectivity Status */}
        <div
          className={`flex items-center gap-2 px-2.5 py-1 rounded-full text-xs font-medium border ${
            backendConnected
              ? 'bg-emerald-500/10 text-emerald-400 border-emerald-500/20'
              : 'bg-rose-500/10 text-rose-400 border-rose-500/20'
          }`}
        >
          <span
            className={`w-2 h-2 rounded-full ${
              backendConnected ? 'bg-emerald-400 animate-pulse' : 'bg-rose-500'
            }`}
          />
          <span className="hidden sm:inline">
            {backendConnected ? 'Backend Online (127.0.0.1:8000)' : 'Backend Offline'}
          </span>
        </div>

        {/* Live Hardware Resource Monitor (Prompt 4.4) */}
        {backendConnected && monitor && (
          <div className="hidden lg:flex items-center gap-2 px-2.5 py-1 rounded-full text-xs font-medium bg-slate-800/80 border border-slate-700/60 font-mono text-slate-300">
            <span className="flex items-center gap-1 text-indigo-400">
              <Cpu className="w-3.5 h-3.5" />
              <span>{monitor.process_cpu_percent.toFixed(0)}% CPU</span>
            </span>
            <span className="text-slate-600">•</span>
            <span className="flex items-center gap-1 text-emerald-400">
              <HardDrive className="w-3.5 h-3.5" />
              <span>{Math.round(monitor.process_ram_mb)} MB RAM</span>
            </span>
            {monitor.gpu && (
              <>
                <span className="text-slate-600">•</span>
                <span className="flex items-center gap-1 text-violet-400">
                  <Activity className="w-3.5 h-3.5" />
                  <span>{Math.round(monitor.gpu.vram_free_mb || 0)} MB VRAM Free</span>
                </span>
              </>
            )}
          </div>
        )}

        {/* Model Lifecycle & Manual Unload Control */}
        {backendConnected && monitor && monitor.model_lifecycle_state !== 'not_loaded' && (
          <div className="flex items-center gap-2 px-2.5 py-1 rounded-full text-xs font-medium bg-indigo-500/10 border border-indigo-500/30 text-indigo-300">
            <span className="flex items-center gap-1.5">
              <span className="w-1.5 h-1.5 rounded-full bg-indigo-400 animate-ping" />
              <span className="truncate max-w-[140px] font-mono text-[11px]">
                {monitor.loaded_engine_id || 'Model'}: {monitor.model_lifecycle_state}
              </span>
            </span>
            <button
              type="button"
              onClick={handleUnloadModel}
              disabled={unloading || monitor.model_lifecycle_state === 'inference_active'}
              className="p-0.5 hover:text-rose-400 disabled:opacity-40 transition-colors"
              title="Release model weights from VRAM/RAM"
            >
              <PowerOff className="w-3.5 h-3.5" />
            </button>
          </div>
        )}

        {/* FFmpeg Missing Indicator */}
        {backendConnected && systemInfo?.ffmpeg?.available === false && (
          <div className="flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-medium bg-amber-500/10 text-amber-400 border border-amber-500/20">
            <AlertTriangle className="w-3.5 h-3.5" />
            <span>FFmpeg Missing</span>
          </div>
        )}
      </div>

      {/* Quick Action Button */}
      <div className="flex items-center gap-3">
        <Link
          to="/upload"
          className="flex items-center gap-2 px-4 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white text-sm font-medium shadow-sm shadow-indigo-600/30 transition-all hover:scale-[1.02] active:scale-[0.98]"
        >
          <PlusCircle className="w-4 h-4" />
          <span>{t('dashboard.newAction')}</span>
        </Link>
      </div>
    </header>
  );
};
