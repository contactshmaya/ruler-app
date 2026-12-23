// T-047 (D-101): feedback reaches the engine, in a real browser, Hebrew (RTL) and English, tablet 1366 × 1024.
// A note the T-013 stub left on the device (no client_id) goes at login; a new note says "sent"; with the connection
// gone a note stays on the device and the toast says why; when the connection is back it goes by itself.
// The local invite-only engine of scripts/e2e.mjs (in-memory data), $0, synthetic notes only.
import { expect, test, type Page } from '@playwright/test';
import { BASE, cspGuard, DEVICE_TZ, emailLogin, exact, firstLoginSetup, knownUser, LANGS, LOCALE, msg, openLogin, USERS, watchCsp } from './helpers';

const OUTBOX = 'ruler.feedback.outbox';
const outbox = (page: Page) => page.evaluate((k) => JSON.parse(localStorage.getItem(k) ?? '[]') as { client_id?: string; text: string }[], OUTBOX);

for (const lang of LANGS) {
  test.describe(`feedback reaches the engine (${lang})`, () => {
    const t = (key: string, params?: Record<string, string | number>) => msg(lang, key, params);
    test.use({ baseURL: BASE, locale: LOCALE[lang], timezoneId: DEVICE_TZ[lang], viewport: { width: 1366, height: 1024 } });
    let csp: string[] = [];
    test.beforeEach(async ({ page }) => { await watchCsp(page); csp = cspGuard(page); });
    test.afterEach(() => { expect(csp, 'CSP violations').toEqual([]); });

    test('old outbox note at login, a sent note, an offline note that waits and goes when the connection is back', async ({ page }) => {
      const user = USERS[lang].feedback;
      const email = `feedback-${lang}@e2e.invalid`;
      const posts: { status: number; body: { client_id?: string; duplicate?: boolean } | null }[] = [];
      page.on('response', async (r) => {
        if (r.request().method() === 'POST' && r.url().endsWith('/cloud/api/v1/feedback')) {
          posts.push({ status: r.status(), body: await r.json().catch(() => null) });
        }
      });
      await openLogin(page, lang);
      // what the T-013 stub left on the owner's phone: a note without a client_id
      await page.evaluate((k) => localStorage.setItem(k, JSON.stringify([{ screen: 'photos', text: 'old note (synthetic)', t: '2026-12-23T06:00:00.000Z' }])), OUTBOX);
      await knownUser(page, email, user);
      await emailLogin(page, lang, email);
      await firstLoginSetup(page, lang, user);
      await expect.poll(() => outbox(page)).toEqual([]);
      await expect.poll(() => posts.length).toBe(1);
      expect(posts[0]).toMatchObject({ status: 200, body: { duplicate: false } });

      // a new note: sent now
      const send = async (text: string) => {
        await page.getByRole('button', { name: t('feedback.button') }).click();
        await page.getByRole('textbox', { name: t('feedback.title') }).fill(text);
        await page.getByRole('button', { name: exact(t('feedback.send')) }).click();
      };
      await send('a new note (synthetic)');
      await expect(page.getByRole('status')).toHaveText(t('shell.feedback.sent'));
      await expect.poll(() => posts.length).toBe(2);
      expect(posts[1]!.status).toBe(200);
      expect(await outbox(page)).toEqual([]);

      // no connection: the note stays on the device, the toast says why and that it goes by itself
      await page.route('**/cloud/api/v1/feedback', (r) => r.abort('internetdisconnected'));
      await send('an offline note (synthetic)');
      await expect(page.getByRole('status')).toHaveText(t('shell.feedback.queuedOffline'));
      const waiting = await outbox(page);
      expect(waiting.map((n) => n.text)).toEqual(['an offline note (synthetic)']);
      expect(waiting[0]!.client_id).toBeTruthy();

      // the connection is back: it goes by itself, once
      await page.unroute('**/cloud/api/v1/feedback');
      await page.evaluate(() => window.dispatchEvent(new Event('online')));
      await expect.poll(() => outbox(page)).toEqual([]);
      await expect.poll(() => posts.length).toBe(3);                 // the answers are read asynchronously
      expect(posts.filter((p) => p.body?.client_id === waiting[0]!.client_id)).toEqual([{ status: 200, body: expect.objectContaining({ duplicate: false }) }]);
    });
  });
}
