import React, { useState } from 'react';
import { NavLink } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import {
  LayoutDashboard,
  UploadCloud,
  Layers,
  FileText,
  Settings,
  ChevronLeft,
  ChevronRight,
  Sun,
  Moon,
  Languages,
  Mic,
} from 'lucide-react';
import { useTheme } from '../../context/ThemeContext';
import { updateDocumentDirection } from '../../i18n';

interface SidebarProps {
  activeJobsCount?: number;
}

export const Sidebar: React.FC<SidebarProps> = ({ activeJobsCount = 0 }) => {
  const { t, i18n } = useTranslation();
  const { theme, toggleTheme } = useTheme();
  const [collapsed, setCollapsed] = useState(false);

  const toggleLanguage = () => {
    const nextLang = i18n.language === 'ar' ? 'en' : 'ar';
    i18n.changeLanguage(nextLang);
    updateDocumentDirection(nextLang);
  };

  const navItems = [
    { to: '/', label: t('nav.dashboard'), icon: LayoutDashboard },
    { to: '/upload', label: t('nav.newTranscription'), icon: UploadCloud },
    {
      to: '/queue',
      label: t('nav.queue'),
      icon: Layers,
      badge: activeJobsCount > 0 ? activeJobsCount : undefined,
    },
    { to: '/history', label: t('nav.history'), icon: FileText },
    { to: '/settings', label: t('nav.settings'), icon: Settings },
  ];

  const isRtl = i18n.language === 'ar';

  return (
    <aside
      className={`relative flex flex-col border-e transition-all duration-200 select-none z-30 ${
        collapsed ? 'w-20' : 'w-64'
      } ${
        theme === 'dark'
          ? 'bg-slate-900/95 border-slate-800 text-slate-200'
          : 'bg-white border-slate-200 text-slate-800 shadow-sm'
      }`}
    >
      {/* Brand Header */}
      <div className="flex items-center gap-3 px-4 py-5 border-b border-inherit">
        <div className="flex items-center justify-center w-10 h-10 rounded-xl bg-gradient-to-tr from-indigo-600 to-violet-500 text-white shadow-md shadow-indigo-500/20 shrink-0">
          <Mic className="w-5 h-5" />
        </div>
        {!collapsed && (
          <div className="flex flex-col min-w-0">
            <span className="font-bold text-lg tracking-tight truncate leading-none text-slate-900 dark:text-white">
              {t('app.title')}
            </span>
            <span className="text-xs text-indigo-500 dark:text-indigo-400 font-medium truncate mt-1">
              {t('app.subtitle')}
            </span>
          </div>
        )}
      </div>

      {/* Navigation Links */}
      <nav className="flex-1 px-3 py-4 space-y-1.5 overflow-y-auto">
        {navItems.map((item) => {
          const Icon = item.icon;
          return (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.to === '/'}
              className={({ isActive }) =>
                `flex items-center gap-3 px-3.5 py-2.5 rounded-lg text-sm font-medium transition-all ${
                  isActive
                    ? 'bg-indigo-600 text-white shadow-sm shadow-indigo-600/30'
                    : theme === 'dark'
                    ? 'text-slate-400 hover:text-slate-100 hover:bg-slate-800/60'
                    : 'text-slate-600 hover:text-slate-900 hover:bg-slate-100'
                }`
              }
              title={collapsed ? item.label : undefined}
            >
              <Icon className="w-5 h-5 shrink-0" />
              {!collapsed && <span className="truncate flex-1">{item.label}</span>}
              {!collapsed && item.badge !== undefined && (
                <span className="px-2 py-0.5 text-xs font-semibold rounded-full bg-amber-500/20 text-amber-400 border border-amber-500/30 animate-pulse">
                  {item.badge}
                </span>
              )}
            </NavLink>
          );
        })}
      </nav>

      {/* Footer Controls: Language, Theme, Collapse */}
      <div className="p-3 border-t border-inherit space-y-2">
        {/* Language Switcher */}
        <button
          type="button"
          onClick={toggleLanguage}
          className={`w-full flex items-center gap-3 px-3 py-2 rounded-lg text-sm font-medium transition-colors ${
            theme === 'dark'
              ? 'hover:bg-slate-800 text-slate-300'
              : 'hover:bg-slate-100 text-slate-700'
          }`}
          title={isRtl ? 'Switch to English' : 'التحويل للعربية'}
        >
          <Languages className="w-4 h-4 shrink-0 text-indigo-400" />
          {!collapsed && (
            <span className="truncate flex-1 text-start">
              {isRtl ? 'English (LTR)' : 'العربية (RTL)'}
            </span>
          )}
        </button>

        {/* Theme Switcher */}
        <button
          type="button"
          onClick={toggleTheme}
          className={`w-full flex items-center gap-3 px-3 py-2 rounded-lg text-sm font-medium transition-colors ${
            theme === 'dark'
              ? 'hover:bg-slate-800 text-slate-300'
              : 'hover:bg-slate-100 text-slate-700'
          }`}
          title={theme === 'dark' ? t('settings.themeLight') : t('settings.themeDark')}
        >
          {theme === 'dark' ? (
            <Sun className="w-4 h-4 shrink-0 text-amber-400" />
          ) : (
            <Moon className="w-4 h-4 shrink-0 text-slate-600" />
          )}
          {!collapsed && (
            <span className="truncate flex-1 text-start">
              {theme === 'dark' ? t('settings.themeLight') : t('settings.themeDark')}
            </span>
          )}
        </button>

        {/* Collapse toggle */}
        <button
          type="button"
          onClick={() => setCollapsed(!collapsed)}
          className={`w-full hidden md:flex items-center justify-center p-2 rounded-lg transition-colors ${
            theme === 'dark'
              ? 'hover:bg-slate-800 text-slate-400'
              : 'hover:bg-slate-100 text-slate-600'
          }`}
          title={collapsed ? t('nav.expand') : t('nav.collapse')}
        >
          {collapsed ? (
            isRtl ? <ChevronLeft className="w-4 h-4" /> : <ChevronRight className="w-4 h-4" />
          ) : (
            isRtl ? <ChevronRight className="w-4 h-4" /> : <ChevronLeft className="w-4 h-4" />
          )}
        </button>
      </div>
    </aside>
  );
};
