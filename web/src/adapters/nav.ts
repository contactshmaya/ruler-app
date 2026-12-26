// @NATIVE_MIGRATION navigation: window.location.hash + hashchange for the app's screens, history.replaceState for the production /app entry, document.querySelector + scrollIntoView for the summary bar's "to the list" on the same screen (T-122); native: React Navigation stack + ScrollView.scrollTo.
import { parseRoute, routeHash, type Route } from '../core/shell';
import { entryFor, isShellPath, type Entry } from '../core/entry';

export const currentRoute = (): Route => parseRoute(window.location.hash);

export function go(r: Route) {
  const h = routeHash(r);
  if (window.location.hash !== h) window.location.hash = h;
}

/** Route changes from now on. `shown` is the route the caller drew with: a screen reads the route when it first draws
 *  and subscribes a moment later (after the draw), so a change in between (a quick tap, back, a link set while the app
 *  starts) is handed over at once instead of being lost, and the screen never stays on a route the address left. */
export function onRoute(cb: (r: Route) => void, shown: Route): () => void {
  const f = () => cb(currentRoute());
  window.addEventListener('hashchange', f);
  if (routeHash(currentRoute()) !== routeHash(shown)) f();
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

/** T-122: the summary bar's "to the list" when the list is on this screen: scroll the element marked
 *  `data-quote-list` into view. False when there is none. */
export function showQuoteList(): boolean {
  const el = document.querySelector('[data-quote-list]');
  if (!el) return false;
  el.scrollIntoView({ block: 'start', behavior: 'smooth' });
  return true;
}
