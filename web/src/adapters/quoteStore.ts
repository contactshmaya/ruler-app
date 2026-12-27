// @NATIVE_MIGRATION storage: localStorage + crypto.subtle (SHA-256 of the price-screen code) for quote settings, job quotes, the kitchen's unsynced copy (T-042) and the code; native: the engine routes below with SecureStore for the code.
// STUB (T-016b): the engine has no routes for these yet. Needed (engine API v1, RLS, cross-user test):
//   GET/PUT  /me/quote-settings          – the carpenter's pricing defaults (no client policy on other users' rows)
//   GET/PUT  /projects/{id}/quote        – the job's quote (scales, lines, discount, measures)
//   POST     /projects/{id}/quote/sign   – the signed snapshot (time-stamped on the server; e-signature not yet legal-checked)
//   (T-056: the price-screen code now lives on the engine, /me/quote-pin – core/quotePin.ts; the device keeps its
//   offline copy here)
// Until then everything stays on this device for this login only (key prefix = the login's user id).
// D-201: logout, expiry and an engine refusal keep everything (job quotes whole, customer name and signature included,
// settings, the code's salted hash) for the next login of the same user; another login reads only its own prefix. The
// account delete removes this login's job quotes (forgetJobs) and then every key of the login. Wrong codes are counted under the same prefix, so a reload does not reset the wait.
import { afterPinTry, NO_TRIES, pinBlockedMs, type JobQuote, type PinTries, type QuoteSettings } from '../core/quoteFlow';
import type { KitchenDraft, QuoteBackend } from '../core/quoteStore';
import { createPinStore, type DevicePin, type DevicePinMark, type PinEngine } from '../core/quotePin';

/** T-056 r2: the stored marks of a device copy (v 2 = written since the engine keeps the code). */
const markOf = (m: DevicePinMark) => ({ v: 2, ...(m.pending ? { pending: 1, ...(m.base ? { base: m.base } : {}) } : {}),
  ...(m.codeId ? { id: m.codeId } : {}) });
import { orphanQuoteKey } from '../core/account';
import { readLook } from '../core/setupSteps';
import { deviceKv, deviceKvSave, lastLogin, noteLogin } from './storage';

async function sha256(text: string): Promise<string> {
  const d = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text));
  return [...new Uint8Array(d)].map((b) => b.toString(16).padStart(2, '0')).join('');
}

const read = <T,>(k: string): T | null => {
  try { const v = deviceKv.get(k); return v ? (JSON.parse(v) as T) : null; } catch { return null; }
};

/** T-056: `engine` given → the price-screen code lives on the engine per account (core/quotePin.ts) and the device
 * keeps only its offline copy; without it (tests, the old stub) everything stays on the device as before. */
export function createDeviceQuoteBackend(user: () => Promise<string | null>, engine?: PinEngine): QuoteBackend {
  // T-035 item 1: with no login active a save is tied to the device's last login (`ruler.quote.none.<id>.`) and moves
  // into that account's prefix at its next login (noteLogin, also called by the shell at every login). The first use
  // after a login moves them here too, so no read under a login comes before its orphans are in.
  let adoptedFor: string | null = null;
  const key = async (k: string) => {
    const u = await user();
    if (!u) { adoptedFor = null; return orphanQuoteKey(lastLogin(), k); }
    if (adoptedFor !== u) { noteLogin(u); adoptedFor = u; }
    return `ruler.quote.${u}.${k}`;
  };
  const devicePin = {
    hasPin: async () => !!deviceKv.get(await key('pin')),
    async setPin(pin: string, cache?: DevicePinMark) {
      const salt = crypto.randomUUID();
      // T-056: a copy written since the engine keeps the code is marked (v 2) with the engine code it follows (`id`), or
      // as `pending` (set / changed offline, `base` = the code it changes): only legacy and pending copies move there
      deviceKv.set(await key('pin'), JSON.stringify({ salt, hash: await sha256(`${salt}:${pin}`), ...(cache ? markOf(cache) : {}) }));
      deviceKv.set(await key('pinTries'), JSON.stringify(NO_TRIES));
    },
    async checkPin(pin: string) {
      const tk = await key('pinTries');
      const tries = read<PinTries>(tk) ?? NO_TRIES;
      const wait = pinBlockedMs(tries, Date.now());
      if (wait) return { ok: false as const, waitMs: wait };
      const p = read<{ salt: string; hash: string }>(await key('pin'));
      const ok = !!p && (await sha256(`${p.salt}:${pin}`)) === p.hash;
      const next = afterPinTry(tries, ok, Date.now());
      deviceKv.set(tk, JSON.stringify(next));
      return ok ? { ok: true as const } : { ok: false as const, waitMs: pinBlockedMs(next, Date.now()) };
    },
    pinWait: async () => pinBlockedMs(read<PinTries>(await key('pinTries')) ?? NO_TRIES, Date.now()),
    clearPin: async () => deviceKv.set(await key('pin'), ''),
  };
  const device: DevicePin = {
    async read() {
      const p = read<{ salt?: unknown; hash?: unknown; v?: unknown; pending?: unknown; base?: unknown; id?: unknown }>(await key('pin'));
      if (!p || typeof p.salt !== 'string' || typeof p.hash !== 'string') return null;
      return { salt: p.salt, hash: p.hash, legacy: p.v !== 2, pending: p.pending === 1,
        base: typeof p.base === 'string' ? p.base : null, codeId: typeof p.id === 'string' ? p.id : null };
    },
    write: (pin, mark) => devicePin.setPin(pin, mark),
    async mark(codeId) {                              // T-056 r2: the pending copy reached the engine
      const k = await key('pin');
      const p = read<Record<string, unknown>>(k);
      if (p && typeof p.salt === 'string') deviceKv.set(k, JSON.stringify({ salt: p.salt, hash: p.hash, ...markOf({ codeId }) }));
    },
    check: (pin) => devicePin.checkPin(pin),
    wait: () => devicePin.pinWait(),
    clear: () => devicePin.clearPin(),
    forgetPending: async () => deviceKv.get(await key('pinForget')) === '1',
    setForgetPending: async (on) => { const k = await key('pinForget'); if (on) deviceKv.set(k, '1'); else deviceKv.del(k); },
  };
  const pins = engine ? createPinStore({ engine, device }) : devicePin;
  return {
    loadSettings: async () => read<QuoteSettings>(await key('settings')),
    saveSettings: async (s) => deviceKvSave(await key('settings'), JSON.stringify(s)),   // T-019 r7: a failure is shown
    loadJob: async (job) => read<JobQuote>(await key(`job.${job}`)),
    saveJob: async (job, q) => deviceKvSave(await key(`job.${job}`), JSON.stringify(q)),
    hasPin: () => pins.hasPin(),
    setPin: (pin) => pins.setPin(pin),
    checkPin: (pin) => pins.checkPin(pin),
    pinWait: () => pins.pinWait(),
    clearPin: () => pins.clearPin(),
    forgetJob: async (job) => { deviceKv.del(await key(`job.${job}`)); deviceKv.del(await key(`kitchen.${job}`)); deviceKv.del(await key(`look.${job}`)); },   // T-025 (+ T-042 kitchen copy)
    // T-042 (Q6): the kitchen's device copy until the engine has it (same login prefix: the account delete removes it;
    // T-042 P1b, §6a: the login's end removes it too – ui/quote/deps.ts forgetKitchenCopiesHere)
    loadKitchenDraft: async (job) => read<KitchenDraft>(await key(`kitchen.${job}`)),
    saveKitchenDraft: async (job, k) => deviceKvSave(await key(`kitchen.${job}`), JSON.stringify(k)),
    forgetKitchenDraft: async (job) => deviceKv.del(await key(`kitchen.${job}`)),
    // T-123: the job's door style and colour from the job setup (same login prefix: the account delete removes it)
    loadJobLook: async (job) => { const v = read<unknown>(await key(`look.${job}`)); return v === null ? null : readLook(v); },
    saveJobLook: async (job, look) => deviceKvSave(await key(`look.${job}`), JSON.stringify(look)),
    async forgetJobs() {
      const prefix = await key('job.');
      try {
        const gone: string[] = [];
        for (let i = 0; i < localStorage.length; i++) { const k = localStorage.key(i); if (k?.startsWith(prefix)) gone.push(k); }
        gone.forEach((k) => localStorage.removeItem(k));
      } catch { /* storage blocked: nothing was kept */ }
    },
  };
}
