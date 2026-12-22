// @NATIVE_MIGRATION navigation: window.location.hash + hashchange for the app's screens, history.replaceState for the production /app entry; native: React Navigation stack.
import { parseRoute, routeHash, type Route } from '../core/shell';
import { entryFor, isShellPath, type Entry } from '../core/entry';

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
export const isShellPage = () => isShellPath(window.location.pathname);

/** T-038: which app this page load shows (core/entry.ts); in a production build a path other than /app is replaced
 *  by /app (hash kept) without a new history entry, before anything renders. */
export function pageEntry(production: boolean): Entry {
  const e = entryFor({ production, pathname: window.location.pathname, hash: window.location.hash });
  if (e.redirect) window.history.replaceState(window.history.state, '', e.redirect);
  return e;
}
