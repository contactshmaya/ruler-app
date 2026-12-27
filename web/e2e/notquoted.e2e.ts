// T-131 part 1 / T-132 B (D-289): the two reasons for "not in quote" in a real browser (Chromium), Hebrew and English,
// on the local engine (fake login, fake map + render providers, $0, synthetic kitchen only).
//   Editor: a selected door shows "In quote / Not in quote / Not a front"; "Not in quote" opens the reason, "Not our
//   work" picked (the old look: not painted); "Can't be measured in this photo" is saved on the engine as
//   quote false + not_quoted paint_only (painted, not priced); back to "Not our work" saves not_replaced.
//   Quote: the price step and the customer's estimate list "Fronts to measure on site: 1" with no price; the price
//   does not change with it (a paint-only front is never priced).
//   Tablet (1366 × 1024) and phone (390 × 844): every reason button is a ≥ 44 px target and nothing scrolls sideways.
// Screenshots for the owner's eye go to RULER_E2E_SHOTS/T-131 when set (demo data only).
import { randomUUID } from 'node:crypto';
import { mkdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { expect, test, type BrowserContext, type Page } from '@playwright/test';
import {
  API, BASE, corners, cspGuard, DEVICE_TZ, emailLogin, exact, firstLoginSetup, fitToScreen, knownUser, LANGS, LOCALE, msg, openLogin,
  PHOTO, PIN, pinClock, typePin, USERS, watchCsp, type Lang, type MapJson,
} from './helpers';

const SHOTS = process.env.RULER_E2E_SHOTS ?? '';
const MATERIAL = 'Synthetic board';
const RATE: Record<Lang, string> = { he: '500', en: '50' };
const WIDTH: Record<Lang, string> = { he: '600', en: '24' };
type Size = { width: number; height: number };
const TABLET: Size = { width: 1366, height: 1024 };
const PHONE: Size = { width: 390, height: 844 };
type Front = { id: string; type?: string; kind?: string; quote?: boolean; not_quoted?: string };

for (const lang of LANGS) {
  test.describe(`T-131 not-in-quote reasons (${lang})`, () => {
    test.describe.configure({ mode: 'serial' });
    const user = USERS[lang].notquoted;
    const email = `notquoted-${lang}@e2e.invalid`;
    const auth = { Authorization: `Bearer fake:${user}` };
    let ctx: BrowserContext;
    let page: Page;
    let job = '';
    let photo = '';
    let door = '';
    let csp: string[] = [];
    const t = (key: string, params?: Record<string, string | number>) => msg(lang, key, params);
    const btn = (key: string, params?: Record<string, string | number>) => page.getByRole('button', { name: exact(t(key, params)) });
    const at = (hash: string) => page.evaluate((h) => { location.hash = h; }, hash);
    const settle = () => page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => r(null)))));
    const engineMap = async () => ((await (await page.request.get(`${API}/photos/${photo}/map`, { headers: auth })).json()) as
      { version: number; map: MapJson & { fronts: Front[] } });
    const mark = async () => { const f = (await engineMap()).map.fronts.find((x) => x.id === door)!; return [f.quote ?? null, f.not_quoted ?? null]; };
    const group = () => page.locator('[data-quote-class]');
    const reasons = () => page.locator('[data-not-quoted-reason]').getByRole('radio');
    const reason = (r: 'notReplaced' | 'paintOnly') => page.getByRole('radio', { name: exact(t(`quoteClass.reason.${r}`)) });
    const shot = async (name: string, size: Size, el?: string) => {
      if (!SHOTS) return;
      const dir = join(SHOTS, 'T-131');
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
    const selectDoor = async () => {
      await at(`#/jobs/${job}/photo/${photo}/map`);
      const canvas = page.locator('canvas.editor-canvas');
      await expect(canvas).toHaveAttribute('data-view', 'fit', { timeout: 30_000 });
      await settle();
      const m = (await engineMap()).map;
      const c = corners(m, door);
      const mid: [number, number] = [c.reduce((s, p) => s + p[0], 0) / 4, c.reduce((s, p) => s + p[1], 0) / 4];
      const [x, y] = fitToScreen((await canvas.boundingBox())!, mid);
      await page.mouse.click(x, y);
      await expect(group()).toBeVisible();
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

    test('1. a material, a job with one synthetic photo and its automatic map', async () => {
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
      const p = await r.post(`${API}/projects`, { headers: auth, data: { title: lang === 'he' ? 'מטבח סיבות' : 'Reasons kitchen', training_consent: false } });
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
      const doors = (await engineMap()).map.fronts.filter((f) => (f.type ?? 'front') === 'front' && f.kind === 'door');
      expect(doors.length).toBeGreaterThan(1);
      door = doors[0]!.id;
      expect(await mark()).toEqual([null, null]);
    });

    test('2. editor (tablet): not in quote → the reason, "not our work" first; "can\'t be measured" saves paint_only; back saves not_replaced', async () => {
      await selectDoor();
      const g = group();
      await expect(g.getByRole('button', { name: exact(t('quoteClass.quoted')) })).toHaveAttribute('aria-pressed', 'true');
      await expect(reasons()).toHaveCount(0);                        // in the quote: no reason to give
      await g.getByRole('button', { name: exact(t('quoteClass.notQuoted')) }).click();
      await expect(g.getByRole('button', { name: exact(t('quoteClass.notQuoted')) })).toHaveAttribute('aria-pressed', 'true');
      await expect(reasons()).toHaveCount(2);
      await expect(reason('notReplaced')).toHaveAttribute('aria-checked', 'true');
      await expect(reason('paintOnly')).toHaveAttribute('aria-checked', 'false');
      await expect(page.getByText(t('quoteClass.hintNotReplaced'))).toBeVisible();
      await expect.poll(mark, { timeout: 15_000 }).toEqual([false, 'not_replaced']);
      await shot('editor_reason_not-ours', TABLET, '[data-not-quoted-reason]');
      await reason('paintOnly').click();
      await expect(reason('paintOnly')).toHaveAttribute('aria-checked', 'true');
      await expect(page.getByText(t('quoteClass.hintPaintOnly'))).toBeVisible();
      await expect(page.getByText(t('front.isPaintOnly'))).toBeVisible();
      await expect.poll(mark, { timeout: 15_000 }).toEqual([false, 'paint_only']);
      for (const b of await reasons().all()) expect((await b.boundingBox())!.height).toBeGreaterThanOrEqual(44);
      await noSideways('editor tablet');
      await shot('editor_reason_cant-measure', TABLET, '[data-not-quoted-reason]');
      await reason('notReplaced').click();
      await expect.poll(mark, { timeout: 15_000 }).toEqual([false, 'not_replaced']);
      await reason('paintOnly').click();                              // left as "can't be measured" for the quote
      await expect.poll(mark, { timeout: 15_000 }).toEqual([false, 'paint_only']);
    });

    test('3. quote (tablet): the price step and the estimate list "fronts to measure on site: 1", not priced', async () => {
      await at(`#/jobs/${job}/quote/scale`);
      await expect(page.getByRole('heading', { name: exact(t('quote.scale.step1')) })).toBeVisible();
      await page.locator(`svg.scale-svg polygon[data-front]:not([data-front="${door}"])`).first().click({ force: true });
      const width = page.locator('aside [data-scale-step="1"] .field input').first();
      await width.fill(WIDTH[lang]);
      await width.press('Tab');
      await btn('quote.scale.next').click();
      await expect(page).toHaveURL(new RegExp(`#/jobs/${job}/quote/price$`));
      await typePin(page, PIN);
      const line = page.locator('[data-measure-on-site]');
      await expect(line).toHaveAttribute('data-measure-on-site', '1');
      await expect(line).toContainText(t('quote.measureOnSite', { n: 1 }));
      await expect(line).toContainText(t('quote.measureOnSiteNoPrice'));
      await noSideways('price tablet');
      await shot('quote_price_measure-on-site', TABLET, '[data-measure-on-site]');
      await btn('quote.price.showCustomer').click();
      await expect(page).toHaveURL(new RegExp(`#/jobs/${job}/quote/estimate$`));
      const row = page.locator('tr.measure-on-site');
      await expect(row).toHaveCount(1);
      await expect(row).toContainText(t('quote.measureOnSite', { n: 1 }));
      await expect(row.locator('td.v')).toHaveText(t('quote.measureOnSiteNoPrice'));
      await shot('quote_estimate_measure-on-site', TABLET, 'tr.measure-on-site');
    });

    test('4. the price does not change with the paint-only front; "not our work" hides the line', async () => {
      const total = async () => (await page.locator('tr.total-row td.v').textContent())!.trim();
      const withLine = await total();
      await at(`#/jobs/${job}/photo/${photo}/map`);
      await selectDoor();
      await reason('notReplaced').click();
      await expect.poll(mark, { timeout: 15_000 }).toEqual([false, 'not_replaced']);
      await at(`#/jobs/${job}/quote/estimate`);
      await expect(page.locator('tr.total-row')).toBeVisible();
      await expect(page.locator('tr.measure-on-site')).toHaveCount(0);
      expect(await total()).toBe(withLine);
      await selectDoor();
      await reason('paintOnly').click();
      await expect.poll(mark, { timeout: 15_000 }).toEqual([false, 'paint_only']);
    });

    test('5. phone (390 × 844): the reason toggle and the quote line fit, ≥ 44 px targets, no sideways scroll', async () => {
      await page.setViewportSize(PHONE);
      await selectDoor();
      await expect(reason('paintOnly')).toHaveAttribute('aria-checked', 'true');
      for (const b of await reasons().all()) expect((await b.boundingBox())!.height).toBeGreaterThanOrEqual(44);
      await noSideways('editor phone');
      await shot('editor_reason_cant-measure', PHONE, '[data-not-quoted-reason]');
      await reason('notReplaced').click();
      await expect(reason('notReplaced')).toHaveAttribute('aria-checked', 'true');
      await shot('editor_reason_not-ours', PHONE, '[data-not-quoted-reason]');
      await reason('paintOnly').click();
      await expect.poll(mark, { timeout: 15_000 }).toEqual([false, 'paint_only']);
      await at(`#/jobs/${job}/quote/price`);
      const pad = page.getByRole('group', { name: t('quote.gate.pad') });
      await expect(pad.or(btn('quote.price.showCustomer'))).toBeVisible();
      if (await pad.isVisible()) await typePin(page, PIN);
      const line = page.locator('[data-measure-on-site]');
      await expect(line).toHaveAttribute('data-measure-on-site', '1', { timeout: 15_000 });
      await noSideways('price phone');
      await shot('quote_price_measure-on-site', PHONE, '[data-measure-on-site]');
      await at(`#/jobs/${job}/quote/estimate`);
      await expect(page.locator('tr.measure-on-site')).toHaveCount(1);
      await noSideways('estimate phone');
      await shot('quote_estimate_measure-on-site', PHONE, 'tr.measure-on-site');
    });
  });
}
