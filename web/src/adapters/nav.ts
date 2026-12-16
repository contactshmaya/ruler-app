// @NATIVE_MIGRATION navigation: window.location.hash + hashchange for the app's screens; native: React Navigation stack.
import { parseRoute, routeHash, type Route } from '../core/shell';

export const currentRoute = (): Route => parseRoute(window.location.hash);

export function go(r: Route) {
  const h = routeHash(r);
  if (window.location.hash !== h) window.location.hash = h;
}

export function onRoute(cb: (r: Route) => void): () => void {
  const f = () => cb(currentRoute());
  window.addEventListener('hashchange', f);
  return () => window.removeEventListener('hashchange', f);
}

/** Which app this page is: the local map editor (/) or the cloud app shell (/app). */
export const isShellPage = () => window.location.pathname.replace(/\/+$/, '').endsWith('/app');
