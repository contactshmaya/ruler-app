// T-155 r2: a map edit in the editor whose save has not reached the engine yet survives the job opening again at once
// (back to the kitchen screen right after the edit). Before, the kitchen screen's load read the engine's older copy and
// put it back: the deleted front came back on screen. Tablet landscape, Hebrew + English, local engine (fake login, fake
// map provider, $0, synthetic kitchen only, rule A9). The map save is held in the browser (route) until the check.
import { randomUUID } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { expect, test, type BrowserContext, type Page } from '@playwright/test';
import {
  API, BASE, corners, cspGuard, DEVICE_TZ, emailLogin, engine, firstLoginSetup, fitToScreen, knownUser, LANGS, LOCALE, openLogin,
  PHOTO, USERS, watchCsp, pinClock, type MapJson,
} from './helpers';

for (const lang of LANGS) {
  test.describe(`T-155 r2 map edit kept on a quick re-open (${lang})`, () => {
    test.describe.configure({ mode: 'serial' });
    const user = USERS[lang]?.t155 ?? '';
    const email = `t155-${lang}@e2e.invalid`;
    const auth = { Authorization: `Bearer fake:${user}` };
    let ctx: BrowserContext;
    let page: Page;
    let csp: string[] = [];
    let job = '';
    let photo = '';
    const go = async (hash: string) => { await page.evaluate((h) => { location.hash = h; }, hash); };
    const chips = () => page.locator(`.k-row[data-photo="${photo}"] button.k-front`);

    test.beforeAll(async ({ browser }) => {
      ctx = await browser.newContext({ baseURL: BASE, locale: LOCALE[lang], timezoneId: DEVICE_TZ[lang], viewport: { width: 1366, height: 1024 } });
      await watchCsp(ctx);
      await pinClock(ctx);
      page = await ctx.newPage();
      csp = cspGuard(page);
    });
    test.afterEach(() => { expect(csp, 'CSP violations').toEqual([]); });
    test.afterAll(async () => { await ctx?.close(); });

    test('0. a job with one synthetic photo and its automatic map', async () => {
      await openLogin(page, lang);
      await knownUser(page, email, user);
      await emailLogin(page, lang, email);
      await firstLoginSetup(page, lang, user);
      const r = page.request;
      const p = await r.post(`${API}/projects`, { headers: auth, data: { title: lang === 'he' ? 'מטבח לדוגמה' : 'Sample kitchen', training_consent: false } });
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
    });

    test('1. a front deleted in the editor, then straight to the kitchen screen while the save is on its way: it stays deleted', async () => {
      const m0 = ((await engine(page.request, user, 'GET', `/photos/${photo}/map`)).body as unknown as { map: MapJson }).map;
      await go(`#/jobs/${job}/kitchen`);
      await expect(chips().first()).toBeVisible({ timeout: 20_000 });
      const n0 = await chips().count();
      expect(n0).toBeGreaterThanOrEqual(2);

      await go(`#/jobs/${job}/photo/${photo}/map`);
      const canvas = page.locator('canvas.editor-canvas');
      await expect(canvas).toHaveAttribute('data-view', 'fit', { timeout: 20_000 });
      // the map's save waits here until the kitchen screen has loaded (a slow line)
      let release!: () => void;
      const held = new Promise<void>((r) => { release = r; });
      let puts = 0;
      await page.route('**/cloud/api/v1/photos/*/map', async (r) => {
        if (r.request().method() === 'PUT') { puts += 1; await held; }
        await r.continue();
      });
      const f = (m0.fronts as { id: string; type?: string }[]).find((x) => x.type === 'front')!;
      const c = corners(m0, f.id);
      const mid: [number, number] = [c.reduce((s, p) => s + p[0], 0) / c.length, c.reduce((s, p) => s + p[1], 0) / c.length];
      const at = fitToScreen((await canvas.boundingBox())!, mid);
      await page.mouse.click(at[0], at[1]);                  // select the front
      await page.keyboard.press('Delete');                    // and delete it
      await expect.poll(() => puts).toBe(1);                   // its save is on its way (held)

      await go(`#/jobs/${job}/kitchen`);                       // the job opens again at once
      await expect(chips().first()).toBeVisible({ timeout: 20_000 });   // the kitchen screen's load has answered
      await expect(chips()).toHaveCount(n0 - 1);

      release();
      await expect.poll(async () => ((await engine(page.request, user, 'GET', `/photos/${photo}/map`)).body as unknown as { map: MapJson }).map.fronts.length,
        { timeout: 15_000 }).toBe(m0.fronts.length - 1);
      await page.unroute('**/cloud/api/v1/photos/*/map');
      await page.reload();                                      // the engine's copy now: still deleted
      await expect(chips().first()).toBeVisible({ timeout: 20_000 });
      await expect(chips()).toHaveCount(n0 - 1);
    });
  });
}
