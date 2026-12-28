// T-145: fronts trimmed under the worktop in the picture, in a real browser (Chromium), Hebrew and English, on the local
// engine (fake login, fake map + render providers, $0, synthetic kitchen only).
//   The synthetic kitchen's map is given worktop groups (U / B) and two top-row base fronts get a top line 10 px too
//   high (on the dark line under the worktop), through the editor's own save. The fake render runs T-144's worktop band,
//   which trims those two fronts; the photo's latest_render lists them (worktop_trimmed).
//   Quote: the carpenter's price step shows "N fronts were trimmed under the worktop in the picture; check their top line
//   on the map" only when N > 0 (a note, not a price line, not in the total); the customer's estimate never shows it.
//   With the top lines back on the fronts and a new render, N = 0 and nothing shows.
//   Tablet (1366 × 1024) and phone (390 × 844): no sideways scroll.
// r2: 1-3 fronts are named in the note (as the map shows them); softer wording ("partly hidden under the worktop").
// Screenshots for the owner's eye go to RULER_E2E_SHOTS/T-145_r2 when set (demo data only).
import { randomUUID } from 'node:crypto';
import { mkdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { expect, test, type BrowserContext, type Page } from '@playwright/test';
import {
  API, BASE, cspGuard, DEVICE_TZ, emailLogin, exact, firstLoginSetup, knownUser, LANGS, LOCALE, msg, openLogin,
  PHOTO, PIN, pinClock, typePin, USERS, watchCsp, type Lang,
} from './helpers';

const SHOTS = process.env.RULER_E2E_SHOTS ?? '';
const MATERIAL = 'Synthetic board';
const RATE: Record<Lang, string> = { he: '500', en: '50' };
const WIDTH: Record<Lang, string> = { he: '600', en: '24' };
type Size = { width: number; height: number };
const TABLET: Size = { width: 1366, height: 1024 };
const PHONE: Size = { width: 390, height: 844 };
type Line = [[number, number], [number, number]];
type Front = { id: string; type?: string; kind?: string; group?: string; sides: string[] };
type EngineMap = { lines: Record<string, Line>; fronts: Front[] } & Record<string, unknown>;
const BASE_TOP_Y = 680;      // make_synthetic: the base fronts' top edge; the worktop's dark line runs y 672-680
const HIGH_Y = 670;          // 10 px too high: on that dark line (the worktop band trims it, T-144)

for (const lang of LANGS) {
  test.describe(`T-145 trimmed under the worktop (${lang})`, () => {
    test.describe.configure({ mode: 'serial' });
    const user = USERS[lang].t145;
    const email = `t145-${lang}@e2e.invalid`;
    const auth = { Authorization: `Bearer fake:${user}` };
    let ctx: BrowserContext;
    let page: Page;
    let job = '';
    let photo = '';
    let csp: string[] = [];
    let original: EngineMap | null = null;
    const t = (key: string, params?: Record<string, string | number>) => msg(lang, key, params);
    const btn = (key: string, params?: Record<string, string | number>) => page.getByRole('button', { name: exact(t(key, params)) });
    const at = (hash: string) => page.evaluate((h) => { location.hash = h; }, hash);
    const settle = () => page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => r(null)))));
    const reminder = () => page.locator('[data-worktop-trimmed]');
    const shot = async (name: string, size: Size, el?: string) => {
      if (!SHOTS) return;
      const dir = join(SHOTS, 'T-145_r2');
      mkdirSync(dir, { recursive: true });
      await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
      if (el) await page.locator(el).first().scrollIntoViewIfNeeded();
      await settle();
      await page.screenshot({ path: join(dir, `${name}_${size.width}x${size.height}_${lang}.png`) });
    };
    const noSideways = async (where: string) => {
      const w = await page.evaluate(() => ({ vw: innerWidth, doc: document.documentElement.scrollWidth, body: document.body.scrollWidth }));
      expect(Math.max(w.doc, w.body), `${where}: wider than the screen`).toBeLessThanOrEqual(w.vw);
    };
    const engineMap = async () => ((await (await page.request.get(`${API}/photos/${photo}/map`, { headers: auth })).json()) as
      { version: number; map: EngineMap });
    /** The map with worktop groups; `high` = how many top-row base fronts get the too-high top line. Saved, then
     * rendered; returns the photo's latest_render.worktop_trimmed. */
    const mapAndRender = async (high: number): Promise<string[]> => {
      const m = structuredClone(original!);
      const topY = (f: Front) => m.lines[f.sides[0]!]![0][1];
      for (const f of m.fronts) f.group = topY(f) < 600 ? 'U' : 'B';
      const row = m.fronts.filter((f) => Math.abs(topY(f) - BASE_TOP_Y) <= 6).sort((a, b) => m.lines[a.sides[3]!]![0][0] - m.lines[b.sides[3]!]![0][0]);
      expect(row.length, `top-row base fronts (top lines ${m.fronts.map(topY).join(', ')})`).toBeGreaterThanOrEqual(3);
      for (const f of [row[0]!, row[2]!].slice(0, high)) { const y = topY(f) - (BASE_TOP_Y - HIGH_Y); m.lines[f.sides[0]!] = [[0, y], [1800, y]]; }
      const r = page.request;
      const put = await r.put(`${API}/photos/${photo}/map`, { headers: auth, data: { map: m, base_version: null } });
      expect(put.status(), 'map saved').toBeLessThan(300);
      const rj = await r.post(`${API}/jobs/render`, { headers: auth, data: { photo_id: photo, request_id: randomUUID(), color: '#3B536B' } });
      expect(rj.status()).toBeLessThan(300);
      const jid = ((await rj.json()) as { job_id: string }).job_id;
      await expect.poll(async () => ((await (await r.get(`${API}/jobs/${jid}`, { headers: auth })).json()) as { status: string }).status,
        { timeout: 30_000 }).toBe('done');
      const ph = (await (await r.get(`${API}/photos/${photo}`, { headers: auth })).json()) as { latest_render: { job_id: string; worktop_trimmed?: string[] } };
      expect(ph.latest_render.job_id).toBe(jid);
      return ph.latest_render.worktop_trimmed ?? [];
    };
    const openPrice = async () => {
      // the quote screen reads the job's photos (and their newest renders) when it opens: leave it, then open it again
      await at('#/jobs');
      await expect(page.locator('.quote-screen')).toHaveCount(0);
      await at(`#/jobs/${job}/quote/price`);
      const pad = page.getByRole('group', { name: t('quote.gate.pad') });
      await expect(pad.or(btn('quote.price.showCustomer'))).toBeVisible();
      if (await pad.isVisible()) await typePin(page, PIN);
      await expect(btn('quote.price.showCustomer')).toBeVisible();
    };
    /** r2: the note with 1-3 names (as the map shows them, isolated); returns the names. */
    const namedNote = async (key: string, n: number): Promise<string[]> => {
      const esc = (x: string) => x.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
      const [a, b] = t(key, { n, names: '\u0000' }).split('\u0000') as [string, string];
      const re = new RegExp(`^${esc(a)}\u2066([^()]+)\u2069${esc(b)}$`);
      await expect(reminder()).toHaveText(re);
      const names = re.exec((await reminder().textContent())!.trim())![1]!.split(', ');
      expect(names).toHaveLength(n);
      for (const x of names) expect(x).toMatch(/^[A-Za-z0-9-]+$/);
      return names;
    };
    const customerHasNoNote = async () => {
      await expect(page.locator('tr.total-row')).toBeVisible();
      await expect(reminder()).toHaveCount(0);
      for (const k of ['quote.worktopTrimmed', 'quote.worktopTrimmedNamed', 'quote.worktopTrimmedNamed_one']) {
        const tail = t(k, { n: 2, names: 'x' }).split(';')[1]!.trim();      // "check their top line on the map." in either language
        await expect(page.getByText(tail, { exact: false })).toHaveCount(0);
      }
    };

    test.beforeAll(async ({ browser }) => {
      ctx = await browser.newContext({ baseURL: BASE, locale: LOCALE[lang], timezoneId: DEVICE_TZ[lang], viewport: TABLET });
      await watchCsp(ctx);
      await pinClock(ctx);
      page = await ctx.newPage();
      csp = cspGuard(page);
    });
    test.afterEach(() => { expect(csp, 'CSP violations').toEqual([]); });
    test.afterAll(async () => { await ctx?.close(); });

    test('1. a material, a job with one synthetic photo, its automatic map and a render that trims 2 fronts', async () => {
      await openLogin(page, lang);
      await knownUser(page, email, user);
      await emailLogin(page, lang, email);
      await firstLoginSetup(page, lang, user);
      await btn('quote.settings.open').click();
      await typePin(page, PIN);
      await btn('quote.setup.all').click();
      await page.getByRole('textbox', { name: exact(t('quote.settings.materialName', { n: 1 })) }).fill(MATERIAL);
      const unit = t(`quote.settings.perUnit.${lang === 'he' ? 'm2' : 'ft2'}`);
      await page.getByRole('textbox', { name: exact(t('quote.settings.rate', { unit, n: 1 })) }).fill(RATE[lang]);
      await expect(page.locator('[data-save="saved"]')).toBeVisible();
      const r = page.request;
      const p = await r.post(`${API}/projects`, { headers: auth, data: { title: lang === 'he' ? 'מטבח שיש' : 'Worktop kitchen', training_consent: false } });
      expect(p.status()).toBeLessThan(300);
      job = ((await p.json()) as { project_id: string }).project_id;
      const u = await r.post(`${API}/projects/${job}/photos?request_id=${randomUUID()}&allow_small=false`,
        { headers: { ...auth, 'Content-Type': 'image/jpeg' }, data: readFileSync(PHOTO) });
      expect(u.status()).toBeLessThan(300);
      photo = ((await u.json()) as { photo_id: string }).photo_id;
      const a = await r.post(`${API}/jobs/auto-map`, { headers: auth, data: { photo_id: photo, request_id: randomUUID(),
        provider_consent: true, consent_version: '2026-12-22' } });
      expect(a.status()).toBeLessThan(300);
      const jid = ((await a.json()) as { job_id: string }).job_id;
      await expect.poll(async () => ((await (await r.get(`${API}/jobs/${jid}`, { headers: auth })).json()) as { status: string }).status,
        { timeout: 30_000 }).toBe('done');
      original = (await engineMap()).map;
      expect(await mapAndRender(2)).toHaveLength(2);
    });

    test('2. price step (tablet): the reminder with N = 2, a note, not a price line', async () => {
      await at(`#/jobs/${job}/quote/scale`);
      await expect(page.getByRole('heading', { name: exact(t('quote.scale.step1')) })).toBeVisible();
      await page.locator('svg.scale-svg polygon[data-front]').first().click({ force: true });
      const width = page.locator('aside [data-scale-step="1"] .field input').first();
      await width.fill(WIDTH[lang]);
      await width.press('Tab');
      await btn('quote.scale.next').click();
      await expect(page).toHaveURL(new RegExp(`#/jobs/${job}/quote/price$`));
      await typePin(page, PIN);
      await expect(reminder()).toHaveAttribute('data-worktop-trimmed', '2');
      console.log(`T-145 r2 names (${lang}): ${(await namedNote('quote.worktopTrimmedNamed', 2)).join(', ')}`);
      await expect(reminder()).toHaveAttribute('role', 'note');
      await expect(page.locator('[data-quote-list] [data-worktop-trimmed]')).toHaveCount(0);
      await noSideways('price tablet');
      await shot('quote_price_worktop-trimmed', TABLET, '[data-worktop-trimmed]');
      await btn('quote.price.showCustomer').click();
      await expect(page).toHaveURL(new RegExp(`#/jobs/${job}/quote/estimate$`));
      await customerHasNoNote();
      await shot('quote_estimate_no-note', TABLET);
    });

    test('3. phone (390 × 844): the reminder fits, no sideways scroll; the customer copy has none', async () => {
      await page.setViewportSize(PHONE);
      await openPrice();
      await expect(reminder()).toHaveAttribute('data-worktop-trimmed', '2', { timeout: 15_000 });
      await noSideways('price phone');
      await shot('quote_price_worktop-trimmed', PHONE, '[data-worktop-trimmed]');
      await at(`#/jobs/${job}/quote/estimate`);
      await customerHasNoNote();
      await noSideways('estimate phone');
      await page.setViewportSize(TABLET);
    });

    test('4. one trimmed front: the one-front text (N = 1)', async () => {
      expect(await mapAndRender(1)).toHaveLength(1);
      await openPrice();
      await expect(reminder()).toHaveAttribute('data-worktop-trimmed', '1', { timeout: 15_000 });
      await namedNote('quote.worktopTrimmedNamed_one', 1);   // msg() has no plurals: the _one text itself
    });

    test('5. top lines back on the fronts and a new render: N = 0, no reminder', async () => {
      expect(await mapAndRender(0)).toEqual([]);
      await openPrice();
      await expect(page.locator('[data-quote-list]')).toBeVisible();
      await expect(reminder()).toHaveCount(0);
      await at(`#/jobs/${job}/quote/estimate`);
      await customerHasNoNote();
    });
  });
}
