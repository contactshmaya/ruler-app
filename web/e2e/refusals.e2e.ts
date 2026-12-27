// T-032 (D-198): the two pilot refusals in a real browser, Hebrew (RTL) and English, tablet 1366 × 1024 landscape
// (T-030, D-196): a login that is not invited is sent back to the login screen with the reason (NOT_INVITED); an
// invited login without the photo flag gets its job but its photo is refused once with the reason, never retried,
// nothing stored (UPLOAD_NOT_ALLOWED); a photo already waiting as too small can't send one more (Vera T-030 QA). The local invite-only engine of scripts/e2e.mjs, $0, the synthetic kitchen.
import { randomUUID } from 'node:crypto';
import { expect, test } from '@playwright/test';
import {
  BASE, cspGuard, DEVICE_TZ, emailLogin, engine, exact, firstLoginSetup, knownUser, LANGS, LOCALE, msg, openLogin, PHOTO, SMALL_PHOTO,
  USERS, watchCsp, pinClock,
} from './helpers';

for (const lang of LANGS) {
  test.describe(`pilot refusals in a real browser (${lang})`, () => {
    const t = (key: string, params?: Record<string, string | number>) => msg(lang, key, params);
    test.use({ baseURL: BASE, locale: LOCALE[lang], timezoneId: DEVICE_TZ[lang], viewport: { width: 1366, height: 1024 } });
    // T-030 item 9: the app runs under the production CSP, no violation allowed
    let csp: string[] = [];
    test.beforeEach(async ({ page }) => { await watchCsp(page); await pinClock(page); csp = cspGuard(page); });
    test.afterEach(() => { expect(csp, 'CSP violations').toEqual([]); });

    test('NOT_INVITED: a login that is not on the invite list ends at the login screen, which says why', async ({ page }) => {
      const stranger = randomUUID();                       // never on the engine's invite list
      const email = `stranger-${lang}@e2e.invalid`;
      const sent: string[] = [];
      page.on('response', (r) => { if (r.url().includes('/cloud/api/v1/')) sent.push(`${r.request().method()} ${r.status()}`); });
      await openLogin(page, lang);
      await knownUser(page, email, stranger);
      await emailLogin(page, lang, email);
      const alert = page.getByRole('alert');
      await expect(alert).toHaveText(t('login.error.NOT_INVITED'));
      await expect(page.getByRole('heading', { name: exact(t('login.title')) })).toBeVisible();
      await expect(page.getByRole('heading', { name: exact(t('shell.country.title')) })).toHaveCount(0);
      await expect(page.getByRole('heading', { name: exact(t('shell.jobs.title')) })).toHaveCount(0);
      // signed out: the fake login has no session left; the engine refused every call of that login, made nothing
      expect(await page.evaluate(() => localStorage.getItem('ruler.fake.current'))).toBeNull();
      expect(sent.length).toBeGreaterThan(0);
      expect(sent.every((x) => / 403$/.test(x))).toBe(true);
      const me = await engine(page.request, stranger, 'GET', '/me');
      expect(me.status).toBe(403);
      expect(me.body).toMatchObject({ reason: 'NOT_INVITED' });
    });

    test('UPLOAD_NOT_ALLOWED: an invited login without the photo flag: its photo is refused once with the reason, nothing stored', async ({ page }) => {
      const user = USERS[lang].noUpload;
      const email = `no-upload-${lang}@e2e.invalid`;
      const posts: number[] = [];
      page.on('response', (r) => {
        if (r.request().method() === 'POST' && /\/cloud\/api\/v1\/projects\/[^/]+\/photos/.test(r.url())) posts.push(r.status());
      });
      await openLogin(page, lang);
      await knownUser(page, email, user);
      await emailLogin(page, lang, email);
      await firstLoginSetup(page, lang, user);
      await page.getByRole('button', { name: exact(t('shell.jobs.new')) }).click();
      // T-123: one question per step – no name, no door style, then start the job on the colour step
      await page.getByRole('button', { name: exact(t('setup.skip')) }).click();
      await page.getByRole('button', { name: exact(t('setup.skip')) }).click();
      await page.getByRole('button', { name: exact(t('shell.newJob.create')) }).click();
      await expect(page).toHaveURL(/#\/jobs\/[A-Za-z0-9_-]+\/photos$/);
      const job = page.url().match(/#\/jobs\/([A-Za-z0-9_-]+)\/photos$/)![1]!;
      // a small photo first: it waits for "use it anyway" (nothing sent yet)
      const small = page.locator('[data-reason="PHOTO_TOO_SMALL"]');
      await page.locator('input[type=file]').setInputFiles([SMALL_PHOTO]);
      await expect(small).toHaveCount(1);
      await expect(small.getByRole('button', { name: exact(t('shell.photos.useAnyway')) })).toBeEnabled();
      await expect(page.locator('.photos')).toHaveAttribute('data-busy', 'no');
      expect(posts).toEqual([]);
      // two photos picked at once: the first is refused and the batch stops there (no second request, no retry)
      await page.locator('input[type=file]').setInputFiles([PHOTO, PHOTO]);
      const banner = page.locator('[data-reason="UPLOAD_NOT_ALLOWED"]');
      await expect(banner).toBeVisible();
      await expect(banner).toHaveText(t('reason.UPLOAD_NOT_ALLOWED'));
      // the batch is over (the screen's own busy flag), so anything it would still send has been sent
      await expect(page.locator('.photos')).toHaveAttribute('data-busy', 'no');
      expect(posts).toEqual([403]);
      // the waiting small photo: no "use it anyway" any more (it would only be refused again), the reason instead
      await expect(small.getByRole('button', { name: exact(t('shell.photos.useAnyway')) })).toHaveCount(0);
      await expect(small.locator('[data-upload-closed]')).toHaveText(t('shell.photos.uploadsClosed'));
      await expect(small.getByRole('button', { name: exact(t('shell.photos.skip')) })).toBeEnabled();
      expect(posts).toEqual([403]);
      await expect(page.locator('.photos .ph img')).toHaveCount(0);
      // the login stays (not sent back to the login screen); the job is kept, without a photo
      await expect(page.getByRole('heading', { name: exact(t('login.title')) })).toHaveCount(0);
      const p = await engine(page.request, user, 'GET', `/projects/${job}`);
      expect(p.status).toBe(200);
      expect((p.body as unknown as { photos: unknown[] }).photos).toEqual([]);
    });
  });
}
