// @NATIVE_MIGRATION storage: localStorage + crypto.subtle (SHA-256 of the price-screen code) for quote settings, job quotes, the kitchen's unsynced copy (T-042) and the code; native: the engine routes below with SecureStore for the code.
// STUB (T-016b): the engine has no routes for these yet. Needed (engine API v1, RLS, cross-user test):
//   GET/PUT  /me/quote-settings          – the carpenter's pricing defaults (no client policy on other users' rows)
//   GET/PUT  /projects/{id}/quote        – the job's quote (scales, lines, discount, measures)
//   POST     /projects/{id}/quote/sign   – the signed snapshot (time-stamped on the server; e-signature not yet legal-checked)
//   POST     /me/quote-pin, /me/quote-pin/verify – the price-screen code, kept hashed on the server
// Until then everything stays on this device for this login only (key prefix = the login's user id).
// D-201: logout, expiry and an engine refusal keep everything (job quotes whole, customer name and signature included,
// settings, the code's salted hash) for the next login of the same user; another login reads only its own prefix. The
// account delete removes this login's job quotes (forgetJobs) and then every key of the login. Wrong codes are counted under the same prefix, so a reload does not reset the wait.
import { afterPinTry, NO_TRIES, pinBlockedMs, type JobQuote, type PinTries, type QuoteSettings } from '../core/quoteFlow';
import type { KitchenDraft, QuoteBackend } from '../core/quoteStore';
import { orphanQuoteKey } from '../core/account';
import { deviceKv, deviceKvSave, lastLogin, noteLogin } from './storage';

async function sha256(text: string): Promise<string> {
  const d = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text));
  return [...new Uint8Array(d)].map((b) => b.toString(16).padStart(2, '0')).join('');
}

const read = <T,>(k: string): T | null => {
  try { const v = deviceKv.get(k); return v ? (JSON.parse(v) as T) : null; } catch { return null; }
};

export function createDeviceQuoteBackend(user: () => Promise<string | null>): QuoteBackend {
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
  return {
    loadSettings: async () => read<QuoteSettings>(await key('settings')),
    saveSettings: async (s) => deviceKvSave(await key('settings'), JSON.stringify(s)),   // T-019 r7: a failure is shown
    loadJob: async (job) => read<JobQuote>(await key(`job.${job}`)),
    saveJob: async (job, q) => deviceKvSave(await key(`job.${job}`), JSON.stringify(q)),
    hasPin: async () => !!deviceKv.get(await key('pin')),
    async setPin(pin) {
      const salt = crypto.randomUUID();
      deviceKv.set(await key('pin'), JSON.stringify({ salt, hash: await sha256(`${salt}:${pin}`) }));
      deviceKv.set(await key('pinTries'), JSON.stringify(NO_TRIES));
    },
    async checkPin(pin) {
      const tk = await key('pinTries');
      const tries = read<PinTries>(tk) ?? NO_TRIES;
      const wait = pinBlockedMs(tries, Date.now());
      if (wait) return { ok: false, waitMs: wait };
      const p = read<{ salt: string; hash: string }>(await key('pin'));
      const ok = !!p && (await sha256(`${p.salt}:${pin}`)) === p.hash;
      const next = afterPinTry(tries, ok, Date.now());
      deviceKv.set(tk, JSON.stringify(next));
      return ok ? { ok: true } : { ok: false, waitMs: pinBlockedMs(next, Date.now()) };
    },
    pinWait: async () => pinBlockedMs(read<PinTries>(await key('pinTries')) ?? NO_TRIES, Date.now()),
    clearPin: async () => deviceKv.set(await key('pin'), ''),
    forgetJob: async (job) => { deviceKv.del(await key(`job.${job}`)); deviceKv.del(await key(`kitchen.${job}`)); },   // T-025 (+ T-042 kitchen copy)
    // T-042 (Q6): the kitchen's device copy until the engine has it (same login prefix: the account delete removes it;
    // T-042 P1b, §6a: the login's end removes it too – ui/quote/deps.ts forgetKitchenCopiesHere)
    loadKitchenDraft: async (job) => read<KitchenDraft>(await key(`kitchen.${job}`)),
    saveKitchenDraft: async (job, k) => deviceKvSave(await key(`kitchen.${job}`), JSON.stringify(k)),
    forgetKitchenDraft: async (job) => deviceKv.del(await key(`kitchen.${job}`)),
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
