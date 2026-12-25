// T-094 follow-up: a screen change made while the app starts is not lost. The app shell reads the route when it first
// draws and subscribes to route changes a moment later (after the draw); a change in between (a quick tap, back, or a
// link set while the app loads) must still reach the screen, so the screen never stays on a route the address no
// longer names. Node test: a minimal window stand-in (location.hash + hashchange), no DOM.
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import type { Route } from '../core/shell';
import { currentRoute, onRoute } from './nav';

type Listener = () => void;
const JOB = '0f28c898-a253-4555-aeab-5516e0ce0909';

function fakeWindow(hash: string) {
  const listeners = new Set<Listener>();
  const w = {
    location: { hash, pathname: '/app' },
    addEventListener: (t: string, f: Listener) => { if (t === 'hashchange') listeners.add(f); },
    removeEventListener: (t: string, f: Listener) => { if (t === 'hashchange') listeners.delete(f); },
    /** the browser's hashchange: the new hash, then the event to whoever is listening now */
    setHash(h: string) { w.location.hash = h; for (const f of [...listeners]) f(); },
    listeners,
  };
  return w;
}

const g = globalThis as unknown as { window?: unknown };
let saved: unknown;
beforeEach(() => { saved = g.window; });
afterEach(() => { g.window = saved; });

describe('route subscription (adapters/nav)', () => {
  it('a route change between the first draw and the subscription reaches the screen', () => {
    const w = fakeWindow('#/jobs');
    g.window = w;
    const shown = currentRoute();                     // the first draw: the job list
    w.setHash(`#/jobs/${JOB}/processing`);            // the change lands before anyone listens
    const got: Route[] = [];
    const off = onRoute((r) => got.push(r), shown);
    expect(got).toEqual([{ name: 'processing', job: JOB }]);
    off();
  });

  it('no extra call when nothing changed before the subscription; later changes and the unsubscribe work', () => {
    const w = fakeWindow(`#/jobs/${JOB}/processing`);
    g.window = w;
    const got: Route[] = [];
    const off = onRoute((r) => got.push(r), currentRoute());
    expect(got).toEqual([]);
    w.setHash('#/jobs');
    expect(got).toEqual([{ name: 'jobs' }]);
    off();
    expect(w.listeners.size).toBe(0);
    w.setHash(`#/jobs/${JOB}/processing`);
    expect(got).toHaveLength(1);
  });
});
