// T-030 "fix soon" items 9 (customer data leaves the device when no login is active) and 10 (reset times on the
// account's own clock, D-13), and Vera's T-030 web QA minor (no more upload requests after UPLOAD_NOT_ALLOWED).
// Core logic, the storage adapter, the store and the texts in both languages. Browser side: npm run e2e.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import i18next from 'i18next';
import he from '../messages/he.json';
import en from '../messages/en.json';
import { jobQuoteKeys, withoutCustomerData } from './core/account';
import { EngineError, type CloudClient } from './core/cloud';
import { formatTime } from './core/dates';
import { emptyJobQuote, type JobQuote } from './core/quoteFlow';
import { reasonText, UPLOAD_NOT_ALLOWED } from './core/shell';
import { createShellStore, type Kv } from './core/shellStore';
import { createDeviceQuoteBackend } from './adapters/quoteStore';
import { deviceKeys, rewriteDeviceKeys } from './adapters/storage';
// @ts-expect-error -- no Node types in this web project; vitest runs in Node
import { readFileSync } from 'node:fs';

const ME = '0b0c7a52-9e0b-4d4e-8f4a-2f0e3f0a1c11';
const OTHER = '66666666-7777-4888-9999-aaaaaaaaaaaa';

// ---------------------------------------------------------------- item 9: customer data on the device
const mem = new Map<string, string>();
const ls = {
  get length() { return mem.size; },
  key: (i: number) => [...mem.keys()][i] ?? null,
  getItem: (k: string) => mem.get(k) ?? null,
  setItem: (k: string, v: string) => void mem.set(k, v),
  removeItem: (k: string) => void mem.delete(k),
};
const signedQuote = (): JobQuote => ({
  ...emptyJobQuote(), scales: { p1: { front: 'F1', mm: 600 } as never }, siteNote: 'Synthetic Street 1, side door',
  signed: { at: '2026-12-18T10:00:00Z', name: 'Synthetic Customer', kind: 'calculated', strokes: [[[0, 0], [1, 1]]],
    beforeTax: 100, total: 117, package: 100, area: 1 },
});

describe('item 9: customer names and signatures leave the device when no login is active', () => {
  beforeEach(() => { mem.clear(); vi.stubGlobal('localStorage', ls); });
  afterEach(() => { vi.unstubAllGlobals(); });

  it('the job-quote keys of every login, nothing else', () => {
    const keys = [`ruler.quote.${ME}.job.j1`, `ruler.quote.${OTHER}.job.j2`, 'ruler.quote.none.job.j3',
      `ruler.quote.${ME}.settings`, `ruler.quote.${ME}.pin`, 'ruler.req.auto_map.p1', 'other.app.job.x', `ruler.quote.${ME}.jobx`];
    expect(jobQuoteKeys(keys)).toEqual(keys.slice(0, 3));
  });

  it('a stored quote loses the signature (with the signer name) and the site note; the carpenter\'s work stays', () => {
    const q = signedQuote();
    const out = withoutCustomerData(JSON.stringify(q))!;
    expect(out).not.toMatch(/Synthetic Customer|Synthetic Street|strokes/);
    const { signed: _s, siteNote: _n, ...work } = q;
    expect(JSON.parse(out)).toEqual(work);
    expect(withoutCustomerData(out)).toBe(out);                         // nothing left to remove: the same text
    expect(withoutCustomerData('{not json')).toBeNull();                 // unreadable: the key goes
    expect(withoutCustomerData('[1]')).toBeNull();
  });

  it('on the device (storage adapter): every login\'s job quotes cleaned, other keys untouched; logout still removes this login\'s quotes', async () => {
    let user: string | null = ME;
    const b = createDeviceQuoteBackend(async () => user);
    await b.saveJob('j1', signedQuote());
    user = OTHER; await b.saveJob('j2', signedQuote());
    user = ME;
    await b.saveSettings({ business: 'Synthetic Carpentry' } as never);
    mem.set('ruler.quote.none.job.j9', '{broken');
    const before = new Map(mem);
    rewriteDeviceKeys(jobQuoteKeys, withoutCustomerData);
    for (const [k, v] of mem) expect(v, k).not.toMatch(/Synthetic Customer|Synthetic Street/);
    expect(mem.has('ruler.quote.none.job.j9')).toBe(false);
    expect(await b.loadJob('j1')).toMatchObject({ scales: { p1: { front: 'F1', mm: 600 } } });
    expect((await b.loadJob('j1'))?.signed).toBeUndefined();
    user = OTHER; expect((await b.loadJob('j2'))?.signed).toBeUndefined(); user = ME;
    expect(mem.get(`ruler.quote.${ME}.settings`)).toBe(before.get(`ruler.quote.${ME}.settings`));
    // the logout button (signOutAndForget → quoteStore.forget → forgetJobs): this login's job quotes are gone
    await b.saveJob('j1', signedQuote());
    await b.forgetJobs();
    expect(deviceKeys().filter((k) => k.startsWith(`ruler.quote.${ME}.job.`))).toEqual([]);
  });

  it('a storage that refuses the change is reported (STORAGE_BLOCKED), not ignored', () => {
    mem.set(`ruler.quote.${ME}.job.j1`, JSON.stringify(signedQuote()));
    vi.stubGlobal('localStorage', { ...ls, get length() { return mem.size; }, setItem: () => {}, removeItem: () => {} });
    expect(() => rewriteDeviceKeys(jobQuoteKeys, withoutCustomerData)).toThrow('STORAGE_BLOCKED');
  });

  it('the shell runs it whenever there is no login (start without one, logout, expiry, refusal, delete)', () => {
    const shell = readFileSync(new URL('./ui/shell/Shell.tsx', import.meta.url), 'utf8') as string;
    expect(shell).toMatch(/useEffect\(\(\) => \{ if \(session === null\) forgetCustomerDataHere\(\); \}, \[session\]\);/);
    const deps = readFileSync(new URL('./ui/quote/deps.ts', import.meta.url), 'utf8') as string;
    expect(deps).toMatch(/quoteStore\.getState\(\)\.forgetInMemory\(\);[\s\S]*rewriteDeviceKeys\(jobQuoteKeys, withoutCustomerData\)/);
  });
});

// ---------------------------------------------------------------- item 10: reset times on the account's clock
describe('item 10: the real reset time in the account\'s own time zone (D-13), he and en', () => {
  // the user's day ends at 00:00 Israel time = 22:00 UTC in winter; the app's day (APP_TZ UTC) at 00:00 UTC
  const userReset = '2026-12-21T22:00:00+00:00';
  const appReset = '2026-12-22T00:00:00+00:00';
  const now = new Date('2026-12-21T15:30:00Z');

  it('formatTime: the country\'s style; the zone named only when the device runs on another clock', () => {
    expect(formatTime(userReset, 'IL', 'Asia/Jerusalem', 'Asia/Jerusalem')).toBe('00:00');
    expect(formatTime(appReset, 'IL', 'Asia/Jerusalem', 'Asia/Jerusalem')).toBe('02:00');
    expect(formatTime(userReset, 'US', 'America/New_York', 'America/New_York')).toBe('5:00 PM');
    expect(formatTime(userReset, 'US', 'Asia/Jerusalem', 'America/New_York')).toBe('12:00 AM GMT+2');
    expect(formatTime(userReset, 'IL', 'Not/AZone', 'Asia/Jerusalem')).toBe('00:00');          // unknown zone: the device's
    expect(formatTime('not a time', 'IL', 'Asia/Jerusalem')).toBeNull();
  });

  async function render(lang: 'he' | 'en', key: string, params: Record<string, string | number>) {
    const i = i18next.createInstance();
    await i.init({ lng: lang, resources: { he: { translation: he }, en: { translation: en } }, interpolation: { escapeValue: false } });
    return i.t(key, params);
  }

  for (const [lang, who, tz, device, userTime, appTime] of [
    ['he', 'IL', 'Asia/Jerusalem', 'Asia/Jerusalem', '00:00', '02:00'],
    ['en', 'US', 'America/Chicago', 'America/Chicago', '4:00 PM', '6:00 PM'],
  ] as const) {
    it(`${lang}: USER_DAILY and APP_DAILY say the real time, never a fixed 00:00`, async () => {
      const clock = { who, tz, deviceZone: device };
      const u = reasonText({ reason: 'USER_DAILY', resetsAt: userReset, params: { limit: 5 } }, now, {}, clock);
      expect(u).toEqual({ key: 'reason.USER_DAILY', params: { limit: 5, hours: 6, minutes: 30, time: userTime } });
      const ut = await render(lang, u.key, u.params);
      expect(ut).toContain(userTime);
      const a = reasonText({ reason: 'APP_DAILY', resetsAt: appReset }, now, {}, clock);
      expect(a).toEqual({ key: 'reason.APP_DAILY', params: { time: appTime } });
      const at = await render(lang, a.key, a.params);
      expect(at).toContain(appTime);
      // no time known (no reset sent, or no account clock): the texts without a time, and no 00:00 anywhere
      expect(reasonText({ reason: 'APP_DAILY' }, now, {}, clock).key).toBe('reason.APP_DAILY_short');
      for (const k of ['reason.USER_DAILY_short', 'reason.APP_DAILY_short']) {
        const s = await render(lang, k, {});
        expect(s).not.toMatch(/00:00|\{\{/);
      }
      // the one-time "few left" notice: the reset time, or "tomorrow" when it can't be read
      const w = await render(lang, 'shell.limitWarn.text', { n: 3, time: userTime });
      expect(w).toContain(userTime);
      expect(w).not.toMatch(/\{\{/);
      expect(await render(lang, 'shell.limitWarn.textNoTime', { n: 3 })).not.toMatch(/00:00|\{\{/);
      for (const s of [ut, at]) expect(s).not.toMatch(/\{\{/);
    });
  }

  it('no text in either language still promises a fixed 00:00', () => {
    for (const m of [he, en]) expect(JSON.stringify(m)).not.toContain('00:00');
  });

  it('the store keeps the account\'s zone from GET /me (and from the country change)', async () => {
    const kv: Kv = { get: () => null, set: () => {}, del: () => {} };
    const client = {
      me: async () => ({ user_id: ME, tz: 'America/Chicago', lang: 'en', country: 'US', limits: { maps_left_today: 5, maps_per_day: 5, maps_reset_at: '2026-12-22T06:00:00+00:00' } }),
      updateMe: async () => ({ user_id: ME, tz: 'America/Denver', lang: 'en', country: 'US', limits: { maps_left_today: 5, maps_per_day: 5, maps_reset_at: '' } }),
    } as unknown as CloudClient;
    const store = createShellStore({ client, kv, uuid: () => 'u', sleep: async () => {} });
    expect(store.getState().tz).toBeNull();
    await store.getState().loadLimits();
    expect(store.getState().tz).toBe('America/Chicago');
    await store.getState().setCountry('US');
    expect(store.getState().tz).toBe('America/Denver');
  });
});

// ---------------------------------------------------------------- join note (t033-ops): /health without the env name
describe('GET /health with env null (the engine no longer names its environment)', () => {
  it('the store keeps the health answer and the services; nothing breaks', async () => {
    const kv: Kv = { get: () => null, set: () => {}, del: () => {} };
    const health = { ok: true, api: 'v1', env: null, auto_map: { available: false, reason: 'APP_DAILY', paused_until: '2026-12-22T00:00:00+00:00' },
      render: { available: true } };
    const client = { health: async () => health } as unknown as CloudClient;
    const store = createShellStore({ client, kv, uuid: () => 'u', sleep: async () => {} });
    await store.getState().loadHealth();
    expect(store.getState().health).toEqual(health);
    expect(store.getState().refusal).toBeNull();
    expect(reasonText({ reason: store.getState().health!.auto_map.reason!, resetsAt: store.getState().health!.auto_map.paused_until }, new Date('2026-12-21T12:00:00Z'), {},
      { who: 'IL', tz: 'Asia/Jerusalem', deviceZone: 'Asia/Jerusalem' })).toEqual({ key: 'reason.APP_DAILY', params: { time: '02:00' } });
  });
});

// ---------------------------------------------------------------- Vera's minor: no more refused upload requests
describe('after UPLOAD_NOT_ALLOWED no more upload requests (photos waiting as too small included)', () => {
  const kv: Kv = { get: () => null, set: () => {}, del: () => {} };

  it('the first refusal closes uploads for this login: "use it anyway" and new picks send nothing, each says why', async () => {
    let calls = 0;
    const client = { uploadPhoto: async () => { calls++; throw new EngineError(UPLOAD_NOT_ALLOWED, 403); } } as unknown as CloudClient;
    const store = createShellStore({ client, kv, uuid: () => 'u', sleep: async () => {} });
    store.setState({ project: { project_id: 'j1', job_number: 1, title: '', training_consent: false, created_at: '', photos: [] } });
    expect(store.getState().uploadsClosed).toBe(false);
    expect(await store.getState().upload(new Uint8Array([1]), 'image/jpeg', { allowSmall: false, longSide: 1800 })).toBe(false);
    expect(calls).toBe(1);
    expect(store.getState().uploadsClosed).toBe(true);
    store.getState().clearRefusal();
    // a waiting small photo's "use it anyway", then a new pick: refused here with the same reason, no request
    expect(await store.getState().upload(new Uint8Array([1]), 'image/jpeg', { allowSmall: true, longSide: 1000 })).toBe(false);
    expect(store.getState().refusal).toMatchObject({ at: 'upload', reason: UPLOAD_NOT_ALLOWED });
    expect(await store.getState().upload(new Uint8Array([1]), 'image/jpeg', { allowSmall: false, longSide: 1800 })).toBe(false);
    expect(calls).toBe(1);
  });

  it('other refusals do not close uploads (the next photo is still sent)', async () => {
    let calls = 0;
    const client = { uploadPhoto: async () => { calls++; throw new EngineError('ENGINE_DOWN', 503); } } as unknown as CloudClient;
    const store = createShellStore({ client, kv, uuid: () => 'u', sleep: async () => {} });
    store.setState({ project: { project_id: 'j1', job_number: 1, title: '', training_consent: false, created_at: '', photos: [] } });
    await store.getState().upload(new Uint8Array([1]), 'image/jpeg', { allowSmall: false, longSide: 1800 });
    await store.getState().upload(new Uint8Array([1]), 'image/jpeg', { allowSmall: false, longSide: 1800 });
    expect(calls).toBe(2);
    expect(store.getState().uploadsClosed).toBe(false);
  });

  it('the photo screen hides "use it anyway" once uploads are closed and shows the reason; logout opens them again', () => {
    const photos = readFileSync(new URL('./ui/shell/Photos.tsx', import.meta.url), 'utf8') as string;
    expect(photos).toMatch(/\{s\.uploadsClosed\s*\? <span data-upload-closed="">\{t\('shell\.photos\.uploadsClosed'\)\}<\/span>\s*: <button[^>]*onClick=\{\(\) => void useAnyway\(w\)\}/);
    const shell = readFileSync(new URL('./ui/shell/Shell.tsx', import.meta.url), 'utf8') as string;
    expect(shell).toMatch(/tz: null, uploadsClosed: false \}\);\s+\/\/ logged out/);
    for (const m of [he, en]) expect((m.shell.photos as Record<string, string>).uploadsClosed).toBeTruthy();
    expect(he.shell.photos.uploadsClosed).toMatch(/העלאת תמונות/);
    expect(en.shell.photos.uploadsClosed).toMatch(/uploads are not open/);
  });
});
