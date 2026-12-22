// T-018 smoke on the local cloud engine ($0, fake login, synthetic kitchen only): a new account has no country; the
// shell store sets it through PUT /me; a quote opened then keeps its currency after the country changes; the PDF's
// paper follows the country (Letter for US, A4 for IL), also when the app language is Hebrew.
import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
import { createCloudClient, type CloudHttp } from '../src/core/cloud';
import { fakeToken } from '../src/core/auth';
import type { Country } from '../src/core/locale';
import { quoteCurrency, type JobQuote, type QuoteSettings } from '../src/core/quoteFlow';
import { createQuoteStore, type QuoteBackend } from '../src/core/quoteStore';
import { createShellStore, type Kv } from '../src/core/shellStore';
import { MAP_CONSENT_VERSION } from '../src/core/shell';

const URL_ = process.env.RULER_SMOKE_URL!;
const PHOTO = readFileSync(process.env.RULER_SMOKE_PHOTO!);
const http: CloudHttp = (url, init) => fetch(URL_ + url, { method: init?.method, headers: init?.headers, body: init?.body as never });
const user = crypto.randomUUID();
const client = createCloudClient({ http, root: '/api/v1', token: async () => fakeToken(user), lang: () => 'he' });
const kvData = new Map<string, string>();
const kv: Kv = { get: (k) => kvData.get(k) ?? null, set: (k, v) => void kvData.set(k, v), del: (k) => void kvData.delete(k) };
const shell = createShellStore({ client, kv, uuid: () => crypto.randomUUID(), sleep: (ms) => new Promise((r) => setTimeout(r, ms)), pollMs: 200 });
const data = new Map<string, unknown>();
const backend: QuoteBackend = {
  loadSettings: async () => (data.get('s') as QuoteSettings) ?? null, saveSettings: async (s) => void data.set('s', s),
  loadJob: async (j) => (data.get(j) as JobQuote) ?? null, saveJob: async (j, q) => void data.set(j, q),
  hasPin: async () => false, setPin: async () => {}, checkPin: async () => ({ ok: true }), pinWait: async () => 0,
  clearPin: async () => {}, forgetJobs: async () => {},
};
const quote = createQuoteStore({ client, backend, country: () => shell.getState().country });
const TEXTS = { taxLabel: 'VAT', salesTaxLabel: 'Sales tax', payments: ['a', 'b', 'c'] as [string, string, string], exclusions: ['x'] };

async function pdfBox(photo: string, country?: Country): Promise<string> {
  const { path, body } = client.elevationPdf(photo, 'he', country);
  const res = await fetch(URL_ + path, { method: 'POST', headers: { ...(await client.authHeaders()), 'Content-Type': 'application/json' }, body });
  expect(res.status).toBe(200);
  const raw = Buffer.from(await res.arrayBuffer()).toString('latin1');
  return /\/MediaBox \[ *0 +0 +([\d.]+) +([\d.]+)/.exec(raw)!.slice(1).map((v) => Math.round(Number(v))).join('x');
}

describe('account country smoke (local cloud engine, synthetic kitchen)', () => {
  let job = '', photo = '';
  it('a new account has no country; it is set through the engine and read back', async () => {
    await shell.getState().loadLimits();
    expect([shell.getState().account, shell.getState().country]).toEqual(['ready', null]);
    expect(await shell.getState().setCountry('US')).toBeNull();
    await shell.getState().loadLimits();
    expect(shell.getState().country).toBe('US');
    expect((await client.me()).lang).toBe('he');                     // the language stays separate
  });

  it('a quote keeps its currency when the country changes; PDF paper follows the country', async () => {
    const p = await shell.getState().createProject('Synthetic locale');
    job = p!.project_id;
    expect(await shell.getState().upload(PHOTO, 'image/jpeg', { allowSmall: false, longSide: 1800 })).toBe(true);
    await shell.getState().openProject(job);
    await shell.getState().consentToMaps(MAP_CONSENT_VERSION);
    photo = shell.getState().project!.photos[0]!.photo_id;
    await quote.getState().openJob(job, TEXTS);
    await quote.getState().update((q) => ({ ...q, simple: { lines: [{ label: 'Fronts', amount: 10000 }] } }));
    expect(quoteCurrency(quote.getState().quote!)).toBe('USD');
    expect(await pdfBox(photo)).toBe('792x612');                     // US: Letter landscape, Hebrew words
    expect(await shell.getState().setCountry('IL')).toBeNull();
    await quote.getState().openJob(job, TEXTS);
    expect(quoteCurrency(quote.getState().quote!)).toBe('USD');      // kept
    expect(quote.getState().quote!.simple.lines).toEqual([{ label: 'Fronts', amount: 10000 }]);
    expect(quote.getState().settings!.currency).toBe('ILS');         // new quotes
    expect(await pdfBox(photo)).toBe('842x595');                     // IL: A4 landscape
    expect(await pdfBox(photo, 'US')).toBe('792x612');               // the request's country (display only)
  }, 60_000);
});
