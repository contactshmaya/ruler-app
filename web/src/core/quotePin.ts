// T-056: the price-screen code (D-131) per carpenter ACCOUNT, kept hashed on the engine (/api/v1/me/quote-pin), so a
// re-login, another tablet, another browser or a cleared device never asks for a new code. No DOM: the engine client
// and the device copy are injected (adapters/quoteStore.ts).
//
// - The engine is the truth: whether a code exists, the check, the wrong-try wait (counted there, so a reload or
//   another device does not reset it).
// - The device keeps a salted copy of the code only as the offline fallback (no connection / engine down): it is
//   written after each right code and each set. With no connection the device copy is checked, with its own wait.
// - A code set on this device before T-056 (device copy, none on the engine) moves to the engine once, as its salted
//   hash – never the code itself – so a carpenter who set one is not asked again. Copies written since T-056 are
//   caches and never move (a code forgotten on another device stays gone; the stale cache is removed).
// - "Forgot" removes the code on the engine (or, offline, marks it to be removed at the next look) and on the device.
// - A refusal of the login (expired, invalid) is thrown: the gate sends the carpenter to the email login and the app
//   comes back to the same screen after it.
import { EngineError, type CloudClient } from './cloud';
import type { PinCheck } from './quoteFlow';

export interface DevicePin {
  /** The device copy: salt + sha256("<salt>:<code>"), or null. `legacy`: set on this device before T-056 (the only
   * kind that ever moves to the engine; a copy written since is a cache of the engine's code and never does, so a
   * code "forgotten" on another device does not come back from this one). */
  read(): Promise<DeviceCopy | null>;
  /** Keep this code as the device copy (new salt) and clear the device's wrong-try count. `mark`: which engine code it
   * follows, or that it is pending (set / changed offline, waiting for the engine). */
  write(pin: string, mark: DevicePinMark): Promise<void>;
  /** T-056 r2: the pending copy reached the engine: now a cache of the engine code `codeId`. */
  mark(codeId: string | null): Promise<void>;
  /** Offline check against the device copy, counted on the device (core/quoteFlow afterPinTry). */
  check(pin: string): Promise<PinCheck>;
  wait(): Promise<number>;
  clear(): Promise<void>;
  /** "Forgot" while offline: remove the engine's code at the next look. */
  forgetPending(): Promise<boolean>;
  setForgetPending(on: boolean): Promise<void>;
}

/** T-056 r2: `pending` = set or changed while offline and not on the engine yet (sent at the next online look, never
 * wiped before); `base` = the engine code (`code_id`) an offline CHANGE was made from (none: a first code). */
export interface DevicePinMark { codeId?: string | null; pending?: boolean; base?: string | null }
export interface DeviceCopy { salt: string; hash: string; legacy: boolean; pending: boolean; base: string | null; codeId: string | null }

export type PinEngine = Pick<CloudClient, 'quotePin' | 'setQuotePin' | 'verifyQuotePin' | 'deleteQuotePin'>;

/** No answer from the engine (no connection, engine down, 5xx): the device copy stands in. A refusal of the login or
 * of the request is not offline and is thrown. */
export function pinOffline(e: unknown): boolean {
  if (!(e instanceof EngineError)) return true;
  return e.status === 0 || e.status >= 500 || e.reason === 'ENGINE_DOWN';
}

/** The old code, kept in memory for this long after a right check, so "change code" in settings (old code, then the
 * new one twice) can prove it to the engine. */
export const LAST_OK_MS = 5 * 60 * 1000;

export interface PinStore {
  hasPin(): Promise<boolean>;
  setPin(pin: string): Promise<void>;
  checkPin(pin: string): Promise<PinCheck>;
  pinWait(): Promise<number>;
  clearPin(): Promise<void>;
}

export class PinNotSet extends Error { constructor() { super('PIN_NOT_SET'); } }

export function createPinStore(d: { engine: PinEngine; device: DevicePin; now?: () => number }): PinStore {
  const now = d.now ?? (() => Date.now());
  let lastOk: { pin: string; at: number } | null = null;

  async function flushForget(): Promise<void> {
    if (!(await d.device.forgetPending())) return;
    await d.engine.deleteQuotePin();                  // throws when still offline: the mark stays
    await d.device.setForgetPending(false);
  }

  /** The engine's state, after sending a code set or changed offline (pending) and moving a pre-T-056 device code in.
   * T-056 r2 rule – the account's code on the engine wins: a pending FIRST code goes in only if the account still has
   * none; a pending CHANGE replaces only the code it was made from (`base`). If the code changed on the engine meanwhile
   * (another device, with the old code proven to the engine), the engine's code stands and this device's offline copy
   * goes: an offline device can't overrule a change the engine checked. A "forgot" elsewhere (no code left) takes the
   * offline code. */
  async function engineState() {
    await flushForget();
    const dev = await d.device.read();
    if (dev?.pending) {
      const r = await d.engine.setQuotePin({ device: { salt: dev.salt, hash: dev.hash }, ...(dev.base ? { base: dev.base } : {}) });
      if (r.ok) await d.device.mark(r.code_id ?? null);
      else await d.device.clear();                   // another code stands: this copy is not the account's
      return r;
    }
    let st = await d.engine.quotePin();
    if (!st.set) {
      if (dev?.legacy) {
        st = await d.engine.setQuotePin({ device: { salt: dev.salt, hash: dev.hash } });
        if (st.ok) await d.device.mark(st.code_id ?? null);
      } else if (dev) await d.device.clear();        // a cache of a code the account no longer has
    }
    return st;
  }

  return {
    async hasPin() {
      try {
        return (await engineState()).set;
      } catch (e) {
        if (!pinOffline(e)) throw e;
        const dev = await d.device.read();
        return !!dev && (dev.pending || !(await d.device.forgetPending()));
      }
    },
    async setPin(pin) {
      const fresh = lastOk && now() - lastOk.at < LAST_OK_MS ? lastOk.pin : undefined;
      try {
        await flushForget();
        const dev = await d.device.read();
        if (dev?.pending) await engineState();       // an older offline code first, so this one is the last
        const st = await d.engine.setQuotePin(fresh ? { pin, current: fresh } : { pin });
        if (!st.ok) throw new PinNotSet();
        lastOk = null;
        await d.device.write(pin, { codeId: st.code_id });
        return;
      } catch (e) {
        if (e instanceof PinNotSet || !pinOffline(e)) throw e;
      }
      // T-056 r2 (Vera QA 1): offline – kept as PENDING and sent at the next online look (engineState), never wiped
      // before. A change remembers the engine code it changes (`base`); a copy still pending keeps its own base.
      const dev = await d.device.read();
      const base = dev?.pending ? dev.base : dev?.codeId ?? null;
      lastOk = null;
      await d.device.write(pin, { pending: true, base });
    },
    async checkPin(pin) {
      let st;
      try {
        st = await engineState();
        if (st.set) st = await d.engine.verifyQuotePin(pin);
      } catch (e) {
        if (!pinOffline(e)) throw e;
        const r = await d.device.check(pin);
        if (r.ok) lastOk = { pin, at: now() };
        return r;
      }
      if (st.ok) {
        lastOk = { pin, at: now() };
        await d.device.write(pin, { codeId: st.code_id });   // the offline copy follows the engine's code
        return { ok: true };
      }
      return { ok: false, waitMs: Math.max(0, st.wait_ms) };
    },
    async pinWait() {
      try {
        return Math.max(0, (await d.engine.quotePin()).wait_ms);
      } catch (e) {
        if (!pinOffline(e)) throw e;
        return d.device.wait();
      }
    },
    async clearPin() {
      lastOk = null;
      await d.device.clear();
      try {
        await d.engine.deleteQuotePin();
        await d.device.setForgetPending(false);
      } catch {
        // offline, or the login already ended: removed at the next look (after the email login, before the new code)
        await d.device.setForgetPending(true);
      }
    },
  };
}
