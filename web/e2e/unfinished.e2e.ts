// T-094: an automatic map that came back unfinished (the agent hit the deadline after a checked map) is shown as mapped,
// with a "needs checking" chip and a plain notice, Hebrew and English, in a real browser. r2: the flag is the engine's
// (job row), so it is still there after a reload and after a map edit (a new map version); only the carpenter's
// "Mark as checked" clears it, and that stays cleared after a reload. Local engine (fake login, fake providers, $0,
// synthetic kitchen only): the e2e engine's fake map provider answers the 1700 px copy of the synthetic kitchen as the
// agent does after a deadline stop (scripts/e2e_engine.py UNFINISHED_W). At 390 px the notice is full width under the
// photo row (owner's eye). Owner's-eye shots (D-143): only when RULER_E2E_SHOTS names a folder (rule A9).
import { randomUUID } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { expect, test, type BrowserContext, type Page } from '@playwright/test';
import {
  API, BASE, cspGuard, DEVICE_TZ, emailLogin, exact, firstLoginSetup, knownUser, LANGS, LOCALE, msg, openLogin,
  UNFINISHED_PHOTO, USERS, watchCsp, pinClock,
} from './helpers';

const SHOTS = process.env.RULER_E2E_SHOTS ?? '';
const SIZES = [{ width: 1366, height: 1024 }, { width: 390, height: 844 }] as const;

for (const lang of LANGS) {
  test.describe(`unfinished automatic map (${lang})`, () => {
    test.describe.configure({ mode: 'serial' });
    const user = USERS[lang].unfinished;
    const email = `unfinished-${lang}@e2e.invalid`;
    let ctx: BrowserContext;
    let page: Page;
    let csp: string[] = [];
    let job = '';
    let photo = '';
    const t = (key: string, params?: Record<string, string | number>) => msg(lang, key, params);
    const auth = { Authorization: `Bearer fake:${user}` };
    const note = () => page.locator('[data-map-unfinished="deadline"]');
    const card = () => page.locator('article.job').first();
    const openProcessing = async () => {
      await page.evaluate(() => { location.hash = '#/jobs'; });
      await page.evaluate((j) => { location.hash = `#/jobs/${j}/processing`; }, job);
      await expect(card()).toHaveAttribute('data-stage', 'mapped', { timeout: 30_000 });
    };
    // a reload starts the app in Hebrew (the language pick is not kept on the device today): pick English again
    const reload = async () => {
      await page.reload();
      if (lang === 'en') await page.getByRole('button', { name: exact(msg('he', 'lang.other')) }).click();
    };
    const settle = () => page.evaluate(() => new Promise((res) => requestAnimationFrame(() => requestAnimationFrame(() => res(null)))));
    const shots = async (name: string) => {
      if (!SHOTS) return;
      for (const size of SIZES) {
        await page.setViewportSize(size);
        await page.waitForFunction(() => [...document.images].every((i) => i.complete && i.naturalWidth > 0));
        await settle();
        await page.screenshot({ path: join(SHOTS, `r2_${name}_${size.width}x${size.height}_${lang}.png`) });
      }
      await page.setViewportSize(SIZES[0]);
    };

    test.beforeAll(async ({ browser }) => {
      ctx = await browser.newContext({ baseURL: BASE, locale: LOCALE[lang], timezoneId: DEVICE_TZ[lang], viewport: { ...SIZES[0] } });
      await watchCsp(ctx);
      await pinClock(ctx);
      page = await ctx.newPage();
      csp = cspGuard(page);
    });
    test.afterEach(() => { expect(csp, 'CSP violations').toEqual([]); });
    test.afterAll(async () => { await ctx?.close(); });

    test('1. the map comes back unfinished: mapped, "needs checking" chip, the notice and its mark button', async () => {
      await openLogin(page, lang);
      await knownUser(page, email, user);
      await emailLogin(page, lang, email);
      await firstLoginSetup(page, lang, user);
      const r = page.request;
      const p = await r.post(`${API}/projects`, { headers: auth, data: { title: `T-094 ${lang}`, training_consent: false } });
      expect(p.status()).toBeLessThan(300);
      job = ((await p.json()) as { project_id: string }).project_id;
      const u = await r.post(`${API}/projects/${job}/photos?request_id=${randomUUID()}&allow_small=false`,
        { headers: { ...auth, 'Content-Type': 'image/jpeg' }, data: readFileSync(UNFINISHED_PHOTO) });
      expect(u.status()).toBeLessThan(300);
      photo = ((await u.json()) as { photo_id: string }).photo_id;
      await page.evaluate((j) => { location.hash = `#/jobs/${j}/processing`; }, job);
      await page.locator('[data-map-consent-send]').click();
      await expect(note()).toBeVisible({ timeout: 30_000 });
      await expect(note()).toContainText(t('shell.unfinished.title'));
      await expect(note()).toContainText(t('shell.unfinished.deadline'));
      await expect(card()).toHaveAttribute('data-stage', 'mapped');
      await expect(card().locator('.chip')).toHaveText(exact(t('shell.unfinished.chip')));
      await expect(note().getByRole('button', { name: exact(t('shell.unfinished.markChecked')) })).toBeEnabled();
      await expect(card().getByRole('button', { name: exact(t('shell.processing.openMap')) })).toBeEnabled();
    });

    test('2. after a map edit (version 2) and a reload the flag is still there; at 390 the notice is full width', async () => {
      const r = page.request;
      const m = (await (await r.get(`${API}/photos/${photo}/map`, { headers: auth })).json()) as { version: number; map: unknown };
      const put = await r.put(`${API}/photos/${photo}/map`, { headers: auth, data: { map: m.map, base_version: m.version } });
      expect(put.status()).toBe(200);
      expect(((await put.json()) as { version: number }).version).toBe(m.version + 1);
      await reload();
      await openProcessing();
      await expect(note()).toBeVisible();
      await expect(card().locator('.chip')).toHaveText(exact(t('shell.unfinished.chip')));
      await page.setViewportSize(SIZES[1]);
      const [n, c] = [await note().boundingBox(), await card().boundingBox()];
      const thumb = await card().locator('.thumb').boundingBox();
      expect(n && c && thumb).toBeTruthy();
      expect(n!.width).toBeGreaterThan(c!.width - 60);                       // the card's whole inner width
      expect(n!.y).toBeGreaterThanOrEqual(thumb!.y + thumb!.height - 1);     // under the photo row
      await page.setViewportSize(SIZES[0]);
      await shots('after_reload');
    });

    test('3. "Mark as checked" clears it, and it stays cleared after a reload', async () => {
      await note().getByRole('button', { name: exact(t('shell.unfinished.markChecked')) }).click();
      await expect(note()).toHaveCount(0);
      await expect(card().locator('.chip')).toHaveText(exact(t('shell.stage.mapped')));
      await shots('checked');
      await reload();
      await openProcessing();
      await expect(note()).toHaveCount(0);
      const got = (await (await page.request.get(`${API}/projects/${job}`, { headers: auth })).json()) as { photos: { map_unfinished: unknown }[] };
      expect(got.photos[0]!.map_unfinished).toBeNull();
    });
  });
}
