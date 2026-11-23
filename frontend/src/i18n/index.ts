import i18n from 'i18next';
import { initReactI18next } from 'react-i18next';
import ar from './ar.json';
import en from './en.json';

const STORAGE_KEY = 'mixnote_lang';
const savedLang = localStorage.getItem(STORAGE_KEY) || 'ar'; // Arabic default

i18n.use(initReactI18next).init({
  resources: {
    ar: { translation: ar },
    en: { translation: en },
  },
  lng: savedLang,
  fallbackLng: 'ar',
  interpolation: {
    escapeValue: false,
  },
});

export function updateDocumentDirection(lang: string) {
  const dir = lang === 'ar' ? 'rtl' : 'ltr';
  document.documentElement.dir = dir;
  document.documentElement.lang = lang;
  localStorage.setItem(STORAGE_KEY, lang);
}

// Set initial direction
updateDocumentDirection(savedLang);

i18n.on('languageChanged', (lng) => {
  updateDocumentDirection(lng);
});

export default i18n;
