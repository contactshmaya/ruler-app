// T-056: the price-screen code per account on the engine (core/quotePin.ts). A fake engine (one account's row, the
// server's wrong-try rule) and a fake device copy; synthetic codes only.
import { describe, expect, it } from 'vitest';
import { EngineError, type QuotePinSet, type QuotePinState } from './cloud';
import { createPinStore, LAST_OK_MS, PinNotSet, type DevicePin, type PinEngine } from './quotePin';
import { afterPinTry, NO_TRIES, pinBlockedMs, type PinTries } from './quoteFlow';

/** One account on a fake engine: the code (plain here, it is a fake), the wrong-try count, calls, and an outage. */
function fakeEngine() {
  const e = {
    code: null as string | null, device: null as { salt: string; hash: string } | null, tries: NO_TRIES as PinTries,
    down: false, authGone: false, calls: [] as string[],
  };
  const gate = (name: string) => {
    e.calls.push(name);
    if (e.authGone) throw new EngineError('AUTH_EXPIRED', 401);
    if (e.down) throw new EngineError('ENGINE_DOWN', 0);
  };
  const state = (ok: boolean | null = null): QuotePinState =>
    ({ set: e.code !== null || e.device !== null, ok, wait_ms: pinBlockedMs(e.tries, 0) });
  const engine: PinEngine = {
    quotePin: async () => { gate('get'); return state(); },
    setQuotePin: async (b: QuotePinSet) => {
      gate('put');
      if ('device' in b) { if (e.code || e.device) return state(false); e.device = b.device; return state(true); }
      if (e.code || e.device) {
        if (b.current !== e.code) return state(false);
      }
      e.code = b.pin; e.device = null; return state(true);
    },
    verifyQuotePin: async (pin) => {
      gate('verify');
      if (pinBlockedMs(e.tries, 0)) return state(false);
      const ok = pin === e.code;
      e.tries = afterPinTry(e.tries, ok, 0);
      return state(ok);
    },
    deleteQuotePin: async () => { gate('delete'); e.code = null; e.device = null; },
  };
  return { e, engine };
}

function fakeDevice(init: { salt: string; hash: string; legacy: boolean } | null = null) {
  const d = { copy: init as { salt: string; hash: string; legacy: boolean } | null, plain: null as string | null, forget: false, writes: 0 };
  const device: DevicePin = {
    read: async () => d.copy,
    write: async (pin) => { d.copy = { salt: 's', hash: `h(${pin})`, legacy: false }; d.plain = pin; d.writes++; },
    check: async (pin) => (d.plain === pin ? { ok: true } : { ok: false, waitMs: 0 }),
    wait: async () => 0,
    clear: async () => { d.copy = null; d.plain = null; },
    forgetPending: async () => d.forget,
    setForgetPending: async (on) => { d.forget = on; },
  };
  return { d, device };
}

describe('price code per account on the engine (T-056)', () => {
  it('a code set once is known after a re-login and on another device (no second setup)', async () => {
    const { e, engine } = fakeEngine();
    const tablet = createPinStore({ engine, device: fakeDevice().device });
    expect(await tablet.hasPin()).toBe(false);
    await tablet.setPin('2580');
    expect(e.code).toBe('2580');
    // a new device (or this one after its storage was cleared): the engine knows the code
    const phone = createPinStore({ engine, device: fakeDevice().device });
    expect(await phone.hasPin()).toBe(true);
    expect(await phone.checkPin('2580')).toEqual({ ok: true });
    expect(await phone.checkPin('1111')).toEqual({ ok: false, waitMs: 0 });
  });

  it('a code set on a device before T-056 moves to the engine once (its hash, never the code)', async () => {
    const { e, engine } = fakeEngine();
    const old = { salt: 'abc-salt', hash: 'f'.repeat(64), legacy: true };
    const s = createPinStore({ engine, device: fakeDevice(old).device });
    expect(await s.hasPin()).toBe(true);
    expect(e.device).toEqual({ salt: 'abc-salt', hash: 'f'.repeat(64) });
    expect(e.code).toBeNull();
    expect(JSON.stringify(e.calls)).not.toContain('2580');
  });

  it("a cached copy (written since T-056) never brings back a code forgotten on another device", async () => {
    const { e, engine } = fakeEngine();
    const dev = fakeDevice({ salt: 's', hash: 'h(2580)', legacy: false });
    const s = createPinStore({ engine, device: dev.device });
    expect(await s.hasPin()).toBe(false);
    expect(e.calls).not.toContain('put');
    expect(dev.d.copy).toBeNull();                                    // the stale cache is gone
  });

  it('wrong tries wait on the engine (a new device does not reset them)', async () => {
    const { e, engine } = fakeEngine();
    e.code = '2580';
    const s = createPinStore({ engine, device: fakeDevice().device });
    for (let i = 0; i < 4; i++) expect((await s.checkPin('0000')).ok).toBe(false);
    expect(await s.checkPin('0000')).toEqual({ ok: false, waitMs: 30_000 });
    const other = createPinStore({ engine, device: fakeDevice().device });
    expect(await other.pinWait()).toBe(30_000);
  });

  it('offline: the device copy stands in; back online the engine is the truth again', async () => {
    const { e, engine } = fakeEngine();
    const dev = fakeDevice();
    const s = createPinStore({ engine, device: dev.device });
    await s.setPin('2580');
    expect(dev.d.plain).toBe('2580');                                  // the offline copy follows
    e.down = true;
    expect(await s.hasPin()).toBe(true);
    expect(await s.checkPin('2580')).toEqual({ ok: true });
    expect((await s.checkPin('1234')).ok).toBe(false);
    e.down = false;
    expect(await s.checkPin('2580')).toEqual({ ok: true });
  });

  it('changing the code: the old one proves it to the engine (kept in memory a few minutes only)', async () => {
    const { e, engine } = fakeEngine();
    e.code = '2580';
    let t = 1_000;
    const s = createPinStore({ engine, device: fakeDevice().device, now: () => t });
    await expect(s.setPin('1234')).rejects.toBeInstanceOf(PinNotSet);   // no old code: the engine refuses
    expect(e.code).toBe('2580');
    expect(await s.checkPin('2580')).toEqual({ ok: true });
    t += LAST_OK_MS + 1;
    await expect(s.setPin('1234')).rejects.toBeInstanceOf(PinNotSet);   // too late
    expect(await s.checkPin('2580')).toEqual({ ok: true });
    await s.setPin('1234');
    expect(e.code).toBe('1234');
  });

  it('forgot: gone on the engine and the device; offline it is removed at the next look', async () => {
    const { e, engine } = fakeEngine();
    e.code = '2580';
    const dev = fakeDevice({ salt: 's', hash: 'h(2580)', legacy: false });
    const s = createPinStore({ engine, device: dev.device });
    e.down = true;
    await s.clearPin();
    expect([dev.d.copy, dev.d.forget, e.code]).toEqual([null, true, '2580']);
    expect(await s.hasPin()).toBe(false);                               // offline: not offered
    e.down = false;
    expect(await s.hasPin()).toBe(false);                               // the mark removed it on the engine first
    expect([e.code, dev.d.forget]).toEqual([null, false]);
  });

  it('a refused login is thrown (the gate goes to the email login), never read as "no code"', async () => {
    const { e, engine } = fakeEngine();
    e.code = '2580';
    e.authGone = true;
    const s = createPinStore({ engine, device: fakeDevice().device });
    await expect(s.hasPin()).rejects.toMatchObject({ reason: 'AUTH_EXPIRED' });
    await expect(s.checkPin('2580')).rejects.toMatchObject({ reason: 'AUTH_EXPIRED' });
  });
});
