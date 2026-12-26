// @NATIVE_MIGRATION motion: window.matchMedia('(prefers-reduced-motion: reduce)') tells whether to flash or show a still outline (T-121); native: AccessibilityInfo.isReduceMotionEnabled().
// The device's "reduce motion" setting. No window (markup tests): motion allowed.
export function reducedMotion(): boolean {
  try {
    return typeof window !== 'undefined' && !!window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
  } catch {
    return false;
  }
}
