// @NATIVE_MIGRATION zoom: window wheel / Safari gesture events (block browser page zoom outside the photo, D-80); native: not needed (no page zoom in a native app)
/** Stop the browser zooming the whole page (Ctrl + wheel, trackpad pinch, Safari pinch). The photo canvas zooms itself. */
export function blockPageZoom(): () => void {
  const wheel = (e: WheelEvent) => { if (e.ctrlKey) e.preventDefault(); };
  const gesture = (e: Event) => e.preventDefault();
  window.addEventListener('wheel', wheel, { passive: false });
  for (const n of ['gesturestart', 'gesturechange', 'gestureend']) document.addEventListener(n, gesture, { passive: false });
  return () => {
    window.removeEventListener('wheel', wheel);
    for (const n of ['gesturestart', 'gesturechange', 'gestureend']) document.removeEventListener(n, gesture);
  };
}
