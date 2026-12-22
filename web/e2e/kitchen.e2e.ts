// T-042 P1 (D-211, D-212): one kitchen from a job's 3 photos, in a real browser (Chromium, tablet landscape), Hebrew
// and English, on the local engine (fake login, fake map provider, $0, synthetic kitchen only). The capture screen
// tells how to take the photos; the Kitchen step numbers the fronts once across the photos from the first photo on the
// left; the carpenter links a front seen in photos 1 and 2 (one number, the kitchen numbered again, an unchecked link
// that only warns – also in the quote); "Confirm all" checks it; the engine keeps the kitchen (seen after a reload).
import { randomUUID } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { expect, test, type BrowserContext, type Locator, type Page } from '@playwright/test';
import {
  API, BASE, cspGuard, DEVICE_TZ, emailLogin, exact, firstLoginSetup, knownUser, LANGS, LOCALE, msg, openLogin, PHOTO, USERS, watchCsp,
} from './helpers';

type KDoc = { order: string[]; fronts: { gid: number; sightings: { photo: string; front: string }[] }[]; pairs: { status: string }[] };

for (const lang of LANGS) {
  test.describe(`one kitchen from 3 photos (${lang})`, () => {
    test.describe.configure({ mode: 'serial' });
    const user = USERS[lang].kitchen;
    const email = `kitchen-${lang}@e2e.invalid`;
    let ctx: BrowserContext;
    let page: Page;
    let job = '';
    const photos: string[] = [];
    let perPhoto = 0;                     // fronts in one photo's map (the same synthetic kitchen in all three)
    let csp: string[] = [];
    const t = (key: string, params?: Record<string, string | number>) => msg(lang, key, params);
    const auth = { Authorization: `Bearer fake:${user}` };
    const steps = () => page.getByRole('navigation', { name: t('shell.steps.title') });
    const chips = (photo: string): Locator => page.locator(`.k-row[data-photo="${photo}"] button.k-front`);
    const gids = async (photo: string) => (await chips(photo).evaluateAll((bs) => bs.map((b) => Number(b.getAttribute('data-gid'))))).sort((a, b) => a - b);
    const kitchen = async () => (await (await page.request.get(`${API}/projects/${job}/kitchen`, { headers: auth })).json()) as { version: number; doc: KDoc | null };
    const range = (a: number, b: number) => Array.from({ length: b - a + 1 }, (_, i) => a + i);

    test.beforeAll(async ({ browser }) => {
      ctx = await browser.newContext({ baseURL: BASE, locale: LOCALE[lang], timezoneId: DEVICE_TZ[lang], viewport: { width: 1366, height: 1024 } });
      await watchCsp(ctx);
      page = await ctx.newPage();
      csp = cspGuard(page);
    });
    test.afterEach(() => { expect(csp, 'CSP violations').toEqual([]); });
    test.afterAll(async () => { await ctx?.close(); });

    test('1. login; a job with 3 synthetic photos, each with an automatic map; the photo screen says how to take them', async () => {
      await openLogin(page, lang);
      await knownUser(page, email, user);
      await emailLogin(page, lang, email);
      await firstLoginSetup(page, lang, user);
      const r = page.request;
      const p = await r.post(`${API}/projects`, { headers: auth, data: { title: `T-042 ${lang}`, training_consent: false } });
      expect(p.status()).toBeLessThan(300);
      job = ((await p.json()) as { project_id: string }).project_id;
      const bytes = readFileSync(PHOTO);
      for (let i = 0; i < 3; i++) {
        const u = await r.post(`${API}/projects/${job}/photos?request_id=${randomUUID()}&allow_small=false`,
          { headers: { ...auth, 'Content-Type': 'image/jpeg' }, data: bytes });
        expect(u.status()).toBeLessThan(300);
        photos.push(((await u.json()) as { photo_id: string }).photo_id);
      }
      for (const ph of photos) {
        const a = await r.post(`${API}/jobs/auto-map`, { headers: auth, data: { photo_id: ph, request_id: randomUUID(),
          provider_consent: true, consent_version: '2026-12-22' } });
        expect(a.status()).toBeLessThan(300);
        const jid = ((await a.json()) as { job_id: string }).job_id;
        await expect.poll(async () => ((await (await r.get(`${API}/jobs/${jid}`, { headers: auth })).json()) as { status: string }).status,
          { timeout: 30_000 }).toBe('done');
      }
      expect((await kitchen()).version).toBe(0);                    // no kitchen saved before the Kitchen step

      await page.evaluate((j) => { location.hash = `#/jobs/${j}/photos`; }, job);
      const how = page.locator('[data-photo-howto]');
      await expect(how).toContainText(t('shell.photoHowTo.title'));
      for (const k of ['order', 'overlap', 'corners']) await expect(how).toContainText(t(`shell.photoHowTo.${k}`));
    });

    test('2. the Kitchen step: one numbering from the first photo on the left, photo after photo; kept on the engine', async () => {
      await steps().getByRole('button', { name: new RegExp(t('shell.steps.kitchen')) }).click();
      await expect(page).toHaveURL(new RegExp(`#/jobs/${job}/kitchen$`));
      await expect(page.getByRole('heading', { level: 2, name: exact(t('shell.kitchen.heading')) })).toBeVisible();
      await expect(page.locator('.k-strip')).toHaveAttribute('data-k-order', photos.join(','));
      perPhoto = await chips(photos[0]!).count();
      expect(perPhoto).toBeGreaterThanOrEqual(2);
      expect(await gids(photos[0]!)).toEqual(range(1, perPhoto));
      expect(await gids(photos[1]!)).toEqual(range(perPhoto + 1, 2 * perPhoto));
      expect(await gids(photos[2]!)).toEqual(range(2 * perPhoto + 1, 3 * perPhoto));
      await expect(page.locator('[data-k-count]')).toHaveText(t('shell.kitchen.count', { n: 3 * perPhoto }));
      for (const c of await chips(photos[0]!).all()) {
        const b = (await c.boundingBox())!;
        expect(Math.min(b.width, b.height)).toBeGreaterThanOrEqual(44);   // touch target
      }
      await expect.poll(async () => (await kitchen()).version).toBe(1);   // the first numbering is saved at once
      const k = (await kitchen()).doc!;
      expect(k.order).toEqual(photos);
      expect(k.fronts.map((f) => f.gid)).toEqual(range(1, 3 * perPhoto));
    });

    test('3. link a front seen in photos 1 and 2: one number, numbered again, an unchecked link that only warns', async () => {
      // photo 2's first front (number perPhoto + 1) is photo 1's last one (number perPhoto)
      const second = chips(photos[1]!).and(page.locator(`[data-gid="${perPhoto + 1}"]`));
      const first = chips(photos[0]!).and(page.locator(`[data-gid="${perPhoto}"]`));
      const secondFront = await second.getAttribute('data-front');
      await second.click();
      await expect(second).toHaveAttribute('aria-pressed', 'true');
      await page.locator('[data-k-same-as]').click();
      await expect(page.locator('[data-k-linking]')).toContainText(t('shell.kitchen.linking'));
      // a front of the same photo can't be the same front: the reason, nothing linked
      await page.locator(`.k-row[data-photo="${photos[1]}"] button.k-front:not([data-front="${secondFront}"])`).first().click();
      await expect(page.locator('[data-k-refused="samePhoto"]')).toHaveText(t('shell.kitchen.refuse.samePhoto'));
      await first.click();
      await expect(page.locator('[data-k-linking]')).toHaveCount(0);

      const linked = page.locator(`.k-row[data-photo="${photos[1]}"] button.k-front[data-front="${secondFront}"]`);
      await expect(linked).toHaveAttribute('data-gid', String(perPhoto));
      await expect(linked).toHaveClass(/unchecked/);
      await expect(linked).toContainText('?');
      expect(await gids(photos[1]!)).toEqual(range(perPhoto, 2 * perPhoto - 1));
      expect(await gids(photos[2]!)).toEqual(range(2 * perPhoto, 3 * perPhoto - 1));
      await expect(page.locator('[data-k-count]')).toHaveText(t('shell.kitchen.count', { n: 3 * perPhoto - 1 }));
      await expect(page.locator('section[data-k-unchecked]')).toHaveAttribute('data-k-unchecked', '1');
      await expect(page.getByText(t('shell.kitchen.pairsLeft', { n: 1 }))).toBeVisible();
      await expect(page.locator('.k-pair')).toContainText(t('shell.kitchen.pair', { n: perPhoto, a: 1, b: 2 }));
      await expect.poll(async () => (await kitchen()).doc!.pairs.map((p) => p.status)).toEqual(['proposed']);

      // the quote only warns (D-212 answer 4) and offers the way back here
      await steps().getByRole('button', { name: new RegExp(t('shell.steps.quote')) }).click();
      const warn = page.locator('[data-kitchen-unchecked]');
      await expect(warn).toHaveAttribute('data-kitchen-unchecked', '1');
      await expect(warn).toContainText(t('shell.kitchen.quoteWarn', { n: 1 }));
      await warn.getByRole('button', { name: exact(t('shell.kitchen.quoteCheck')) }).click();
      await expect(page).toHaveURL(new RegExp(`#/jobs/${job}/kitchen$`));
    });

    test('4. "Confirm all" checks the link; the quote has no warning; after a reload the engine\'s kitchen is the same', async () => {
      await page.locator('[data-k-confirm-all]').click();
      await expect(page.locator('section[data-k-unchecked]')).toHaveAttribute('data-k-unchecked', '0');
      await expect(page.locator('[data-k-all-checked]')).toHaveText(t('shell.kitchen.allChecked'));
      await expect(page.locator('.k-pair')).toHaveAttribute('data-status', 'confirmed');
      await expect(page.locator('button.k-front.unchecked')).toHaveCount(0);
      await expect.poll(async () => (await kitchen()).doc!.pairs.map((p) => p.status)).toEqual(['confirmed']);
      const k = (await kitchen()).doc!;
      expect(k.fronts.map((f) => f.gid)).toEqual(range(1, 3 * perPhoto - 1));
      expect(k.fronts.find((f) => f.gid === perPhoto)!.sightings.map((s) => s.photo)).toEqual([photos[0], photos[1]]);

      await steps().getByRole('button', { name: new RegExp(t('shell.steps.quote')) }).click();
      await expect(page).toHaveURL(new RegExp(`#/jobs/${job}/quote/`));
      await expect(page.locator('[data-kitchen-unchecked]')).toHaveCount(0);

      await page.evaluate((j) => { location.hash = `#/jobs/${j}/kitchen`; }, job);
      await page.reload();
      if (lang === 'en') await page.getByRole('button', { name: exact(msg('he', 'lang.other')) }).click();
      await expect(page.locator('section[data-k-unchecked]')).toHaveAttribute('data-k-unchecked', '0');
      expect(await gids(photos[1]!)).toEqual(range(perPhoto, 2 * perPhoto - 1));
    });
  });
}
