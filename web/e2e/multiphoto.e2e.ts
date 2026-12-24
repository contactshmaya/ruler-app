// T-041 part A (D-210): a job with 3 photos where only photo 2 has a map, in a real browser (Chromium, tablet
// landscape), Hebrew and English, on the local engine (fake login, fake map + render providers, $0, synthetic kitchen
// only). The render step opens photo 2 (the first mapped photo), not photo 1; its chips list every photo, mapped ones
// first; each photo keeps its own preview; the quote's back-link opens photo 2; the customer's estimate shows photo 2.
// T-041b: after a reload both still show photo 2's preview (the engine's latest_render); unmapped photos have no button.
import { randomUUID } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { expect, test, type BrowserContext, type Page } from '@playwright/test';
import { engineStrings } from './pdf';
import {
  API, BASE, cspGuard, DEVICE_TZ, emailLogin, exact, firstLoginSetup, knownUser, LANGS, LOCALE, msg, openLogin, PHOTO, USERS, watchCsp, pinClock,
} from './helpers';

for (const lang of LANGS) {
  test.describe(`several photos, one mapped (${lang})`, () => {
    test.describe.configure({ mode: 'serial' });
    const user = USERS[lang].multi;
    const email = `multi-${lang}@e2e.invalid`;
    let ctx: BrowserContext;
    let page: Page;
    let job = '';
    let photos: string[] = [];
    let csp: string[] = [];
    const t = (key: string, params?: Record<string, string | number>) => msg(lang, key, params);
    const auth = { Authorization: `Bearer fake:${user}` };
    const steps = () => page.getByRole('navigation', { name: t('shell.steps.title') });

    test.beforeAll(async ({ browser }) => {
      ctx = await browser.newContext({ baseURL: BASE, locale: LOCALE[lang], timezoneId: DEVICE_TZ[lang], viewport: { width: 1366, height: 1024 } });
      await watchCsp(ctx);
      await pinClock(ctx);                    // T-062: the run's pinned clock
      page = await ctx.newPage();
      csp = cspGuard(page);
    });
    test.afterEach(() => { expect(csp, 'CSP violations').toEqual([]); });
    test.afterAll(async () => { await ctx?.close(); });

    test('1. login; a job with 3 synthetic photos through the engine; only photo 2 gets an automatic map', async () => {
      await openLogin(page, lang);
      await knownUser(page, email, user);
      await emailLogin(page, lang, email);
      await firstLoginSetup(page, lang, user);
      const r = page.request;
      const p = await r.post(`${API}/projects`, { headers: auth, data: { title: `T-041 ${lang}`, training_consent: false } });
      expect(p.status()).toBeLessThan(300);
      job = ((await p.json()) as { project_id: string }).project_id;
      const bytes = readFileSync(PHOTO);
      for (let i = 0; i < 3; i++) {
        const u = await r.post(`${API}/projects/${job}/photos?request_id=${randomUUID()}&allow_small=false`,
          { headers: { ...auth, 'Content-Type': 'image/jpeg' }, data: bytes });
        expect(u.status()).toBeLessThan(300);
        photos.push(((await u.json()) as { photo_id: string }).photo_id);
      }
      // the app's own order (by created_at, stable) is the upload order
      const got = (await (await r.get(`${API}/projects/${job}`, { headers: auth })).json()) as { photos: { photo_id: string; created_at: string }[] };
      expect([...got.photos].sort((a, b) => a.created_at.localeCompare(b.created_at)).map((x) => x.photo_id)).toEqual(photos);
      // the automatic map of photo 2 only (photos 1 and 3 stay unmapped: the processing screen is never opened)
      const a = await r.post(`${API}/jobs/auto-map`, { headers: auth, data: { photo_id: photos[1], request_id: randomUUID(),
        provider_consent: true, consent_version: '2026-12-22' } });   // T-039: the engine needs the notice tap
      expect(a.status()).toBeLessThan(300);
      const jid = ((await a.json()) as { job_id: string }).job_id;
      await expect.poll(async () => ((await (await r.get(`${API}/jobs/${jid}`, { headers: auth })).json()) as { status: string }).status,
        { timeout: 30_000 }).toBe('done');
      for (const [i, want] of [[0, 404], [1, 200], [2, 404]] as const) {
        expect((await r.get(`${API}/photos/${photos[i]}/map`, { headers: auth })).status(), `photo ${i + 1} map`).toBe(want);
      }
    });

    test('2. the render step opens photo 2; chips: photo 2 (mapped) first, then 1 and 3; each photo keeps its preview', async () => {
      await page.evaluate((j) => { location.hash = `#/jobs/${j}/photos`; }, job);
      await expect(page.locator('.photos .ph img')).toHaveCount(3);
      await steps().getByRole('button', { name: new RegExp(t('shell.steps.preview')) }).click();
      await expect(page).toHaveURL(new RegExp(`#/jobs/${job}/photo/${photos[1]}/preview$`));
      const chips = page.getByRole('group', { name: exact(t('shell.preview.photos')) }).getByRole('button');
      await expect(chips).toHaveCount(3);
      await expect(chips.nth(0)).toHaveAttribute('data-photo', photos[1]!);
      await expect(chips.nth(1)).toHaveAttribute('data-photo', photos[0]!);
      await expect(chips.nth(2)).toHaveAttribute('data-photo', photos[2]!);
      await expect(chips.nth(0)).toHaveAttribute('aria-pressed', 'true');
      await expect(chips.nth(0)).toHaveAttribute('data-mapped', 'true');
      await expect(chips.nth(1)).toHaveAttribute('data-mapped', 'false');
      await expect(chips.nth(0)).toHaveText(t('shell.photo', { n: 2 }));
      await expect(chips.nth(1)).toContainText(t('shell.preview.notMapped'));
      for (const c of await chips.all()) expect((await c.boundingBox())!.height).toBeGreaterThanOrEqual(44);   // touch target

      await page.getByRole('button', { name: exact(t('shell.preview.make')) }).click();
      const tag = page.locator('[data-label="preview"]');
      await expect(tag).toBeVisible({ timeout: 30_000 });
      // to photo 1 (no preview there), and back: photo 2's preview is still shown, without a new render
      await chips.nth(1).click();
      await expect(page).toHaveURL(new RegExp(`#/jobs/${job}/photo/${photos[0]}/preview$`));
      await expect(page.locator('.stage img')).toHaveAttribute('src', /^blob:/);
      await expect(tag).toHaveCount(0);
      await chips.nth(0).click();
      await expect(page).toHaveURL(new RegExp(`#/jobs/${job}/photo/${photos[1]}/preview$`));
      await expect(tag).toBeVisible();
    });

    test('3. the quote\'s back-link opens photo 2; the customer\'s estimate shows photo 2 with its preview', async () => {
      await steps().getByRole('button', { name: new RegExp(t('shell.steps.quote')) }).click();
      await expect(page).toHaveURL(new RegExp(`#/jobs/${job}/quote/scale$`));
      await page.getByRole('button', { name: exact(t('shell.back')) }).click();
      await expect(page).toHaveURL(new RegExp(`#/jobs/${job}/photo/${photos[1]}/preview$`));

      await page.evaluate((j) => { location.hash = `#/jobs/${j}/quote/estimate`; }, job);
      await expect(page.getByRole('heading', { level: 2, name: exact(t('quote.estimate.titleCalc')) })).toBeVisible();
      const pics = page.locator('section.pics');
      await expect(pics).toHaveCount(1);
      await expect(pics).toHaveAttribute('data-photo', photos[1]!);
      await expect(pics.locator('img[data-render="done"]')).toHaveAttribute('src', /^blob:/);
      await expect(pics.locator('[data-render="none"]')).toHaveCount(0);
    });

    // a reload starts the app in Hebrew (the language pick is not kept on the device today): pick English again
    const reload = async () => {
      await page.reload();
      if (lang === 'en') await page.getByRole('button', { name: exact(msg('he', 'lang.other')) }).click();
    };

    test('4. T-041b: after a reload (empty memory) the estimate and the render step still show photo 2\'s preview; an unmapped photo has no preview button', async () => {
      await reload();
      await expect(page.getByRole('heading', { level: 2, name: exact(t('quote.estimate.titleCalc')) })).toBeVisible();
      const pics = page.locator('section.pics');
      await expect(pics).toHaveCount(1);
      await expect(pics.locator('img[data-render="done"]')).toHaveAttribute('src', /^blob:/, { timeout: 15_000 });
      await expect(pics.locator('[data-render="none"]')).toHaveCount(0);
      // the engine's payload is what carries it (own photos only)
      const pr = (await (await page.request.get(`${API}/projects/${job}`, { headers: auth })).json()) as { photos: { photo_id: string; latest_render: { job_id: string } | null }[] };
      expect(pr.photos.map((x) => x.latest_render === null)).toEqual([true, false, true]);

      await page.evaluate((x) => { location.hash = `#/jobs/${x.j}/photo/${x.p}/preview`; }, { j: job, p: photos[1]! });
      await reload();
      await expect(page.locator('[data-label="preview"]')).toBeVisible({ timeout: 15_000 });
      await expect(page.getByRole('button', { name: exact(t('shell.preview.make')) })).toBeEnabled();

      // photo 1 has no map: the reason, no preview button
      const chips = page.getByRole('group', { name: exact(t('shell.preview.photos')) }).getByRole('button');
      await chips.nth(1).click();
      await expect(page).toHaveURL(new RegExp(`#/jobs/${job}/photo/${photos[0]}/preview$`));
      await expect(page.locator('[data-why="notMapped"]')).toHaveText(t('shell.preview.needMap'));
      await expect(page.getByRole('button', { name: exact(t('shell.preview.make')) })).toHaveCount(0);
      await expect(page.locator('[data-label="preview"]')).toHaveCount(0);
    });

    test('5. T-044 (Vera, P1b): one photo number – the Drawing names photo 2 "Photo 2" (its place in the job\'s photo list), as its PDF does', async () => {
      await page.evaluate((j) => { location.hash = `#/jobs/${j}/quote/elevation`; }, job);
      const head = page.locator('.sheet-paper h2').first();
      await expect(head).toHaveText(t('quote.elevation.title', { photo: t('shell.photo', { n: 2 }) }), { timeout: 15_000 });
      // the engine's PDF of the same photo: its counts row says "Photo 2" (3 photos in the job; English, Helvetica text)
      const r = await page.request.post(`${API}/photos/${photos[1]}/elevation/pdf`, { headers: auth, data: { lang: 'en' } });
      expect(r.status()).toBe(200);
      const shown = engineStrings(await r.body());
      expect(shown).toContain('Photo 2');
      expect(shown).not.toContain('Photo 1');
    });
  });
}
