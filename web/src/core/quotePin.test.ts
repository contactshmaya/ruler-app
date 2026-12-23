// T-056: the price-screen code per account on the engine (core/quotePin.ts). A fake engine (one account's row, the
// server's wrong-try rule) and a fake device copy; synthetic codes only.
import { describe, expect, it } from 'vitest';
import { EngineError, type QuotePinSet, type QuotePinState } from './cloud';
import { createPinStore, LAST_OK_MS, PinNotSet, type DeviceCopy, type DevicePin, type PinEngine } from './quotePin';
import { afterPinTry, NO_TRIES, pinBlockedMs, type PinTries } from './quoteFlow';

/** One account on a fake engine: its code (a fake keeps it as `h(<code>)`: the same form as the fake device copy), a
 * code id that changes with every new code, the wrong-try count, calls, an outage and a refused login. */
function fakeEngine() {
  let n = 0;
  const e = {
    hash: null as string | null, id: null as string | null, tries: NO_TRIES as PinTries,
    down: false, authGone: false, calls: [] as string[],
    get code() { return e.hash?.slice(2, -1) ?? null; },
    set code(pin: string | null) { e.hash = pin === null ? null : `h(${pin})`; e.id = pin === null ? null : `c${++n}`; },
  };
  const gate = (name: string) => {
    e.calls.push(name);
    if (e.authGone) throw new EngineError('AUTH_EXPIRED', 401);
    if (e.down) throw new EngineError('ENGINE_DOWN', 0);
  };
  const state = (ok: boolean | null = null): QuotePinState =>
    ({ set: e.hash !== null, ok, wait_ms: pinBlockedMs(e.tries, 0), code_id: e.id });
  const engine: PinEngine = {
    quotePin: async () => { gate('get'); return state(); },
    setQuotePin: async (b: QuotePinSet) => {
      gate('put');
      if ('device' in b) {                            // the server rule (cloud/quote_pin.py put_pin)
        if (e.hash === null || (b.base && b.base === e.id)) {
          e.hash = b.device.hash; e.id = `c${++n}`; e.tries = NO_TRIES; return state(true);
        }
        return state(false);
      }
      if (e.hash !== null && b.current !== e.code) return state(false);
      e.code = b.pin; e.tries = NO_TRIES; return state(true);
    },
    verifyQuotePin: async (pin) => {
      gate('verify');
      if (pinBlockedMs(e.tries, 0)) return state(false);
      const ok = e.hash !== null && `h(${pin})` === e.hash;
      e.tries = afterPinTry(e.tries, ok, 0);
      return state(ok);
    },
    deleteQuotePin: async () => { gate('delete'); e.code = null; },
  };
  return { e, engine };
}

function fakeDevice(init: DeviceCopy | null = null) {
  const d = { copy: init, forget: false, writes: 0 };
  const device: DevicePin = {
    read: async () => (d.copy ? { ...d.copy } : null),
    write: async (pin, m) => {
      d.copy = { salt: 's', hash: `h(${pin})`, legacy: false, pending: !!m.pending, base: m.pending ? m.base ?? null : null, codeId: m.codeId ?? null };
      d.writes++;
    },
    mark: async (codeId) => { if (d.copy) d.copy = { ...d.copy, pending: false, base: null, codeId }; },
    check: async (pin) => (d.copy?.hash === `h(${pin})` ? { ok: true } : { ok: false, waitMs: 0 }),
    wait: async () => 0,
    clear: async () => { d.copy = null; },
    forgetPending: async () => d.forget,
    setForgetPending: async (on) => { d.forget = on; },
  };
  return { d, device };
}
const legacy = (pin: string): DeviceCopy => ({ salt: 'abc-salt', hash: `h(${pin})`, legacy: true, pending: false, base: null, codeId: null });
const cache = (pin: string, codeId: string): DeviceCopy => ({ salt: 's', hash: `h(${pin})`, legacy: false, pending: false, base: null, codeId });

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
    const dev = fakeDevice(legacy('2580'));
    const s = createPinStore({ engine, device: dev.device });
    expect(await s.hasPin()).toBe(true);
    expect(e.hash).toBe('h(2580)');                                     // the hash moved, the code was never sent
    expect(dev.d.copy).toMatchObject({ pending: false, codeId: e.id });
  });

  it("a cached copy (written since T-056) never brings back a code forgotten on another device", async () => {
    const { e, engine } = fakeEngine();
    const dev = fakeDevice(cache('2580', 'c9'));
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
    expect(dev.d.copy).toMatchObject({ hash: 'h(2580)', pending: false, codeId: e.id });   // the offline copy follows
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
    const dev = fakeDevice(cache('2580', 'c9'));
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

  // ---------------------------------------------------------------- T-056 r2 (Vera QA 1): offline set / change
  it('a FIRST code set offline is kept pending and reaches the engine at the next online look (no second setup)', async () => {
    const { e, engine } = fakeEngine();
    const dev = fakeDevice();
    const s = createPinStore({ engine, device: dev.device });
    e.down = true;
    expect(await s.hasPin()).toBe(false);
    await s.setPin('2580');                                               // CodeSetup while the engine is down
    expect(dev.d.copy).toMatchObject({ pending: true, base: null });
    expect(await s.checkPin('2580')).toEqual({ ok: true });              // offline: the device copy
    e.down = false;
    expect(await s.hasPin()).toBe(true);                                  // sent, not wiped
    expect(e.hash).toBe('h(2580)');
    expect(dev.d.copy).toMatchObject({ pending: false, codeId: e.id });
    expect(await s.checkPin('2580')).toEqual({ ok: true });
    // a new device knows it too
    expect(await createPinStore({ engine, device: fakeDevice().device }).checkPin('2580')).toEqual({ ok: true });
  });

  it('a code CHANGED offline replaces the code it was changed from at the next online look', async () => {
    const { e, engine } = fakeEngine();
    const dev = fakeDevice();
    const s = createPinStore({ engine, device: dev.device });
    await s.setPin('2580');                                               // online first: the device follows c1
    const c1 = e.id;
    e.down = true;
    expect(await s.checkPin('2580')).toEqual({ ok: true });              // settings: the old code (offline) ...
    await s.setPin('1234');                                               // ... then the new one
    expect(dev.d.copy).toMatchObject({ pending: true, base: c1 });
    e.down = false;
    expect(await s.checkPin('1234')).toEqual({ ok: true });              // synced first, then checked on the engine
    expect(e.code).toBe('1234');
    expect(await s.checkPin('2580')).toEqual({ ok: false, waitMs: 0 });  // the old code is gone
    expect(dev.d.copy).toMatchObject({ pending: false, codeId: e.id });
  });

  it('two offline changes in a row: the last one goes, onto the code the first was made from', async () => {
    const { e, engine } = fakeEngine();
    const dev = fakeDevice();
    const s = createPinStore({ engine, device: dev.device });
    await s.setPin('2580');
    const c1 = e.id;
    e.down = true;
    await s.checkPin('2580'); await s.setPin('1111');
    await s.checkPin('1111'); await s.setPin('2222');
    expect(dev.d.copy).toMatchObject({ pending: true, base: c1, hash: 'h(2222)' });
    e.down = false;
    expect(await s.hasPin()).toBe(true);
    expect(e.code).toBe('2222');
  });

  it('conflict: changed on another device meanwhile – the account code on the engine wins, the offline copy goes', async () => {
    const { e, engine } = fakeEngine();
    const dev = fakeDevice();
    const tablet = createPinStore({ engine, device: dev.device });
    await tablet.setPin('2580');
    e.down = true;
    await tablet.checkPin('2580');
    await tablet.setPin('1234');                                          // offline change on the tablet
    e.down = false;
    const phone = createPinStore({ engine, device: fakeDevice().device });
    expect(await phone.checkPin('2580')).toEqual({ ok: true });
    await phone.setPin('7777');                                           // online change on the phone (old code proven)
    expect(await tablet.hasPin()).toBe(true);
    expect(e.code).toBe('7777');                                          // the engine's code stands
    expect(dev.d.copy).toBeNull();                                        // the tablet's offline copy is not the account's
    expect(await tablet.checkPin('1234')).toEqual({ ok: false, waitMs: 0 });
    expect(await tablet.checkPin('7777')).toEqual({ ok: true });
  });

  it('conflict: a first code set offline never replaces a code the account got meanwhile', async () => {
    const { e, engine } = fakeEngine();
    const dev = fakeDevice();
    const tablet = createPinStore({ engine, device: dev.device });
    e.down = true;
    await tablet.setPin('1234');
    e.down = false;
    await createPinStore({ engine, device: fakeDevice().device }).setPin('5555');   // another device, online
    expect(await tablet.hasPin()).toBe(true);
    expect([e.code, dev.d.copy]).toEqual(['5555', null]);
  });
});
