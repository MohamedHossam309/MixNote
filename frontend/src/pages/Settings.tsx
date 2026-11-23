import React, { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  Settings as SettingsIcon,
  Save,
  Check,
  Languages,
  Moon,
  Sun,
  HardDrive,
  Cpu,
  Sparkles,
  AlertTriangle,
} from 'lucide-react';
import { useTheme } from '../context/ThemeContext';
import { updateDocumentDirection } from '../i18n';
import { api } from '../api/client';
import type {
  EngineCapability,
  ModelOption,
  SystemSummary,
} from '../api/types';

export const Settings: React.FC = () => {
  const { t, i18n } = useTranslation();
  const { theme, setTheme } = useTheme();

  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [saveSuccess, setSaveSuccess] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);

  // System & Engine Options
  const [systemInfo, setSystemInfo] = useState<SystemSummary | null>(null);
  const [engines, setEngines] = useState<EngineCapability[]>([]);
  const [models, setModels] = useState<ModelOption[]>([]);

  // Configurable fields persisted to backend
  const [defaultEngine, setDefaultEngine] = useState('qwen-cleo');
  const [defaultModel, setDefaultModel] = useState('mohammedaly22/QwenCleo-ASR');
  const [preferredDevice, setPreferredDevice] = useState('auto');
  const [defaultMode, setDefaultMode] = useState('clean');
  const [defaultExport, setDefaultExport] = useState('docx');
  const [ffmpegPath, setFfmpegPath] = useState('');
  const [dataDirectory, setDataDirectory] = useState('');

  useEffect(() => {
    async function loadSettings() {
      setLoading(true);
      try {
        const [settings, sys, engs, mods] = await Promise.all([
          api.getSettings(),
          api.getSystemInfo().catch(() => null),
          api.getEngines().catch(() => []),
          api.getModels().catch(() => []),
        ]);

        setSystemInfo(sys);
        setEngines(engs);
        setModels(mods);

        if (settings) {
          // 1. Resolve valid engine
          let safeEngine = 'qwen-cleo';
          if (
            settings.default_engine &&
            settings.default_engine !== 'string' &&
            engs.some((e) => e.engine_id === settings.default_engine)
          ) {
            safeEngine = settings.default_engine;
          } else if (engs.length > 0) {
            safeEngine = engs.some((e) => e.engine_id === 'qwen-cleo') ? 'qwen-cleo' : engs[0].engine_id;
          }
          setDefaultEngine(safeEngine);

          // 2. Resolve valid model
          const matchingModels = mods.filter((m) => m.engine === safeEngine);
          let safeModel = '';
          if (
            settings.default_model &&
            settings.default_model !== 'string' &&
            matchingModels.some((m) => m.model_id === settings.default_model)
          ) {
            safeModel = settings.default_model;
          } else if (matchingModels.length > 0) {
            const rec = matchingModels.find((m) => m.recommended) || matchingModels[0];
            safeModel = rec.model_id;
          } else {
            const engCap = engs.find((e) => e.engine_id === safeEngine);
            safeModel = engCap?.default_model || engCap?.model_id || 'mohammedaly22/QwenCleo-ASR';
          }
          setDefaultModel(safeModel);

          // 3. Resolve device
          const validDevices = ['auto', 'cuda', 'cpu'];
          setPreferredDevice(
            settings.preferred_device && validDevices.includes(settings.preferred_device)
              ? settings.preferred_device
              : 'auto'
          );

          // 4. Resolve mode & export
          setDefaultMode(
            settings.default_transcription_mode === 'verbatim' ? 'verbatim' : 'clean'
          );
          const validExports = ['docx', 'txt', 'json', 'srt', 'vtt'];
          setDefaultExport(
            settings.default_export_format && validExports.includes(settings.default_export_format)
              ? settings.default_export_format
              : 'docx'
          );

          setFfmpegPath(settings.ffmpeg_path && settings.ffmpeg_path !== 'string' ? settings.ffmpeg_path : '');
          setDataDirectory(settings.data_directory && settings.data_directory !== 'string' ? settings.data_directory : '');
        }
      } catch (e: any) {
        setSaveError(e?.message || 'Failed to fetch settings from backend');
      } finally {
        setLoading(false);
      }
    }
    loadSettings();
  }, []);

  const handleEngineChange = (engineId: string) => {
    setDefaultEngine(engineId);
    const matchingModels = models.filter((m) => m.engine === engineId);
    if (matchingModels.length > 0) {
      const rec = matchingModels.find((m) => m.recommended) || matchingModels[0];
      setDefaultModel(rec.model_id);
    } else {
      const engCap = engines.find((e) => e.engine_id === engineId);
      setDefaultModel(engCap?.default_model || engCap?.model_id || '');
    }
  };

  const handleLanguageChange = (lng: string) => {
    i18n.changeLanguage(lng);
    updateDocumentDirection(lng);
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();

    if (!defaultEngine || defaultEngine === 'string' || !engines.some((e) => e.engine_id === defaultEngine)) {
      setSaveError('Please select a valid ASR engine.');
      return;
    }

    if (!defaultModel || defaultModel === 'string') {
      setSaveError('Please select a valid model.');
      return;
    }

    if (!['auto', 'cuda', 'cpu'].includes(preferredDevice)) {
      setSaveError('Please select a valid compute device.');
      return;
    }

    setSaving(true);
    setSaveSuccess(false);
    setSaveError(null);

    try {
      await api.updateSettings({
        default_engine: defaultEngine,
        default_model: defaultModel,
        preferred_device: preferredDevice,
        default_transcription_mode: defaultMode,
        default_export_format: defaultExport,
        ffmpeg_path: ffmpegPath.trim() || undefined,
      });

      setSaveSuccess(true);
      setTimeout(() => setSaveSuccess(false), 3000);
    } catch (err: any) {
      setSaveError(err.message || t('settings.saveError'));
    } finally {
      setSaving(false);
    }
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

  return (
    <div className="max-w-4xl mx-auto space-y-6">
      {/* Title */}
      <div>
        <h1 className="text-2xl font-bold text-slate-900 dark:text-white flex items-center gap-2">
          <SettingsIcon className="w-6 h-6 text-indigo-500" />
          <span>{t('settings.title')}</span>
        </h1>
        <p className="text-sm text-slate-500 dark:text-slate-400 mt-1">
          {t('dashboard.description')}
        </p>
      </div>

      <form onSubmit={handleSave} className="space-y-6">
        {/* Appearance & Interface Language */}
        <div className={`p-6 rounded-2xl border space-y-4 ${cardBg}`}>
          <div className="flex items-center gap-2 font-bold text-base text-slate-100 border-b border-inherit pb-3">
            <Languages className="w-5 h-5 text-indigo-400" />
            <span>{t('settings.appSection')}</span>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
            {/* Language Selector */}
            <div className="space-y-1.5">
              <label className="text-xs font-semibold text-slate-300">
                {t('settings.lang')}
              </label>
              <div className="grid grid-cols-2 gap-2">
                <button
                  type="button"
                  onClick={() => handleLanguageChange('ar')}
                  className={`p-2.5 rounded-lg border text-xs font-medium transition-all ${
                    i18n.language === 'ar'
                      ? 'border-indigo-500 bg-indigo-500/15 text-indigo-300 font-bold'
                      : 'border-slate-800 bg-slate-800/40 text-slate-400 hover:text-slate-200'
                  }`}
                >
                  {t('settings.langAr')}
                </button>
                <button
                  type="button"
                  onClick={() => handleLanguageChange('en')}
                  className={`p-2.5 rounded-lg border text-xs font-medium transition-all ${
                    i18n.language === 'en'
                      ? 'border-indigo-500 bg-indigo-500/15 text-indigo-300 font-bold'
                      : 'border-slate-800 bg-slate-800/40 text-slate-400 hover:text-slate-200'
                  }`}
                >
                  {t('settings.langEn')}
                </button>
              </div>
            </div>

            {/* Theme Selector */}
            <div className="space-y-1.5">
              <label className="text-xs font-semibold text-slate-300">
                {t('settings.theme')}
              </label>
              <div className="grid grid-cols-2 gap-2">
                <button
                  type="button"
                  onClick={() => setTheme('dark')}
                  className={`flex items-center justify-center gap-2 p-2.5 rounded-lg border text-xs font-medium transition-all ${
                    theme === 'dark'
                      ? 'border-indigo-500 bg-indigo-500/15 text-indigo-300 font-bold'
                      : 'border-slate-800 bg-slate-800/40 text-slate-400 hover:text-slate-200'
                  }`}
                >
                  <Moon className="w-3.5 h-3.5" />
                  <span>{t('settings.themeDark')}</span>
                </button>
                <button
                  type="button"
                  onClick={() => setTheme('light')}
                  className={`flex items-center justify-center gap-2 p-2.5 rounded-lg border text-xs font-medium transition-all ${
                    theme === 'light'
                      ? 'border-indigo-500 bg-indigo-500/15 text-indigo-300 font-bold'
                      : 'border-slate-800 bg-slate-800/40 text-slate-400 hover:text-slate-200'
                  }`}
                >
                  <Sun className="w-3.5 h-3.5" />
                  <span>{t('settings.themeLight')}</span>
                </button>
              </div>
            </div>
          </div>
        </div>

        {/* Persistent Transcription Preferences */}
        <div className={`p-6 rounded-2xl border space-y-4 ${cardBg}`}>
          <div className="flex items-center gap-2 font-bold text-base text-slate-100 border-b border-inherit pb-3">
            <Cpu className="w-5 h-5 text-indigo-400" />
            <span>{t('settings.transcriptionSection')}</span>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
            {/* Default Engine */}
            <div className="space-y-1.5">
              <label className="text-xs font-semibold text-slate-300">
                {t('settings.defaultEngine')}
              </label>
              <select
                value={defaultEngine}
                onChange={(e) => handleEngineChange(e.target.value)}
                className="w-full p-2.5 rounded-lg border border-slate-700 bg-slate-800 text-slate-200 text-xs focus:outline-none focus:border-indigo-500"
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
                      : ''}
                  </option>
                ))}
              </select>
              {(() => {
                const curEng = engines.find((e) => e.engine_id === defaultEngine);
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
                        ? 'Ready'
                        : 'Weights Missing'}
                    </span>
                    <span className="text-[11px] text-slate-400">
                      {curEng.status_message}
                    </span>
                  </div>
                );
              })()}
            </div>

            {/* Default Model */}
            <div className="space-y-1.5">
              <label className="text-xs font-semibold text-slate-300">
                {t('settings.defaultModel')}
              </label>
              <select
                value={defaultModel}
                onChange={(e) => setDefaultModel(e.target.value)}
                className="w-full p-2.5 rounded-lg border border-slate-700 bg-slate-800 text-slate-200 text-xs font-mono focus:outline-none focus:border-indigo-500"
              >
                {models.filter((m) => m.engine === defaultEngine).length > 0 ? (
                  models
                    .filter((m) => m.engine === defaultEngine)
                    .map((m) => (
                      <option key={m.model_id} value={m.model_id}>
                        {m.display_name}
                      </option>
                    ))
                ) : (
                  <option value={defaultModel || ''}>
                    {defaultModel || 'Default Model'}
                  </option>
                )}
              </select>
            </div>

            {/* Preferred Device */}
            <div className="space-y-1.5">
              <label className="text-xs font-semibold text-slate-300">
                {t('settings.preferredDevice')}
              </label>
              <select
                value={preferredDevice}
                onChange={(e) => setPreferredDevice(e.target.value)}
                className="w-full p-2.5 rounded-lg border border-slate-700 bg-slate-800 text-slate-200 text-xs focus:outline-none focus:border-indigo-500"
              >
                <option value="auto">{t('upload.deviceAuto')}</option>
                <option value="cuda" disabled={!systemInfo?.gpu?.available}>
                  {t('upload.deviceCuda')}
                </option>
                <option value="cpu">{t('upload.deviceCpu')}</option>
              </select>
            </div>

            {/* Default Transcription Mode */}
            <div className="space-y-1.5">
              <label className="text-xs font-semibold text-slate-300">
                {t('settings.defaultMode')}
              </label>
              <select
                value={defaultMode}
                onChange={(e) => setDefaultMode(e.target.value)}
                className="w-full p-2.5 rounded-lg border border-slate-700 bg-slate-800 text-slate-200 text-xs focus:outline-none focus:border-indigo-500"
              >
                <option value="clean">{t('upload.modeClean')}</option>
                <option value="verbatim">{t('upload.modeVerbatim')}</option>
              </select>
            </div>

            {/* Default Export Format */}
            <div className="space-y-1.5">
              <label className="text-xs font-semibold text-slate-300">
                {t('settings.defaultExport')}
              </label>
              <select
                value={defaultExport}
                onChange={(e) => setDefaultExport(e.target.value)}
                className="w-full p-2.5 rounded-lg border border-slate-700 bg-slate-800 text-slate-200 text-xs focus:outline-none focus:border-indigo-500"
              >
                <option value="docx">Microsoft Word (.docx)</option>
                <option value="txt">Plain Text (.txt)</option>
                <option value="json">Structured JSON (.json)</option>
                <option value="srt">Subtitles (.srt)</option>
                <option value="vtt">Web Subtitles (.vtt)</option>
              </select>
            </div>
          </div>
        </div>

        {/* Storage and Software Executables */}
        <div className={`p-6 rounded-2xl border space-y-4 ${cardBg}`}>
          <div className="flex items-center gap-2 font-bold text-base text-slate-100 border-b border-inherit pb-3">
            <HardDrive className="w-5 h-5 text-indigo-400" />
            <span>{t('settings.storageSection')}</span>
          </div>

          <div className="space-y-4">
            <div className="space-y-1.5">
              <label className="text-xs font-semibold text-slate-300">
                {t('settings.ffmpegPath')}
              </label>
              <input
                type="text"
                value={ffmpegPath}
                onChange={(e) => setFfmpegPath(e.target.value)}
                placeholder="Auto-detected or custom path to ffmpeg.exe"
                className="w-full p-2.5 rounded-lg border border-slate-700 bg-slate-800 text-slate-200 text-xs font-mono focus:outline-none focus:border-indigo-500"
              />
              <p className="text-[11px] text-slate-400">
                Current status:{' '}
                {systemInfo?.ffmpeg?.available ? (
                  <span className="text-emerald-400 font-medium">
                    Available ({systemInfo.ffmpeg.version})
                  </span>
                ) : (
                  <span className="text-rose-400 font-medium">Missing</span>
                )}
              </p>
            </div>

            <div className="space-y-1.5">
              <label className="text-xs font-semibold text-slate-300">
                {t('settings.dataDir')}
              </label>
              <input
                type="text"
                value={dataDirectory || 'data/'}
                readOnly
                className="w-full p-2.5 rounded-lg border border-slate-800 bg-slate-950/60 text-slate-400 text-xs font-mono cursor-not-allowed"
              />
              <p className="text-[11px] text-slate-500">
                Managed securely by storage manager with automatic temp directory isolation.
              </p>
            </div>
          </div>
        </div>

        {/* Feedback Alerts */}
        {saveSuccess && (
          <div className="flex items-center gap-2 p-3.5 rounded-xl bg-emerald-500/10 border border-emerald-500/20 text-emerald-400 text-sm">
            <Check className="w-4 h-4 shrink-0" />
            <span>{t('settings.saved')}</span>
          </div>
        )}

        {saveError && (
          <div className="flex items-center gap-2 p-3.5 rounded-xl bg-rose-500/10 border border-rose-500/20 text-rose-400 text-sm">
            <AlertTriangle className="w-4 h-4 shrink-0" />
            <span>{saveError}</span>
          </div>
        )}

        {/* Save Button */}
        <div className="flex justify-end">
          <button
            type="submit"
            disabled={saving}
            className="flex items-center gap-2 px-6 py-3 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-medium shadow-md shadow-indigo-600/30 transition-all hover:scale-105 active:scale-95 disabled:opacity-50"
          >
            {saving ? <Sparkles className="w-4 h-4 animate-spin" /> : <Save className="w-4 h-4" />}
            <span>{saving ? t('editor.saving') : t('settings.saveBtn')}</span>
          </button>
        </div>
      </form>
    </div>
  );
};
