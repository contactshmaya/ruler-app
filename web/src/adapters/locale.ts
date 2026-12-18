// @NATIVE_MIGRATION locale: navigator.languages (the browser's preferred languages) seeds the first-sign-in country; native: expo-localization getLocales() (regionCode + languageCode).
// The device's preferred language tags, most preferred first (T-018). Only a default: the carpenter confirms it.
export function deviceLocales(): string[] {
  try {
    const list = navigator.languages?.length ? navigator.languages : [navigator.language];
    return list.filter((x): x is string => typeof x === 'string' && x.length > 0);
  } catch {
    return [];
  }
}
