// @NATIVE_MIGRATION navigation: sets <html dir/lang> for RTL; native: I18nManager.forceRTL + app restart.
import i18next from 'i18next';
import { initReactI18next } from 'react-i18next';
import he from '../../messages/he.json';
import en from '../../messages/en.json';

export type Lang = 'he' | 'en';

void i18next.use(initReactI18next).init({
  resources: { he: { translation: he }, en: { translation: en } },
  lng: 'he',               // Hebrew is the default (app-CLAUDE §6)
  fallbackLng: false,      // a missing key shows as the key (and the i18n test fails), never silently English
  interpolation: { escapeValue: false },
});

export function setLang(l: Lang) {
  void i18next.changeLanguage(l);
  document.documentElement.lang = l;
  document.documentElement.dir = l === 'he' ? 'rtl' : 'ltr';
}

export default i18next;
