// T-094: an automatic map that came back unfinished (the agent hit the deadline after a checked map: job result
// finished false, reason 'deadline') is shown as mapped, with a "needs checking" chip and a plain notice, Hebrew and
// English, in a real browser (tablet landscape). Local engine (fake login, fake map provider, $0, synthetic kitchen
// only); the fake provider always finishes, so the engine's job answer is given the T-094 fields on the way to the
// browser (route), as the agent provider returns them (server/tests/test_deadline_map_t094.py).
// Owner's-eye shots (D-143): only when RULER_E2E_SHOTS names a folder; the synthetic kitchen only (rule A9).
import { randomUUID } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { expect, test, type BrowserContext, type Page } from '@playwright/test';
import {
  API, BASE, cspGuard, DEVICE_TZ, emailLogin, exact, firstLoginSetup, knownUser, LANGS, LOCALE, msg, openLogin, PHOTO, USERS,
  watchCsp, pinClock,
} from './helpers';

const SHOTS = process.env.RULER_E2E_SHOTS ?? '';

for (const lang of LANGS) {
  test.describe(`unfinished automatic map (${lang})`, () => {
    test.describe.configure({ mode: 'serial' });
    const user = USERS[lang].unfinished;
    const email = `unfinished-${lang}@e2e.invalid`;
    let ctx: BrowserContext;
    let page: Page;
    let csp: string[] = [];
    const t = (key: string, params?: Record<string, string | number>) => msg(lang, key, params);
    const auth = { Authorization: `Bearer fake:${user}` };

    test.beforeAll(async ({ browser }) => {
      ctx = await browser.newContext({ baseURL: BASE, locale: LOCALE[lang], timezoneId: DEVICE_TZ[lang], viewport: { width: 1366, height: 1024 } });
      await watchCsp(ctx);
      await pinClock(ctx);
      page = await ctx.newPage();
      csp = cspGuard(page);
    });
    test.afterEach(() => { expect(csp, 'CSP violations').toEqual([]); });
    test.afterAll(async () => { await ctx?.close(); });

    test('a map kept at the deadline: mapped, "needs checking" chip and the notice; it can be opened', async () => {
      await openLogin(page, lang);
      await knownUser(page, email, user);
      await emailLogin(page, lang, email);
      await firstLoginSetup(page, lang, user);
      const r = page.request;
      const p = await r.post(`${API}/projects`, { headers: auth, data: { title: `T-094 ${lang}`, training_consent: false } });
      expect(p.status()).toBeLessThan(300);
      const job = ((await p.json()) as { project_id: string }).project_id;
      const u = await r.post(`${API}/projects/${job}/photos?request_id=${randomUUID()}&allow_small=false`,
        { headers: { ...auth, 'Content-Type': 'image/jpeg' }, data: readFileSync(PHOTO) });
      expect(u.status()).toBeLessThan(300);
      // the engine's finished auto-map job, as the agent provider answers after a deadline stop with a checked map
      await page.route('**/cloud/api/v1/jobs/*', async (route) => {
        const res = await route.fetch();
        const body = (await res.json()) as { kind?: string; status?: string; result?: Record<string, unknown> | null };
        if (body.kind === 'auto_map' && body.status === 'done' && body.result) {
          body.result = { ...body.result, finished: false, reason: 'deadline' };
        }
        await route.fulfill({ response: res, json: body });
      });
      await page.evaluate((j) => { location.hash = `#/jobs/${j}/processing`; }, job);
      await page.locator('[data-map-consent-send]').click();
      const note = page.locator('[data-map-unfinished="deadline"]');
      await expect(note).toBeVisible({ timeout: 30_000 });
      await expect(note).toContainText(t('shell.unfinished.title'));
      await expect(note).toContainText(t('shell.unfinished.deadline'));
      const card = page.locator('article.job').first();
      await expect(card).toHaveAttribute('data-stage', 'mapped');
      await expect(card.locator('.chip')).toHaveText(exact(t('shell.unfinished.chip')));
      await expect(card.getByRole('button', { name: exact(t('shell.processing.openMap')) })).toBeEnabled();
      if (SHOTS) {
        await page.waitForFunction(() => [...document.images].every((i) => i.complete && i.naturalWidth > 0));
        await page.evaluate(() => new Promise((res) => requestAnimationFrame(() => requestAnimationFrame(() => res(null)))));
        await page.screenshot({ path: join(SHOTS, `t094_unfinished_1366x1024_${lang}.png`) });
        await page.setViewportSize({ width: 390, height: 844 });
        await page.evaluate(() => new Promise((res) => requestAnimationFrame(() => requestAnimationFrame(() => res(null)))));
        await note.scrollIntoViewIfNeeded();
        await page.screenshot({ path: join(SHOTS, `t094_unfinished_390x844_${lang}.png`) });
        await page.setViewportSize({ width: 1366, height: 1024 });
      }
    });
  });
}
