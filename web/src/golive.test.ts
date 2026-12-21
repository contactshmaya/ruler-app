// T-030 "fix soon" item 10 (reset times on the account's own clock, D-13; Israel time for every account, D-200), D-201
// (device quotes stay whole per login: logout, expiry and an engine refusal keep them, shown only to the same account;
// replaces the T-033 item 9 strip), and Vera's T-030 web QA minor (no more upload requests after UPLOAD_NOT_ALLOWED).
// Core logic, the storage adapter, the store and the texts in both languages. Browser side: npm run e2e.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import i18next from 'i18next';
import he from '../messages/he.json';
import en from '../messages/en.json';
import { accountDeviceKeys, LAST_LOGIN_KEY, mergedOrphanValue, orphanMoves, orphanOwner, orphanQuoteKey } from './core/account';
import { EngineError, type CloudClient } from './core/cloud';
import { formatTime } from './core/dates';
import { emptyJobQuote, type JobQuote } from './core/quoteFlow';
import { createQuoteStore } from './core/quoteStore';
import { loginEnd, reasonText, UPLOAD_NOT_ALLOWED } from './core/shell';
import { createShellStore, type Kv } from './core/shellStore';
import { createDeviceQuoteBackend } from './adapters/quoteStore';
import { deviceKeys, lastLogin, noteLogin, removeDeviceKeys } from './adapters/storage';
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

  // T-035 item 4: the wiring as it runs, not its source text. The app's own singletons (ui/quote/deps.ts: the quote store
  // and device backend; ui/shell/deps.ts: the fake login of dev / local builds, the engine client) on a stub device
  // store, with the engine answered by a stub fetch. The shell's no-session effect (Shell.tsx → forgetOpenQuoteHere)
  // is run here by hand; in a real browser it is covered by e2e carpenter steps 6c-6e.
  it('behaviour: logout and a login that ended keep A\'s quote whole for A only; an orphan save waits for A; account delete', async () => {
    const calls: string[] = [];
    vi.stubGlobal('fetch', async (url: string, init?: { method?: string }) => {
      const method = init?.method ?? 'GET';
      calls.push(`${method} ${url.replace(/^.*\/api\/v1/, '')}`);
      if (method === 'DELETE' && url.endsWith('/me')) return new Response(null, { status: 204 });
      const job = /\/projects\/([^/?]+)$/.exec(url);
      if (method === 'GET' && job) return Response.json({ project_id: job[1], job_number: 1, title: 'Synthetic kitchen', training_consent: false, created_at: '', photos: [] });
      return Response.json({ reason: 'NOT_FOUND' }, { status: 404 });
    });
    const { auth, shellStore } = await import('./ui/shell/deps');
    shellStore.setState({ country: 'IL' });                             // the account's country (GET /me in the app)
    const { quoteStore, signOutAndForget, forgetOpenQuoteHere, deleteAccountHere } = await import('./ui/quote/deps');
    const { noteLogin } = await import('./adapters/storage');
    expect(auth.mode).toBe('fake');
    const login = async (email: string) => { const s = await auth.verifyCode(email, '123456'); noteLogin(s.userId); return s.userId; };   // + the shell's login effect
    const q = () => quoteStore.getState();
    const prefix = (u: string) => [...mem].filter(([k]) => k.startsWith(`ruler.quote.${u}.`));

    // A: a quote with the customer's name, signature and site note, saved through the real store
    const A = await login('carpenter-a@example.test');
    await q().openJob('j1', TEXTS);
    expect(q().error).toBeNull();
    await q().update((x) => ({ ...x, siteNote: NOTE, signed: SIGNED }));
    const aKey = `ruler.quote.${A}.job.j1`;
    const saved = mem.get(aKey)!;
    expect(JSON.parse(saved)).toMatchObject({ siteNote: NOTE, signed: SIGNED });
    const aKeys = new Map(prefix(A));

    // 1. the logout button: true, the login is gone, the open quote left memory, A's device keys byte-identical
    expect(await signOutAndForget()).toBe(true);
    expect(await auth.session()).toBeNull();
    expect(q().quote).toBeNull();
    expect(q().job).toBeNull();
    expect(new Map(prefix(A))).toEqual(aKeys);

    // 2. B logs in on the same device: B's store shows nothing of A's; A's keys unchanged
    const B = await login('carpenter-b@example.test');
    expect(B).not.toBe(A);
    await q().openJob('j1', TEXTS);
    expect(q().quote!.signed).toBeUndefined();
    expect(q().quote!.siteNote).toBeUndefined();
    expect(JSON.stringify(q())).not.toMatch(CUSTOMER);
    await q().update((x) => ({ ...x, siteNote: 'B note' }));
    expect(prefix(B).length).toBeGreaterThan(0);
    for (const [k, v] of prefix(B)) expect(v, k).not.toMatch(CUSTOMER);
    expect(new Map(prefix(A))).toEqual(aKeys);

    // 3. B's login ends from outside (expiry / NOT_INVITED: the shell signs out, its effect runs forgetOpenQuoteHere)
    await auth.signOut();
    forgetOpenQuoteHere();
    expect(q().quote).toBeNull();
    expect(new Map(prefix(A))).toEqual(aKeys);
    expect(prefix(B).length).toBeGreaterThan(0);

    // 4. A back in: the quote whole, customer details included; then A's login expires mid-edit and a save lands with
    //    no login: tied to A (the device's last login), not to anyone else
    expect(await login('carpenter-a@example.test')).toBe(A);
    await q().openJob('j1', TEXTS);
    expect(q().quote).toEqual(JSON.parse(saved));
    await auth.signOut();                                                // expired: the store still has the quote open
    await q().update((x) => ({ ...x, siteNote: `${NOTE} (after expiry)` }));
    const orphan = `ruler.quote.none.${A}.job.j1`;
    expect(JSON.parse(mem.get(orphan)!)).toMatchObject({ siteNote: `${NOTE} (after expiry)`, signed: SIGNED });
    expect(mem.get(aKey)).toBe(saved);
    forgetOpenQuoteHere();

    // 5. B logs in first: B never sees or adopts A's orphan; it waits
    expect(await login('carpenter-b@example.test')).toBe(B);
    await q().openJob('j1', TEXTS);
    expect(JSON.stringify(q())).not.toMatch(CUSTOMER);
    expect(mem.has(orphan)).toBe(true);
    for (const [k, v] of prefix(B)) expect(v, k).not.toMatch(CUSTOMER);
    await signOutAndForget();

    // 6. A logs in: the orphan moves into A's prefix (the newer save wins); A sees it; no orphan left
    expect(await login('carpenter-a@example.test')).toBe(A);
    expect(mem.has(orphan)).toBe(false);
    await q().openJob('j1', TEXTS);
    expect(q().quote).toMatchObject({ siteNote: `${NOTE} (after expiry)`, signed: SIGNED });
    expect([...mem.keys()].filter((k) => k.startsWith('ruler.quote.none.'))).toEqual([]);

    // 7. account delete (engine says yes): A's device data goes, B's stays
    const bKeys = new Map(prefix(B));
    expect(await deleteAccountHere()).toEqual({ ok: true, deviceCleared: true });
    expect(calls).toContain('DELETE /me');
    expect(deviceKeys().filter((k) => k.includes(A))).toEqual([]);
    expect(new Map(prefix(B))).toEqual(bKeys);
    expect(bKeys.size).toBeGreaterThan(0);
    expect(await auth.session()).toBeNull();
  });

  it('the shell wiring (no login → memory only, every login noted) and the T-033 strip gone', () => {
    const code = (f: string) => (readFileSync(new URL(f, import.meta.url), 'utf8') as string).replace(/\r\n/g, '\n');
    const shell = code('./ui/shell/Shell.tsx');
    // kept from T-034 (the Shell's effects need a browser: e2e 6c-6e run them); the deps.ts body checks became the
    // behaviour test above
    expect(shell).toMatch(/useEffect\(\(\) => \{ if \(session === null\) forgetOpenQuoteHere\(\); \}, \[session\]\);/);
    expect(shell).toMatch(/const end = refusal \? loginEnd\(refusal\.reason\) : null;\s*if \(!end\) return;\s*void auth\.signOut\(\); setSession\(null\);/);
    expect(shell).toMatch(/useEffect\(\(\) => \{ if \(session\) noteLogin\(session\.userId\); \}, \[session\]\);/);
    for (const f of ['./ui/shell/Shell.tsx', './ui/quote/deps.ts', './core/account.ts', './adapters/storage.ts']) {
      expect(code(f)).not.toMatch(/withoutCustomerData|rewriteDeviceKeys|jobQuoteKeys|forgetCustomerDataHere/);
    }
  });
});

// ---------------------------------------------------------------- T-035 item 1: orphan quotes tied to the last login
describe('T-035 item 1: a quote saved with no login is tied to the device\'s last login and moves in at its next login', () => {
  beforeEach(() => { mem.clear(); vi.stubGlobal('localStorage', ls); });
  afterEach(() => { vi.unstubAllGlobals(); });

  it('core: the orphan key, its owner, the moves (only the same account\'s), never another account\'s', () => {
    expect(orphanQuoteKey(ME, 'job.j1')).toBe(`ruler.quote.none.${ME}.job.j1`);
    expect(orphanQuoteKey(null, 'job.j1')).toBe('ruler.quote.none.job.j1');          // no login ever known: untied
    expect(orphanOwner(`ruler.quote.none.${ME}.settings`)).toBe(ME);
    for (const k of ['ruler.quote.none.job.j1', 'ruler.quote.none.settings', 'ruler.quote.none.pin', 'ruler.quote.none.pinTries']) expect(orphanOwner(k)).toBeNull();
    expect(orphanOwner(`ruler.quote.${ME}.job.j1`)).toBeUndefined();
    const keys = [`ruler.quote.none.${ME}.job.j1`, `ruler.quote.none.${ME}.settings`, `ruler.quote.none.${OTHER}.job.j2`, 'ruler.quote.none.job.j3',
      `ruler.quote.${OTHER}.job.j1`, LAST_LOGIN_KEY];
    expect(orphanMoves(keys, ME)).toEqual([
      { from: `ruler.quote.none.${ME}.job.j1`, to: `ruler.quote.${ME}.job.j1`, name: 'job.j1' },
      { from: `ruler.quote.none.${ME}.settings`, to: `ruler.quote.${ME}.settings`, name: 'settings' },
    ]);
    expect(orphanMoves(keys, OTHER).map((m) => m.from)).toEqual([`ruler.quote.none.${OTHER}.job.j2`]);
    for (const odd of ['', 'none', 'job', 'settings']) expect(orphanMoves(keys, odd)).toEqual([]);
  });

  it('core: merge – job and settings take the newer orphan; the code keeps the account\'s; the wrong-code wait never shrinks', () => {
    expect(mergedOrphanValue('job.j1', 'new', 'old')).toBe('new');
    expect(mergedOrphanValue('settings', 'new', 'old')).toBe('new');
    expect(mergedOrphanValue('job.j1', 'new', null)).toBe('new');
    expect(mergedOrphanValue('pin', 'orphanPin', 'accountPin')).toBe('accountPin');
    expect(mergedOrphanValue('pin', 'orphanPin', '')).toBe('orphanPin');            // cleared code: the orphan's
    const t = (fails: number, until: number) => JSON.stringify({ fails, until });
    expect(mergedOrphanValue('pinTries', t(1, 0), t(5, 9000))).toBe(t(5, 9000));
    expect(mergedOrphanValue('pinTries', t(6, 9999), t(5, 9000))).toBe(t(6, 9999));
    expect(mergedOrphanValue('pinTries', t(3, 0), t(1, 0))).toBe(t(3, 0));
    expect(mergedOrphanValue('pinTries', 'broken', t(1, 0))).toBe(t(1, 0));
  });

  it('device: no login → saves tied to the last login; another login first leaves them; the same login takes them', async () => {
    let user: string | null = null;
    const b = createDeviceQuoteBackend(async () => user);
    await b.saveJob('j0', signedQuote());                                   // no login ever on this device: untied (as before)
    expect(mem.has('ruler.quote.none.job.j0')).toBe(true);
    user = ME; await b.saveJob('j1', { ...emptyJobQuote(), siteNote: 'first' });
    expect(lastLogin()).toBe(ME);
    user = null;                                                           // ME's login expired mid-edit
    await b.saveJob('j1', signedQuote());
    await b.saveSettings({ business: 'Synthetic Carpentry' } as never);
    expect(Object.keys(Object.fromEntries(mem)).filter((k) => k.startsWith(`ruler.quote.none.${ME}.`)).sort())
      .toEqual([`ruler.quote.none.${ME}.job.j1`, `ruler.quote.none.${ME}.settings`]);
    // OTHER logs in first: reads nothing of ME's, adopts nothing; ME's orphans wait (and stay tied to ME)
    noteLogin(OTHER); user = OTHER;
    expect(await b.loadJob('j1')).toBeNull();
    expect(await b.loadSettings()).toBeNull();
    expect(mem.has(`ruler.quote.none.${ME}.job.j1`)).toBe(true);
    expect(deviceKeys().filter((k) => k.startsWith(`ruler.quote.${OTHER}.`))).toEqual([]);
    // OTHER's own login ends and a save lands: tied to OTHER now, not to ME
    user = null; await b.saveJob('j5', emptyJobQuote());
    expect(mem.has(`ruler.quote.none.${OTHER}.job.j5`)).toBe(true);
    // ME logs in: only ME's orphans move in (the newer one wins over ME's older copy)
    noteLogin(ME); user = ME;
    expect(await b.loadJob('j1')).toEqual(signedQuote());
    expect(await b.loadSettings()).toEqual({ business: 'Synthetic Carpentry' });
    expect(deviceKeys().filter((k) => k.startsWith(`ruler.quote.none.${ME}.`))).toEqual([]);
    expect(mem.has(`ruler.quote.none.${OTHER}.job.j5`)).toBe(true);
    expect(mem.has('ruler.quote.none.job.j0')).toBe(true);                  // untied: no account can be named for it
  });

  it('device: the first quote use under a login moves its orphans in, even before the shell noted the login', async () => {
    let user: string | null = ME;
    const b = createDeviceQuoteBackend(async () => user);
    await b.saveJob('j1', emptyJobQuote());
    user = null; await b.saveJob('j1', signedQuote());
    user = ME;
    expect(await b.loadJob('j1')).toEqual(signedQuote());
    expect(mem.has(`ruler.quote.none.${ME}.job.j1`)).toBe(false);
  });

  it('device: a move that cannot be written keeps the orphan (nothing lost) and is tried again at the next login', () => {
    mem.set(`ruler.quote.none.${ME}.job.j1`, 'orphan');
    const set = ls.setItem;
    ls.setItem = (k: string, v: string) => { if (k.startsWith(`ruler.quote.${ME}.`)) throw Object.assign(new Error('full'), { name: 'QuotaExceededError' }); set(k, v); };
    try { noteLogin(ME); } finally { ls.setItem = set; }
    expect(mem.get(`ruler.quote.none.${ME}.job.j1`)).toBe('orphan');
    expect(mem.has(`ruler.quote.${ME}.job.j1`)).toBe(false);
    noteLogin(ME);
    expect(mem.get(`ruler.quote.${ME}.job.j1`)).toBe('orphan');
    expect(mem.has(`ruler.quote.none.${ME}.job.j1`)).toBe(false);
  });

  it('account delete: removes this login\'s tied orphans and untied ones; another account\'s tied orphans stay', () => {
    const keys = [`ruler.quote.none.${ME}.job.j1`, `ruler.quote.none.${OTHER}.job.j2`, 'ruler.quote.none.job.j3', `ruler.quote.${ME}.pin`,
      `ruler.quote.${OTHER}.pin`, LAST_LOGIN_KEY];
    expect(accountDeviceKeys(keys, ME)).toEqual([`ruler.quote.none.${ME}.job.j1`, 'ruler.quote.none.job.j3', `ruler.quote.${ME}.pin`, LAST_LOGIN_KEY]);
    expect(accountDeviceKeys(keys, OTHER)).toEqual([`ruler.quote.none.${OTHER}.job.j2`, 'ruler.quote.none.job.j3', `ruler.quote.${OTHER}.pin`, LAST_LOGIN_KEY]);
  });
});

// ---------------------------------------------------------------- T-035 item 2: the no-time daily-limit text (D-200)
describe('T-035 item 2: the no-time USER_DAILY text names Israel time (D-200), he and en', () => {
  it('says midnight Israel time, not the account\'s time zone', () => {
    expect(en.reason.USER_DAILY_short).toMatch(/midnight Israel time/);
    expect(he.reason.USER_DAILY_short).toMatch(/בחצות לפי שעון ישראל/);
    for (const m of [he, en]) expect(m.reason.USER_DAILY_short).not.toMatch(/account's time zone|אזור הזמן של החשבון/);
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
