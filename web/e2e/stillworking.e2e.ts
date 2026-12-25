// T-095 (D-250): while a photo maps, the processing screen shows a moving elapsed time, an honest expectation, after
// about 2 min a calmer line, and "You can leave this screen" once the map has begun – Hebrew and English, real browser.
// The leave line is only true if the job carries on with the screen closed and the map is there on return: test 3
// closes the tab while the map still runs, lets the engine finish with no app open, and opens the screen again.
// Local engine (fake login, fake providers, $0, synthetic kitchen only): the e2e engine holds the automatic map of the
// 1650 px copy of the synthetic kitchen while the run's hold file exists (scripts/e2e_engine.py HOLD_W). The browser
// clock is Playwright's (pinned to the engine's run clock), so "2 minutes" is a clock jump, not a real wait.
// Owner's-eye shots (D-143): only when RULER_E2E_SHOTS names a folder (rule A9).
import { randomUUID } from 'node:crypto';
import { existsSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { expect, test, type BrowserContext, type Page } from '@playwright/test';
import {
  API, BASE, cspGuard, DEVICE_TZ, emailLogin, exact, firstLoginSetup, HOLD_FILE, knownUser, LANGS, LOCALE, msg, openLogin,
  pinClock, SLOW_PHOTO, USERS, watchCsp,
} from './helpers';

const SHOTS = process.env.RULER_E2E_SHOTS ?? '';
const SIZES = [{ width: 1366, height: 1024 }, { width: 390, height: 844 }] as const;
const release = () => { if (existsSync(HOLD_FILE)) rmSync(HOLD_FILE); };

for (const lang of LANGS) {
  test.describe(`still working while a photo maps (${lang})`, () => {
    test.describe.configure({ mode: 'serial' });
    const user = USERS[lang].waiting;
    const email = `waiting-${lang}@e2e.invalid`;
    let ctx: BrowserContext;
    let page: Page;
    let csp: string[] = [];
    let job = '';
    let photo = '';
    let leftBefore = -1;
    const t = (key: string, params?: Record<string, string | number>) => msg(lang, key, params);
    const auth = { Authorization: `Bearer fake:${user}` };
    const card = () => page.locator('article.job').first();
    const wait = () => card().locator('[data-map-wait]');
    const elapsed = () => card().locator('[data-map-elapsed]');
    const leave = () => page.locator('[data-map-leave]');
    const settle = () => page.evaluate(() => new Promise((res) => requestAnimationFrame(() => requestAnimationFrame(() => res(null)))));
    const shots = async (name: string) => {
      if (!SHOTS) return;
      for (const size of SIZES) {
        await page.setViewportSize(size);
        await page.waitForFunction(() => [...document.images].every((i) => i.complete && i.naturalWidth > 0));
        await settle();
        await page.screenshot({ path: join(SHOTS, `${name}_${size.width}x${size.height}_${lang}.png`) });
      }
      await page.setViewportSize(SIZES[0]);
    };
    const mapsLeft = async () => ((await (await page.request.get(`${API}/me`, { headers: auth })).json()) as
      { limits: { maps_left_today: number } }).limits.maps_left_today;

    test.beforeAll(async ({ browser }) => {
      ctx = await browser.newContext({ baseURL: BASE, locale: LOCALE[lang], timezoneId: DEVICE_TZ[lang], viewport: { ...SIZES[0] } });
      await watchCsp(ctx);
      await pinClock(ctx);
      page = await ctx.newPage();
      csp = cspGuard(page);
    });
    test.afterEach(() => { expect(csp, 'CSP violations').toEqual([]); });
    test.afterAll(async () => { release(); await ctx?.close(); });

    test('1. the map starts: the elapsed time moves, the expectation line, no leave line yet, no percentage', async () => {
      await openLogin(page, lang);
      await knownUser(page, email, user);
      await emailLogin(page, lang, email);
      await firstLoginSetup(page, lang, user);
      const r = page.request;
      const p = await r.post(`${API}/projects`, { headers: auth, data: { title: `T-095 ${lang}`, training_consent: false } });
      expect(p.status()).toBeLessThan(300);
      job = ((await p.json()) as { project_id: string }).project_id;
      const u = await r.post(`${API}/projects/${job}/photos?request_id=${randomUUID()}&allow_small=false`,
        { headers: { ...auth, 'Content-Type': 'image/jpeg' }, data: readFileSync(SLOW_PHOTO) });
      expect(u.status()).toBeLessThan(300);
      photo = ((await u.json()) as { photo_id: string }).photo_id;
      leftBefore = await mapsLeft();
      writeFileSync(HOLD_FILE, 'hold');                       // the engine holds this photo's map until it is removed
      await page.evaluate((j) => { location.hash = `#/jobs/${j}/processing`; }, job);
      await page.locator('[data-map-consent-send]').click();
      await expect(card()).toHaveAttribute('data-stage', 'mapping', { timeout: 30_000 });
      await expect(wait()).toHaveAttribute('data-map-wait', 'start');
      await expect(wait()).toContainText(t('shell.processing.wait.start'));
      await expect(elapsed()).toHaveText(/\d:\d\d/);
      const first = await elapsed().textContent();
      await expect.poll(() => elapsed().textContent(), { timeout: 5_000 }).not.toBe(first);   // it moves
      await expect(leave()).toHaveCount(0);
      await expect(card().locator('.chip')).toHaveText(exact(t('shell.stage.mapping')));
      expect(await page.locator('.content').innerText()).not.toMatch(/\d\s*%/);
      await shots('1_start');
    });

    test('2. after 30 s the leave line; after about 2 min the calmer line; past 5 min "longer than usual" (the leave line stays)', async () => {
      await page.clock.fastForward(35_000);
      await expect(leave()).toBeVisible();
      await expect(leave()).toHaveText(exact(t('shell.processing.wait.leave')));
      await expect(wait()).toHaveAttribute('data-map-wait', 'leave');
      await expect(wait()).toContainText(t('shell.processing.wait.start'));
      await expect(elapsed()).toHaveText(/0:[3-5]\d/);
      await shots('3_leave');
      await page.clock.fastForward(90_000);                    // about 2:10 in all
      await expect(wait()).toHaveAttribute('data-map-wait', 'long');
      await expect(wait()).toContainText(t('shell.processing.wait.long'));
      await expect(elapsed()).toHaveText(/2:\d\d/);
      await expect(leave()).toBeVisible();
      await expect(card()).toHaveAttribute('data-stage', 'mapping');
      await shots('2_two_min');
      await page.clock.fastForward(180_000);                   // past 5 min: "longer than usual" (owner's eye r1)
      await expect(wait()).toHaveAttribute('data-map-wait', 'late');
      await expect(wait()).toContainText(t('shell.processing.wait.late'));
      await expect(elapsed()).toHaveText(/5:\d\d/);
      await expect(leave()).toBeVisible();
      await expect(card()).toHaveAttribute('data-stage', 'mapping');
      await shots('5_late');
    });

    test('3. leave: the tab is closed while the map runs; the engine finishes alone; back, the map is there (one map)', async () => {
      await page.close();                                      // the screen is gone: no app polls this job any more
      const r = ctx.request;
      expect((await r.get(`${API}/photos/${photo}/map`, { headers: auth })).status()).toBe(404);   // still running
      release();                                               // the engine's map now finishes, with no app open
      await expect.poll(async () => (await r.get(`${API}/photos/${photo}/map`, { headers: auth })).status(),
        { timeout: 30_000 }).toBe(200);
      page = await ctx.newPage();
      csp = cspGuard(page);
      await page.goto('/app');                               // a new tab: the app starts (in Hebrew), still logged in
      if (lang === 'en') await page.getByRole('button', { name: exact(msg('he', 'lang.other')) }).click();
      await page.evaluate((j) => { location.hash = `#/jobs/${j}/processing`; }, job);
      await expect(card()).toHaveAttribute('data-stage', 'mapped', { timeout: 30_000 });
      await expect(card().locator('.chip')).toHaveText(exact(t('shell.stage.mapped')));
      await expect(wait()).toHaveCount(0);
      await expect(leave()).toHaveCount(0);
      await expect(page.locator('[data-map-consent]')).toHaveCount(0);
      await expect(card().getByRole('button', { name: exact(t('shell.processing.openMap')) })).toBeEnabled();
      expect(await mapsLeft()).toBe(leftBefore - 1);           // one map counted: the return started no second map
      await shots('4_back_mapped');
    });
  });
}
