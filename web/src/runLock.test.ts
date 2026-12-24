// T-063 r2 (Vera): one test run per port at a time (scripts/runlock.mjs, used by scripts/smoke.mjs before its port
// check): the lock is taken atomically, a second taker is refused at once with the holder's process id, nothing is
// kept by a refused taker, the lock goes on release, and a lock whose process is gone is taken over.
import { afterEach, describe, expect, it } from 'vitest';
import { holder, takePortLocks, testKit as k } from '../scripts/runlock.mjs';

// lock files only (no socket is bound): ports far from every runner's default, fresh per test
let next = 47000 + (k.pid() % 1000) * 7;
const used: number[] = [];
const fresh = (n: number) => {
  const p = Array.from({ length: n }, () => next++);
  used.push(...p);
  for (const x of p) k.remove(x);
  return p;
};
afterEach(() => { for (const p of used.splice(0)) k.remove(p); });
const idOf = (port: number) => (k.read(port) ?? '').split(' ')[0];

describe('test-run port lock (T-063 r2)', () => {
  it('the first run gets both ports; a second is refused at once and names the holder; release frees them', () => {
    const [a, b] = fresh(2) as [number, number];
    const one = takePortLocks([a, b], 'test');
    expect(one.ok).toBe(true);
    expect(idOf(a)).toBe(String(k.pid()));
    expect(takePortLocks([a, b], 'test')).toEqual({ ok: false, port: a, pid: k.pid() });
    if (one.ok) one.release();
    expect(k.read(a)).toBeNull();
    expect(k.read(b)).toBeNull();
    const three = takePortLocks([a, b], 'test');
    expect(three.ok).toBe(true);
    if (three.ok) three.release();
  });

  it('a run refused on the second port keeps nothing of the first', () => {
    const [a, b] = fresh(2) as [number, number];
    const other = takePortLocks([b], 'other');
    expect(other.ok).toBe(true);
    expect(takePortLocks([a, b], 'test')).toEqual({ ok: false, port: b, pid: k.pid() });
    expect(k.read(a)).toBeNull();
    if (other.ok) other.release();
  });

  it('a lock left by a process that is gone is stale and taken over', () => {
    const [a] = fresh(1) as [number];
    const dead = k.deadPid();
    expect(dead).toBeGreaterThan(0);
    k.write(a, `${dead} smoke 2026-12-24T00:00:00Z\n`);
    expect(holder(a)).toBeNull();
    const got = takePortLocks([a], 'test');
    expect(got.ok).toBe(true);
    expect(idOf(a)).toBe(String(k.pid()));
    if (got.ok) got.release();
  });

  it('a lock still being written (no id yet) counts as held while fresh, as stale when old', () => {
    const [a] = fresh(1) as [number];
    k.write(a, '');
    expect(takePortLocks([a], 'test')).toEqual({ ok: false, port: a, pid: -1 });
    k.age(a, 60_000);
    const got = takePortLocks([a], 'test');
    expect(got.ok).toBe(true);
    if (got.ok) got.release();
  });
});
