// T-056: the price code belongs to the ACCOUNT (kept hashed on the engine), and no job shows without a valid login.
// In a real browser, Hebrew (RTL) and English, tablet 1366 × 1024, the local invite-only engine of scripts/e2e.mjs
// (fake login, in-memory data), $0, no photo.
//  1 first login: country, code set twice.   2 the price step of a job asks for the code (not a new one).
//  3 the login expires (gone from the device): the next screen is the login, the job's title is nowhere.
//  4 the email login again: back on the same price step, the code is asked (no second setup) and opens it.
//  5 a new device (every app key gone): login, no code setup, the account's code opens the price step.
import { expect, test } from '@playwright/test';
import { API, BASE, cspGuard, DEVICE_TZ, emailLogin, exact, firstLoginSetup, knownUser, LANGS, LOCALE, msg, openLogin, PIN, typePin, USERS, watchCsp, pinClock, WRONG_PIN } from './helpers';

for (const lang of LANGS) {
  test.describe(`login and the account's price code (${lang})`, () => {
    const t = (key: string, params?: Record<string, string | number>) => msg(lang, key, params);
    test.use({ baseURL: BASE, locale: LOCALE[lang], timezoneId: DEVICE_TZ[lang], viewport: { width: 1366, height: 1024 } });
    let csp: string[] = [];
    test.beforeEach(async ({ page }) => { await watchCsp(page); await pinClock(page); csp = cspGuard(page); });
    test.afterEach(() => { expect(csp, 'CSP violations').toEqual([]); });

    test('expired login: no job shown; back on the same price step after the login, the code asked, never set again', async ({ page }) => {
      const user = USERS[lang].session;
      const email = `session-${lang}@e2e.invalid`;
      const title = lang === 'he' ? 'מטבח סשן סינתטי' : 'Session test kitchen';
      const codePosts: string[] = [];
      page.on('request', (r) => { if (r.url().includes('/cloud/api/v1/me/quote-pin')) codePosts.push(`${r.method()} ${new URL(r.url()).pathname.replace(/.*\/me/, '/me')}`); });

      // 1 first login: country, the code set twice (now kept on the engine for the account)
      await openLogin(page, lang);
      await knownUser(page, email, user);
      await emailLogin(page, lang, email);
      await firstLoginSetup(page, lang, user);
      expect(codePosts).toContain('PUT /me/quote-pin');
      const r = await page.request.fetch(`${API}/projects`, { method: 'POST', headers: { Authorization: `Bearer fake:${user}`, 'Content-Type': 'application/json' },
        data: { title } });
      expect(r.status()).toBe(201);
      const job = (await r.json() as { project_id: string }).project_id;
      const pin = await page.request.fetch(`${API}/me/quote-pin`, { headers: { Authorization: `Bearer fake:${user}` } });
      expect(await pin.json()).toMatchObject({ set: true, ok: null, wait_ms: 0 });

      // 2 the price step asks for the account's code (the enter pad, not a new code, not "locked")
      const gateTitle = page.getByRole('heading', { name: exact(t('quote.gate.title')) });
      const newCode = page.getByRole('heading', { name: exact(t('quote.gate.newTitle')) });
      await page.evaluate((j) => { location.hash = `#/jobs/${j}/quote/price`; }, job);
      await expect(gateTitle).toBeVisible();
      await expect(newCode).toHaveCount(0);

      // 3 the login expires on this device: the next screen change shows the login, no job data on screen
      await page.getByRole('button', { name: exact(t('quote.gate.cancel')) }).click();   // leaves the gate (to the job list)
      await expect(page.getByRole('heading', { name: exact(t('shell.jobs.title')) })).toBeVisible();
      await expect(page.getByText(title)).toBeVisible();
      await page.evaluate(() => localStorage.removeItem('ruler.fake.current'));
      await page.evaluate((j) => { location.hash = `#/jobs/${j}/quote/price`; }, job);
      await expect(page.getByRole('heading', { name: exact(t('login.title')) })).toBeVisible();
      await expect(page.getByText(title)).toHaveCount(0);
      await expect(gateTitle).toHaveCount(0);
      await expect(page).toHaveURL(new RegExp(`#/jobs/${job}/quote/price$`));

      // 4 the email login again: the same price step, the code asked (no second setup), right code opens it
      await emailLogin(page, lang, email);
      await expect(gateTitle).toBeVisible();
      await expect(newCode).toHaveCount(0);
      await expect(page).toHaveURL(new RegExp(`#/jobs/${job}/quote/price$`));
      await typePin(page, WRONG_PIN);
      await expect(page.locator('.pin-msg')).toHaveText(t('quote.gate.wrong'));
      await typePin(page, PIN);
      await expect(gateTitle).toHaveCount(0);

      // 5 a new device: every app key gone (the account's code is on the engine): login, no setup, the code opens price
      await page.evaluate(([e, u]) => { localStorage.clear(); localStorage.setItem('ruler.fake.users', JSON.stringify({ [e]: u })); }, [email, user] as const);
      await page.goto(`/app#/jobs/${job}/quote/price`);
      await page.reload();                                                               // a fresh app start
      if (lang === 'en') await page.getByRole('button', { name: exact(msg('he', 'lang.other')) }).click();
      await expect(page.getByRole('heading', { name: exact(t('login.title')) })).toBeVisible();
      await emailLogin(page, lang, email);
      // D-149: the daily-limit notice is told once per device: this "device" never saw it
      const notice = page.locator('[data-notice="limit-warn"]');
      await notice.getByRole('button', { name: exact(t('shell.limitWarn.ok')) }).click();
      await expect(gateTitle).toBeVisible();
      await expect(newCode).toHaveCount(0);
      await typePin(page, PIN);
      await expect(gateTitle).toHaveCount(0);
      expect(codePosts.filter((c) => c === 'PUT /me/quote-pin')).toHaveLength(1);       // set once, ever
    });

    test('T-056 r2: a code set while the engine is unreachable is kept and reaches the engine at the next online look', async ({ page }) => {
      const user = USERS[lang].offline;
      const email = `offline-${lang}@e2e.invalid`;
      const gateTitle = page.getByRole('heading', { name: exact(t('quote.gate.title')) });
      const newCode = page.getByRole('heading', { name: exact(t('quote.gate.newTitle')) });
      const codeApi = (u: string) => page.request.fetch(`${API}/me/quote-pin`, { headers: { Authorization: `Bearer fake:${u}` } });
      // the code routes don't answer (connection gone for them): first login, the code is set on the device
      await page.route('**/cloud/api/v1/me/quote-pin**', (r) => r.abort('internetdisconnected'));
      await openLogin(page, lang);
      await knownUser(page, email, user);
      await emailLogin(page, lang, email);
      await firstLoginSetup(page, lang, user);
      expect((await (await codeApi(user)).json()).set).toBe(false);                     // not on the engine yet
      const r = await page.request.fetch(`${API}/projects`, { method: 'POST', headers: { Authorization: `Bearer fake:${user}`, 'Content-Type': 'application/json' },
        data: { title: 'offline code (synthetic)' } });
      const job = (await r.json() as { project_id: string }).project_id;
      // the connection is back: the price gate asks for the code (not a new one) and the device's code reaches the engine
      await page.unroute('**/cloud/api/v1/me/quote-pin**');
      await page.evaluate((j) => { location.hash = `#/jobs/${j}/quote/price`; }, job);
      await expect(gateTitle).toBeVisible();
      await expect(newCode).toHaveCount(0);
      await expect.poll(async () => (await (await codeApi(user)).json()).set).toBe(true);
      await typePin(page, PIN);
      await expect(gateTitle).toHaveCount(0);
      // a new device (every app key gone): the account's code, no setup
      await page.evaluate(([e, u]) => { localStorage.clear(); localStorage.setItem('ruler.fake.users', JSON.stringify({ [e]: u })); }, [email, user] as const);
      await page.goto(`/app#/jobs/${job}/quote/price`);
      await page.reload();
      if (lang === 'en') await page.getByRole('button', { name: exact(msg('he', 'lang.other')) }).click();
      await emailLogin(page, lang, email);
      await page.locator('[data-notice="limit-warn"]').getByRole('button', { name: exact(t('shell.limitWarn.ok')) }).click();
      await expect(gateTitle).toBeVisible();
      await expect(newCode).toHaveCount(0);
      await typePin(page, WRONG_PIN);
      await expect(page.locator('.pin-msg')).toHaveText(t('quote.gate.wrong'));
      await typePin(page, PIN);
      await expect(gateTitle).toHaveCount(0);
    });
  });
}

