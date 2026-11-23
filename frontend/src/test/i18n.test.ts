import { describe, it, expect, beforeEach } from 'vitest';
import i18n, { updateDocumentDirection } from '../i18n';

describe('i18n & Direction Configuration', () => {
  beforeEach(() => {
    localStorage.clear();
  });

  it('defaults to Arabic as required by specifications', () => {
    expect(i18n.language).toBe('ar');
    expect(document.documentElement.dir).toBe('rtl');
    expect(document.documentElement.lang).toBe('ar');
  });

  it('updates HTML direction attribute to ltr when switching to English', () => {
    i18n.changeLanguage('en');
    updateDocumentDirection('en');
    expect(document.documentElement.dir).toBe('ltr');
    expect(document.documentElement.lang).toBe('en');
    expect(localStorage.getItem('mixnote_lang')).toBe('en');
  });

  it('updates HTML direction attribute back to rtl when switching to Arabic', () => {
    i18n.changeLanguage('ar');
    updateDocumentDirection('ar');
    expect(document.documentElement.dir).toBe('rtl');
    expect(document.documentElement.lang).toBe('ar');
    expect(localStorage.getItem('mixnote_lang')).toBe('ar');
  });

  it('contains expected translation keys for Studio', () => {
    expect(i18n.t('app.title')).toBe('MixNote');
    expect(i18n.t('nav.dashboard')).toBe('لوحة التحكم');
    expect(i18n.t('upload.title')).toBe('رفع تسجيل صوتي أو مرئي');
    expect(i18n.t('export.docx')).toContain('Word');
  });
});
