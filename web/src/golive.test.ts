// T-030 "fix soon" item 10 (reset times on the account's own clock, D-13; Israel time for every account, D-200), D-201
// (device quotes stay whole per login: logout, expiry and an engine refusal keep them, shown only to the same account;
// replaces the T-033 item 9 strip), and Vera's T-030 web QA minor (no more upload requests after UPLOAD_NOT_ALLOWED).
// Core logic, the storage adapter, the store and the texts in both languages. Browser side: npm run e2e.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import i18next from 'i18next';
import he from '../messages/he.json';
import en from '../messages/en.json';
import { accountDeviceKeys } from './core/account';
import { EngineError, type CloudClient } from './core/cloud';
import { formatTime } from './core/dates';
import { emptyJobQuote, type JobQuote } from './core/quoteFlow';
import { createQuoteStore } from './core/quoteStore';
import { loginEnd, reasonText, UPLOAD_NOT_ALLOWED } from './core/shell';
import { createShellStore, type Kv } from './core/shellStore';
import { createDeviceQuoteBackend } from './adapters/quoteStore';
import { deviceKeys, removeDeviceKeys } from './adapters/storage';
// @ts-expect-error -- no Node types in this web project; vitest runs in Node
import { readFileSync } from 'node:fs';

const ME = '0b0c7a52-9e0b-4d4e-8f4a-2f0e3f0a1c11';
const OTHER = '66666666-7777-4888-9999-aaaaaaaaaaaa';

// ---------------------------------------------------------------- D-201: device quotes per login
const mem = new Map<string, string>();
const ls = {
  get length() { return mem.size; },
  key: (i: number) => [...mem.keys()][i] ?? null,
  getItem: (k: string) => mem.get(k) ?? null,
  setItem: (k: string, v: string) => void mem.set(k, v),
  removeItem: (k: string) => void mem.delete(k),
};
const SIGNED = { at: '2026-12-18T10:00:00Z', name: 'Synthetic Customer', kind: 'calculated', strokes: [[[0, 0], [1, 1]]],
  beforeTax: 100, total: 117, package: 100, area: 1 } as NonNullable<JobQuote['signed']>;
const NOTE = 'Synthetic Street 1, side door';
const signedQuote = (): JobQuote => ({ ...emptyJobQuote(), scales: { p1: { front: 'F1', mm: 600 } as never }, siteNote: NOTE, signed: SIGNED });
const CUSTOMER = /Synthetic Customer|Synthetic Street/;
const TEXTS = { taxLabel: 'VAT', payments: ['a', 'b', 'c'] as [string, string, string], exclusions: ['x'] };

describe('D-201: device quotes stay whole per login; another login on the device never sees them', () => {
  beforeEach(() => { mem.clear(); vi.stubGlobal('localStorage', ls); });
  afterEach(() => { vi.unstubAllGlobals(); });

  // the engine's answers for a job (no photos: the quote's own data is what is checked)
  const client = {
    project: async (id: string) => ({ project_id: id, job_number: 1, title: 'Synthetic kitchen', training_consent: false, created_at: '', photos: [] }),
    getMap: async () => null,
    elevation: async () => ({ walls: [] }),
  } as unknown as CloudClient;

  // logout (Jobs → signOutAndForget), expiry (AUTH_EXPIRED) and an engine refusal (NOT_INVITED) all end the login the
  // same way: the shell's session becomes null and forgetOpenQuoteHere runs (memory only; source checked below)
  for (const [how, reason] of [['logout', null], ['expiry', 'AUTH_EXPIRED'], ['engine refusal', 'NOT_INVITED']] as const) {
    it(`${how}: A's signed quote stays whole on the device; B sees none of it; A back in sees it whole`, async () => {
      if (reason) expect(loginEnd(reason)).not.toBeNull();             // the shell ends the login for this reason
      let user: string | null = ME;
      const store = createQuoteStore({ client, backend: createDeviceQuoteBackend(async () => user) });
      // A: a quote with the customer's name, signature and site note
      await store.getState().openJob('j1', TEXTS);
      await store.getState().update((q) => ({ ...q, siteNote: NOTE, signed: SIGNED }));
      const key = `ruler.quote.${ME}.job.j1`;
      const saved = mem.get(key)!;
      expect(JSON.parse(saved)).toMatchObject({ siteNote: NOTE, signed: SIGNED });
      const device = new Map(mem);
      // the login ends: the open quote leaves memory, nothing on the device changes (no strip, no delete)
      store.getState().forgetInMemory();
      user = null;
      expect(store.getState().quote).toBeNull();
      expect(store.getState().job).toBeNull();
      expect(new Map(mem)).toEqual(device);
      // B logs in on the same device and opens a job with the same id: a fresh quote, nothing of A's
      user = OTHER;
      await store.getState().openJob('j1', TEXTS);
      const b = store.getState().quote!;
      expect(b.signed).toBeUndefined();
      expect(b.siteNote).toBeUndefined();
      expect(JSON.stringify(store.getState())).not.toMatch(CUSTOMER);
      for (const k of deviceKeys().filter((x) => x.startsWith(`ruler.quote.${OTHER}.`))) expect(mem.get(k), k).not.toMatch(CUSTOMER);
      expect(mem.get(key)).toBe(saved);                                  // A's copy untouched by B's visit
      // B leaves, A logs back in: the quote is whole, customer details included
      store.getState().forgetInMemory();
      user = ME;
      await store.getState().openJob('j1', TEXTS);
      expect(store.getState().quote).toEqual(JSON.parse(saved));
      expect(store.getState().quote).toMatchObject({ siteNote: NOTE, signed: SIGNED });
      expect(mem.get(key)).toBe(saved);
    });
  }

  it('account delete still removes this login\'s device data (quotes, signatures, settings, code); another login\'s stays', async () => {
    let user: string | null = ME;
    const b = createDeviceQuoteBackend(async () => user);
    await b.saveJob('j1', signedQuote());
    await b.saveSettings({ business: 'Synthetic Carpentry' } as never);
    user = OTHER; await b.saveJob('j2', signedQuote()); user = ME;
    mem.set('ruler.quote.none.job.j9', JSON.stringify(signedQuote()));
    const other = new Map([...mem].filter(([k]) => k.startsWith(`ruler.quote.${OTHER}.`)));
    await b.forgetJobs();                                                // deleteAccountHere: quoteStore.forget() ...
    removeDeviceKeys((keys) => accountDeviceKeys(keys, ME));             // ... then every key of the login
    expect(deviceKeys().filter((k) => k.includes(ME) || k.startsWith('ruler.quote.none.'))).toEqual([]);
    expect(new Map([...mem].filter(([k]) => k.startsWith(`ruler.quote.${OTHER}.`)))).toEqual(other);
    expect(other.size).toBe(1);
  });

  it('the wiring: no login → memory only; logout keeps the device quotes; account delete still clears them', () => {
    const code = (f: string) => (readFileSync(new URL(f, import.meta.url), 'utf8') as string).replace(/\r\n/g, '\n');
    const shell = code('./ui/shell/Shell.tsx');
    expect(shell).toMatch(/useEffect\(\(\) => \{ if \(session === null\) forgetOpenQuoteHere\(\); \}, \[session\]\);/);
    // the engine's login end (expiry, NOT_INVITED …) only signs out and sets no session (→ the effect above)
    expect(shell).toMatch(/const end = refusal \? loginEnd\(refusal\.reason\) : null;\s*if \(!end\) return;\s*void auth\.signOut\(\); setSession\(null\);/);
    const deps = code('./ui/quote/deps.ts');
    const fn = (name: string) => { const s = deps.slice(deps.indexOf(name)); return s.slice(0, s.indexOf('\n}\n') + 2); };
    const forgetOpen = fn('export function forgetOpenQuoteHere');
    expect(forgetOpen).toMatch(/quoteStore\.getState\(\)\.forgetInMemory\(\);/);
    const signOut = fn('export async function signOutAndForget');
    expect(signOut).toMatch(/forgetOpenQuoteHere\(\);\s*await auth\.signOut\(\);/);
    for (const f of [forgetOpen, signOut]) expect(f).not.toMatch(/\.forget\(\)|forgetJobs|removeDeviceKeys|deviceKv|localStorage|rewrite/);
    const del = fn('export async function deleteAccountHere');
    expect(del).toMatch(/await quoteStore\.getState\(\)\.forget\(\);\s*if \(userId\) removeDeviceKeys\(\(keys\) => accountDeviceKeys\(keys, userId\)\);/);
    // the T-033 strip is gone everywhere
    for (const f of ['./ui/shell/Shell.tsx', './ui/quote/deps.ts', './core/account.ts', './adapters/storage.ts']) {
      expect(code(f)).not.toMatch(/withoutCustomerData|rewriteDeviceKeys|jobQuoteKeys|forgetCustomerDataHere/);
    }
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

  // a reset that is not at midnight (e.g. a future non-midnight reset, or the app's day on another clock): the text
  // carries that exact time; the zone is named only when the device runs on another clock (D-200: Israel time)
  for (const [lang, who, device, want] of [
    ['he', 'IL', 'Asia/Jerusalem', '06:30'],
    ['he', 'IL', 'America/New_York', '06:30 GMT\u200e+2\u200e'],   // he-IL: Intl's own direction marks around +2
    ['en', 'US', 'Asia/Jerusalem', '6:30\u00a0AM'],
    ['en', 'US', 'America/New_York', '6:30\u00a0AM GMT+2'],
  ] as const) {
    it(`${lang} on a ${device} device: a 06:30 Israel-time reset reads ${want} in USER_DAILY, APP_DAILY and the notice`, async () => {
      const reset = '2026-12-22T04:30:00+00:00';                       // 06:30 in Israel (winter, GMT+2)
      const clock = { who, tz: 'Asia/Jerusalem', deviceZone: device };
      const u = reasonText({ reason: 'USER_DAILY', resetsAt: reset, params: { limit: 5 } }, now, {}, clock);
      expect(u).toEqual({ key: 'reason.USER_DAILY', params: { limit: 5, hours: 13, minutes: 0, time: want } });
      const a = reasonText({ reason: 'APP_DAILY', resetsAt: reset }, now, {}, clock);
      expect(a).toEqual({ key: 'reason.APP_DAILY', params: { time: want } });
      for (const [key, params] of [[u.key, u.params], [a.key, a.params], ['shell.limitWarn.text', { n: 2, time: want }]] as const) {
        const s = await render(lang, key, params);
        expect(s).toContain(want);
        expect(s).not.toMatch(/00:00|\{\{/);
      }
    });
  }

  it('D-200: the app never sets the profile\'s time zone (no tz from the device), so every account shows Israel time', () => {
    const cloud = readFileSync(new URL('./core/cloud.ts', import.meta.url), 'utf8') as string;
    expect(cloud).toMatch(/export interface MeUpdate \{ lang\?: 'he' \| 'en'; country\?: Country \}/);
    const sources = import.meta.glob(['./**/*.{ts,tsx}', '!./**/*.test.ts', '!./**/*.test.tsx'], { query: '?raw', import: 'default', eager: true }) as Record<string, string>;
    expect(Object.keys(sources).length).toBeGreaterThan(50);
    const calls = Object.entries(sources).flatMap(([f, s]) => [...s.matchAll(/updateMe\(([^)]*)\)/g)].map((m) => `${f}: ${m[1]}`));
    expect(calls).toEqual(['./core/cloud.ts: u: MeUpdate', './core/shellStore.ts: { country: c }']);
    // the store keeps the zone the engine sends, never one of its own
    expect(sources['./core/shellStore.ts']).not.toMatch(/resolvedOptions\(\)\.timeZone/);
  });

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
