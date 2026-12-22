// Quote step smoke on the local cloud engine ($0, fake providers, synthetic kitchen only): a job with one synthetic
// photo → automatic map → the quote store opens the job (maps migrated) → scale → calculated quote and simple quote →
// signed snapshot → measured sizes → variance → numbered elevation without mm from the engine, drawn with legend fills.
import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
import { createCloudClient, type CloudHttp } from '../src/core/cloud';
import { fakeToken } from '../src/core/auth';
import {
  calcQuote, elevationDrawing, emptyJobQuote, jobFronts, quotedArea, sheetFronts, signSnapshot, simpleQuote, variance,
  type JobQuote, type QuoteSettings,
} from '../src/core/quoteFlow';
import { createQuoteStore, type QuoteBackend } from '../src/core/quoteStore';
import { createShellStore, type Kv } from '../src/core/shellStore';
import { MAP_CONSENT_VERSION } from '../src/core/shell';

const URL_ = process.env.RULER_SMOKE_URL!;
const PHOTO = readFileSync(process.env.RULER_SMOKE_PHOTO!);
const http: CloudHttp = (url, init) => fetch(URL_ + url, { method: init?.method, headers: init?.headers, body: init?.body as never });
const user = crypto.randomUUID();
const client = createCloudClient({ http, root: '/api/v1', token: async () => fakeToken(user), lang: () => 'he' });
const kvData = new Map<string, string>();
const kv: Kv = { get: (k) => kvData.get(k) ?? null, set: (k, v) => void kvData.set(k, v) };
const shell = createShellStore({ client, kv, uuid: () => crypto.randomUUID(), sleep: (ms) => new Promise((r) => setTimeout(r, ms)), pollMs: 200 });
const data = new Map<string, unknown>();
const backend: QuoteBackend = {
  loadSettings: async () => (data.get('s') as QuoteSettings) ?? null, saveSettings: async (s) => void data.set('s', s),
  loadJob: async (j) => (data.get(j) as JobQuote) ?? null, saveJob: async (j, q) => void data.set(j, q),
  hasPin: async () => false, setPin: async () => {}, checkPin: async () => false, clearPin: async () => {},
};
const quote = createQuoteStore({ client, backend });
const TEXTS = { taxLabel: 'מע״מ', payments: ['מקדמה', 'אספקה', 'סיום'] as [string, string, string], exclusions: ['משטח'] };
let job = '';

describe('quote step smoke (local cloud engine, synthetic kitchen)', () => {
  it('a mapped synthetic job opens in the quote store', async () => {
    const p = await shell.getState().createProject('Synthetic quote');
    job = p!.project_id;
    expect(await shell.getState().upload(PHOTO, 'image/jpeg', { allowSmall: false, longSide: 1800 })).toBe(true);
    await shell.getState().openProject(job);
    await shell.getState().consentToMaps(MAP_CONSENT_VERSION);
    await quote.getState().openJob(job, TEXTS);
    const st = quote.getState();
    expect(st.error).toBeNull();
    expect(st.maps).toHaveLength(1);
    expect(st.maps[0]!.map.fronts.length).toBeGreaterThanOrEqual(4);
  }, 60_000);

  it('scale → calculated quote, simple quote, sign, measure, variance', async () => {
    const pm = quote.getState().maps[0]!;
    const door = pm.map.fronts.find((f) => (f.type ?? 'front') === 'front' && f.kind !== 'drawer')!;
    await quote.getState().saveSettings({ ...quote.getState().settings!, materials: [{ id: 'm1', name: 'Slot 1', ratePerArea: 1000 }],
      activeMaterial: 'm1', bufferPct: 10, profitPct: 25, minProfit: 500 });
    await quote.getState().update((q) => ({ ...q, scales: { [pm.photo]: { frontId: door.id, widthMm: 600 } } }));
    const s = quote.getState().settings!;
    const q = quote.getState().quote!;
    const fronts = jobFronts(quote.getState().maps, q.scales);
    expect(fronts.scaled).toEqual([pm.photo]);
    const r = calcQuote(s, fronts.fronts, q);
    if (!r.ok) throw new Error(r.errors.join(','));
    expect(r.internal.package % 10).toBe(0);
    expect(r.customer.total).toBeGreaterThan(r.customer.beforeTax);
    const sv = simpleQuote(s, { lines: [{ label: 'חזיתות', amount: 10000 }] });
    expect(sv.ok && sv.view.total).toBe(11800);
    const signed = signSnapshot('calculated', r.customer, r, quotedArea(fronts.fronts, s), 'לקוח לדוגמה', [[[0, 0], [1, 1]]], new Date());
    await quote.getState().update((x) => ({ ...x, signed }));
    const keys = sheetFronts(fronts.fronts).map((f) => f.key);
    const measures = Object.fromEntries(sheetFronts(fronts.fronts).map((f) => [f.key, { w: Math.round(f.widthMm), h: Math.round(f.heightMm) }]));
    await quote.getState().update((x) => ({ ...x, measures }));
    const v = variance(s, fronts.fronts, quote.getState().quote!)!;
    expect([v.measured, v.total]).toEqual([keys.length, keys.length]);
    expect(v.rows.map((r) => r.id)).toEqual(['area']);   // measurements only, no money (D-146)
    expect(Math.abs(v.rows[0]!.pct)).toBeLessThan(1);
    expect(emptyJobQuote().signed).toBeUndefined();
  });

  it('numbered elevation without mm, drawn with the legend fills', async () => {
    const pm = quote.getState().maps[0]!;
    const el = await client.elevation(pm.photo);
    expect(el.measurements).toBe(false);
    expect(el.walls.length).toBeGreaterThanOrEqual(1);
    const d = elevationDrawing(el.walls[0]!, pm.map);
    expect(d).not.toBeNull();
    expect(d!.rects.length).toBeGreaterThanOrEqual(2);
    expect(Object.keys(d!.counts).every((k) => ['door', 'drawer', 'plinth', 'panel', 'glass', 'other'].includes(k))).toBe(true);
    const { path, body } = client.elevationPdf(pm.photo, 'he');
    const res = await fetch(URL_ + path, { method: 'POST', headers: { ...(await client.authHeaders()), 'Content-Type': 'application/json' }, body });
    expect(res.status).toBe(200);
    expect(res.headers.get('content-type')).toContain('application/pdf');
  });
});
