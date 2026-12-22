// T-024 (D-178) smoke on the local cloud engine ($0, fake providers, synthetic kitchen only), feature flag `glass` on:
// a mapped job → the carpenter makes one door glass in the editor store (saved as a new map version) → the quote
// leaves it out and the render paints less → "Include (paint and quote)" puts it back in the quote and (r2) the render
// paints it again as a whole front (the request carries paint_included_glass; Eddie's frame-only paint comes later).
import { readFileSync } from 'node:fs';
import { afterAll, describe, expect, it } from 'vitest';
import { createCloudClient, type CloudHttp } from '../src/core/cloud';
import { createCloudEditorApi } from '../src/core/cloudEditor';
import { fakeToken } from '../src/core/auth';
import { setGlassFlag } from '../src/core/glass';
import { jobFronts, type JobQuote, type QuoteSettings } from '../src/core/quoteFlow';
import { createQuoteStore, type QuoteBackend } from '../src/core/quoteStore';
import { createShellStore, type Kv } from '../src/core/shellStore';
import { createEditorStore, whenSaved } from '../src/core/store';
import { MAP_CONSENT_VERSION } from '../src/core/shell';

const URL_ = process.env.RULER_SMOKE_URL!;
const PHOTO = readFileSync(process.env.RULER_SMOKE_PHOTO!);
const http: CloudHttp = (url, init) => fetch(URL_ + url, { method: init?.method, headers: init?.headers, body: init?.body as never });
const user = crypto.randomUUID();
const client = createCloudClient({ http, root: '/api/v1', token: async () => fakeToken(user), lang: () => 'en' });
const kvData = new Map<string, string>();
const kv: Kv = { get: (k) => kvData.get(k) ?? null, set: (k, v) => void kvData.set(k, v), del: (k) => void kvData.delete(k) };
const shell = createShellStore({ client, kv, uuid: () => crypto.randomUUID(), sleep: (ms) => new Promise((r) => setTimeout(r, ms)), pollMs: 200 });
const data = new Map<string, unknown>();
const backend: QuoteBackend = {
  loadSettings: async () => (data.get('s') as QuoteSettings) ?? null, saveSettings: async (s) => void data.set('s', s),
  loadJob: async (j) => (data.get(j) as JobQuote) ?? null, saveJob: async (j, q) => void data.set(j, q),
  hasPin: async () => false, setPin: async () => {}, checkPin: async () => false, clearPin: async () => {},
};
const TEXTS = { taxLabel: 'VAT', payments: ['a', 'b', 'c'] as [string, string, string], exclusions: [] };

setGlassFlag(true);
afterAll(() => setGlassFlag(false));

let job = '', photo = '', scaleId = '', glassId = '', glassPx = 0;

async function painted(color: string): Promise<number> {
  await shell.getState().preview(photo, color);
  const pv = shell.getState().previews[photo]!;
  expect(pv.error).toBeNull();
  expect(pv.job?.status).toBe('done');
  return Number(pv.job!.result!.painted_px);
}

async function quotedIds(): Promise<string[]> {
  const q = createQuoteStore({ client, backend });
  await q.getState().openJob(job, TEXTS);
  const pm = q.getState().maps[0]!;
  const r = jobFronts(q.getState().maps, { [pm.photo]: { frontId: scaleId, widthMm: 600 } });
  return r.fronts.filter((f) => f.cls === 'quoted').map((f) => f.id);
}

describe('glass fronts smoke (local cloud engine, synthetic kitchen, flag on)', () => {
  const api = createCloudEditorApi({ client, photoUrl: () => '', feedback: async () => {} });
  const ed = createEditorStore(api, () => Date.now(), { preciseFor: () => false });

  it('a mapped job; every door quoted and painted before', async () => {
    const p = await shell.getState().createProject('Synthetic glass');
    job = p!.project_id;
    expect(await shell.getState().upload(PHOTO, 'image/jpeg', { allowSmall: false, longSide: 1800 })).toBe(true);
    await shell.getState().openProject(job);
    await shell.getState().consentToMaps(MAP_CONSENT_VERSION);
    photo = shell.getState().project!.photos[0]!.photo_id;
    api.photos.push(photo);
    await ed.getState().loadKitchens();
    await ed.getState().open(photo, 'agent');
    const doors = ed.getState().map!.fronts.filter((f) => (f.type ?? 'front') === 'front' && f.kind !== 'drawer');
    expect(doors.length).toBeGreaterThanOrEqual(2);
    [scaleId, glassId] = [doors[0]!.id, doors[1]!.id];
    expect(await quotedIds()).toContain(glassId);
  }, 60_000);

  it('Glass on: saved, out of the quote, not painted by the render', async () => {
    const before = await painted('#2F3E4E');
    ed.getState().selectFront(glassId);
    ed.getState().setGlass(true);
    expect(await whenSaved(ed)).toBe(true);
    const mv = await client.getMap(photo);
    expect((mv!.map as { fronts: { id: string; type?: string }[] }).fronts.find((f) => f.id === glassId)!.type).toBe('glass');
    expect(await quotedIds()).not.toContain(glassId);
    glassPx = await painted('#4F7A6A');
    expect(glassPx).toBeLessThan(before);
  }, 60_000);

  it('Include (paint and quote): back in the quote and painted', async () => {
    ed.getState().setGlassInclude(true);
    expect(await whenSaved(ed)).toBe(true);
    const mv = await client.getMap(photo);
    expect((mv!.map as { fronts: { id: string; quote?: boolean }[] }).fronts.find((f) => f.id === glassId)!.quote).toBe(true);
    expect(await quotedIds()).toContain(glassId);
    expect(await painted('#8A6F55')).toBeGreaterThan(glassPx);
  }, 60_000);
});
