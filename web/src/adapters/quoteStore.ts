// @NATIVE_MIGRATION storage: localStorage + crypto.subtle (SHA-256 of the price-screen code) for quote settings, job quotes and the code; native: the engine routes below with SecureStore for the code.
// STUB (T-016b): the engine has no routes for these yet. Needed (engine API v1, RLS, cross-user test):
//   GET/PUT  /me/quote-settings          – the carpenter's pricing defaults (no client policy on other users' rows)
//   GET/PUT  /projects/{id}/quote        – the job's quote (scales, lines, discount, measures)
//   POST     /projects/{id}/quote/sign   – the signed snapshot (time-stamped on the server; e-signature not yet legal-checked)
//   POST     /me/quote-pin, /me/quote-pin/verify – the price-screen code, kept hashed on the server
// Until then everything stays on this device for this login only (key prefix = the login's user id).
import type { JobQuote, QuoteSettings } from '../core/quoteFlow';
import type { QuoteBackend } from '../core/quoteStore';
import { deviceKv } from './storage';

async function sha256(text: string): Promise<string> {
  const d = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text));
  return [...new Uint8Array(d)].map((b) => b.toString(16).padStart(2, '0')).join('');
}

const read = <T,>(k: string): T | null => {
  try { const v = deviceKv.get(k); return v ? (JSON.parse(v) as T) : null; } catch { return null; }
};

export function createDeviceQuoteBackend(user: () => Promise<string | null>): QuoteBackend {
  const key = async (k: string) => `ruler.quote.${(await user()) ?? 'none'}.${k}`;
  return {
    loadSettings: async () => read<QuoteSettings>(await key('settings')),
    saveSettings: async (s) => deviceKv.set(await key('settings'), JSON.stringify(s)),
    loadJob: async (job) => read<JobQuote>(await key(`job.${job}`)),
    saveJob: async (job, q) => deviceKv.set(await key(`job.${job}`), JSON.stringify(q)),
    hasPin: async () => !!deviceKv.get(await key('pin')),
    async setPin(pin) {
      const salt = crypto.randomUUID();
      deviceKv.set(await key('pin'), JSON.stringify({ salt, hash: await sha256(`${salt}:${pin}`) }));
    },
    async checkPin(pin) {
      const p = read<{ salt: string; hash: string }>(await key('pin'));
      return !!p && (await sha256(`${p.salt}:${pin}`)) === p.hash;
    },
    clearPin: async () => deviceKv.set(await key('pin'), ''),
  };
}
