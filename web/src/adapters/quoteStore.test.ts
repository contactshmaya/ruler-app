// The device stub for quote data (T-016b): wrong-code limit, logout and per-login keys. localStorage is a stub here.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { PIN_FREE_TRIES, PIN_MAX_WAIT_MS, afterPinTry, NO_TRIES, pinBlockedMs, pinWaitMs } from '../core/quoteFlow';
import { createDeviceQuoteBackend } from './quoteStore';

const mem = new Map<string, string>();
const ls = {
  get length() { return mem.size; },
  key: (i: number) => [...mem.keys()][i] ?? null,
  getItem: (k: string) => mem.get(k) ?? null,
  setItem: (k: string, v: string) => void mem.set(k, v),
  removeItem: (k: string) => void mem.delete(k),
};

describe('wrong-code limit (core)', () => {
  it('free tries, then a growing wait up to the cap; a right code clears it', () => {
    expect(pinWaitMs(PIN_FREE_TRIES - 1)).toBe(0);
    expect(pinWaitMs(PIN_FREE_TRIES)).toBe(30_000);
    expect(pinWaitMs(PIN_FREE_TRIES + 1)).toBe(60_000);
    expect(pinWaitMs(PIN_FREE_TRIES + 20)).toBe(PIN_MAX_WAIT_MS);
    let t = NO_TRIES;
    for (let i = 0; i < PIN_FREE_TRIES; i++) t = afterPinTry(t, false, 1000);
    expect(pinBlockedMs(t, 1000)).toBe(30_000);
    expect(pinBlockedMs(t, 31_000)).toBe(0);
    expect(afterPinTry(t, true, 31_000)).toEqual(NO_TRIES);
  });
});

describe('device quote backend', () => {
  let user: string | null = 'u1';
  beforeEach(() => { mem.clear(); user = 'u1'; vi.stubGlobal('localStorage', ls); });
  afterEach(() => { vi.unstubAllGlobals(); vi.useRealTimers(); });
  const b = createDeviceQuoteBackend(async () => user);

  it('the code: hashed (never stored as typed), checked, wrong codes shut the pad and a reload does not reset it', async () => {
    await b.setPin('4321');
    expect([...mem.values()].some((v) => v.includes('4321'))).toBe(false);
    expect(await b.checkPin('4321')).toEqual({ ok: true });
    for (let i = 1; i < PIN_FREE_TRIES; i++) expect(await b.checkPin('0000')).toEqual({ ok: false, waitMs: 0 });
    const last = await b.checkPin('0000');
    expect(last.ok).toBe(false);
    expect(!last.ok && last.waitMs).toBeGreaterThan(0);
    // shut: even the right code is not checked now, and a new backend (reload) still waits
    expect((await b.checkPin('4321')).ok).toBe(false);
    expect(await createDeviceQuoteBackend(async () => 'u1').pinWait()).toBeGreaterThan(0);
    // another login on the device has its own count
    user = 'u2';
    expect(await b.pinWait()).toBe(0);
  });

  it('account delete (forgetJobs) removes this login\'s job quotes only; settings and the code stay (logout keeps all, D-201)', async () => {
    await b.saveSettings({ business: 'B' } as never);
    await b.setPin('1111');
    await b.saveJob('j1', { signed: { name: 'N' } } as never);
    await b.saveJob('j2', {} as never);
    user = 'u2';
    await b.saveJob('j1', {} as never);
    user = 'u1';
    await b.forgetJobs();
    expect(await b.loadJob('j1')).toBeNull();
    expect(await b.loadJob('j2')).toBeNull();
    expect(await b.loadSettings()).toEqual({ business: 'B' });
    expect(await b.hasPin()).toBe(true);
    user = 'u2';
    expect(await b.loadJob('j1')).toEqual({});
  });
});

// T-056 r2 (Vera QA 1): with the engine, a code set offline is stored on the device as PENDING (never as typed) and
// survives a reload of the backend until the engine has it; then it is a plain cache of the engine's code.
describe('device quote backend with the engine (T-056 r2)', () => {
  beforeEach(() => { mem.clear(); vi.stubGlobal('localStorage', ls); });
  afterEach(() => { vi.unstubAllGlobals(); });

  it('offline set: pending on the device (hashed), sent with the next online look, then marked as synced', async () => {
    const { EngineError } = await import('../core/cloud');
    let down = true;
    const puts: unknown[] = [];
    const engine = {
      quotePin: async () => { if (down) throw new EngineError('ENGINE_DOWN', 0); return { set: puts.length > 0, ok: null, wait_ms: 0, code_id: puts.length ? 'c1' : null }; },
      setQuotePin: async (b: unknown) => { if (down) throw new EngineError('ENGINE_DOWN', 0); puts.push(b); return { set: true, ok: true, wait_ms: 0, code_id: 'c1' }; },
      verifyQuotePin: async () => ({ set: true, ok: true, wait_ms: 0, code_id: 'c1' }),
      deleteQuotePin: async () => undefined,
    };
    await createDeviceQuoteBackend(async () => 'u1', engine).setPin('4321');
    const stored = () => JSON.parse(mem.get('ruler.quote.u1.pin')!) as Record<string, unknown>;
    expect(stored()).toMatchObject({ v: 2, pending: 1 });
    expect(mem.get('ruler.quote.u1.pin')).not.toContain('4321');
    const again = createDeviceQuoteBackend(async () => 'u1', engine);   // a reload: still pending, still a code here
    expect(await again.hasPin()).toBe(true);
    down = false;
    expect(await again.hasPin()).toBe(true);
    expect(puts).toEqual([{ device: { salt: stored().salt, hash: stored().hash } }]);
    expect(stored()).toEqual({ salt: stored().salt, hash: stored().hash, v: 2, id: 'c1' });
  });
});
