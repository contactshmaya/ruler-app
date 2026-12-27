// T-130: the ready line "Side panels not in the pictures" on the price step, in a real browser (Chromium), Hebrew and
// English, tablet landscape and a 390 pt phone, on the local engine (fake login, fake map provider, $0, synthetic
// kitchen only). The price per side panel is set once in the pricing settings (a skippable field); on the price step
// the hint says straight-on photos miss the side panels, the count starts at 0 and the line is not in the calculation;
// count 2 adds 2 × the price to the total, the count is saved with the job, and the customer's estimate shows the line.
import { randomUUID } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { expect, test, type BrowserContext, type Page } from '@playwright/test';
import {
  API, BASE, cspGuard, DEVICE_TZ, emailLogin, exact, firstLoginSetup, knownUser, LANGS, LOCALE, msg, openLogin, PHOTO, PIN, pinClock,
  typePin, USERS, watchCsp,
} from './helpers';

/** Owner's-eye shots (D-143): only when RULER_E2E_SHOTS names a folder; the synthetic kitchen only (rule A9). */
const SHOTS = process.env.RULER_E2E_SHOTS ?? '';
const MATERIAL = 'Synthetic board';
const RATE: Record<'he' | 'en', string> = { he: '500', en: '50' };
const WIDTH: Record<'he' | 'en', string> = { he: '600', en: '24' };
const SIDE_PRICE: Record<'he' | 'en', number> = { he: 240, en: 65 };
const TABLET = { width: 1366, height: 1024 };
const PHONE = { width: 390, height: 844 };

/** A money text as a number (currency sign, commas, bidi marks and spaces dropped). */
const num = (s: string) => Number(s.replace(/[^\d.]/g, ''));

for (const lang of LANGS) {
  test.describe(`side panels not in the pictures (${lang})`, () => {
    test.describe.configure({ mode: 'serial' });
    const user = USERS[lang].sidepanels;
    const email = `sidepanels-${lang}@e2e.invalid`;
    let ctx: BrowserContext;
    let page: Page;
    let job = '';
    let csp: string[] = [];
    const t = (key: string, params?: Record<string, string | number>) => msg(lang, key, params);
    const btn = (key: string) => page.getByRole('button', { name: exact(t(key)) });
    const auth = { Authorization: `Bearer fake:${user}` };
    const stored = async () => JSON.parse((await page.evaluate((k) => localStorage.getItem(k), `ruler.quote.${user}.job.${job}`)) ?? '{}') as
      { calc?: { sidePanels?: number } };
    const shot = async (name: string) => {
      if (!SHOTS) return;
      await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
      await page.evaluate(() => new Promise((r) => requestAnimationFrame(() => r(null))));
      await page.screenshot({ path: join(SHOTS, `${name}_${lang}.png`) });
    };
    const card = () => page.locator('[data-side-panels]');
    const count = () => card().getByRole('textbox', { name: exact(t('quote.price.side.count')) });
    const ledgerRow = (key: string) => page.locator('aside table.ledger tr').filter({ hasText: t(key) });
    const total = async () => num(await ledgerRow('quote.price.l.total').locator('td.v').innerText());
    /** Nothing wider than the screen (no sideways scroll at phone width). */
    const noSideways = async (where: string) => {
      const w = await page.evaluate(() => ({ vw: innerWidth, doc: document.documentElement.scrollWidth, body: document.body.scrollWidth }));
      expect(Math.max(w.doc, w.body), `${where}: wider than the screen`).toBeLessThanOrEqual(w.vw);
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

    test('1. the price per side panel is set in the pricing settings; a synthetic job reaches the price step', async () => {
      await openLogin(page, lang);
      await knownUser(page, email, user);
      await emailLogin(page, lang, email);
      await firstLoginSetup(page, lang, user);
      await btn('quote.settings.open').click();
      await typePin(page, PIN);
      await btn('quote.setup.all').click();      // T-123: new settings open as steps; this test fills the full form
      await expect(page.getByRole('heading', { level: 1, name: exact(t('quote.settings.title')) })).toBeVisible();
      await page.getByRole('textbox', { name: exact(t('quote.settings.materialName', { n: 1 })) }).fill(MATERIAL);
      const unit = t(`quote.settings.perUnit.${lang === 'he' ? 'm2' : 'ft2'}`);
      await page.getByRole('textbox', { name: exact(t('quote.settings.rate', { unit, n: 1 })) }).fill(RATE[lang]);
      const side = page.getByRole('textbox', { name: exact(t('quote.settings.sidePanel')) });
      await expect(side).toHaveValue('');                       // skippable: a new account has no price set
      await side.fill(String(SIDE_PRICE[lang]));
      await expect(page.locator('[data-save="saved"]')).toBeVisible();
      await side.scrollIntoViewIfNeeded();
      await shot('side_settings_tablet_r2');

      const r = page.request;
      const p = await r.post(`${API}/projects`, { headers: auth, data: { title: lang === 'he' ? 'מטבח פנלים' : 'Panels kitchen', training_consent: false } });
      expect(p.status()).toBeLessThan(300);
      job = ((await p.json()) as { project_id: string }).project_id;
      const u = await r.post(`${API}/projects/${job}/photos?request_id=${randomUUID()}&allow_small=false`,
        { headers: { ...auth, 'Content-Type': 'image/jpeg' }, data: readFileSync(PHOTO) });
      expect(u.status()).toBeLessThan(300);
      const photo = ((await u.json()) as { photo_id: string }).photo_id;
      const a = await r.post(`${API}/jobs/auto-map`, { headers: auth, data: { photo_id: photo, request_id: randomUUID(),
        provider_consent: true, consent_version: '2026-12-22' } });
      expect(a.status()).toBeLessThan(300);
      const jid = ((await a.json()) as { job_id: string }).job_id;
      await expect.poll(async () => ((await (await r.get(`${API}/jobs/${jid}`, { headers: auth })).json()) as { status: string }).status,
        { timeout: 30_000 }).toBe('done');
      await page.evaluate((j) => { location.hash = `#/jobs/${j}/quote/scale`; }, job);
      await expect(page.getByRole('heading', { name: exact(t('quote.scale.step1')) })).toBeVisible();
      await page.locator('svg.scale-svg polygon[data-front]').first().click({ force: true });
      const width = page.locator('aside [data-scale-step="1"] .field input').first();
      await width.fill(WIDTH[lang]);
      await width.press('Tab');
      await btn('quote.scale.next').click();
      await expect(page).toHaveURL(new RegExp(`#/jobs/${job}/quote/price$`));
      await typePin(page, PIN);
      await expect(btn('quote.price.showCustomer')).toBeVisible();
    });

    test('2. tablet: the hint, count 0 (no line), then count 2 adds 2 × the price to the total and is saved with the job', async () => {
      await expect(card().getByRole('heading', { name: exact(t('quote.price.side.title')) })).toBeVisible();
      await expect(card()).toContainText(t('quote.price.side.hint'));
      await expect(count()).toHaveValue('0');
      await expect(card().getByRole('textbox', { name: exact(t('quote.price.side.each')) })).toHaveValue(String(SIDE_PRICE[lang]));
      await expect(card().locator('[data-side-amount]')).toHaveCount(0);
      await expect(ledgerRow('quote.price.side.title')).toHaveCount(0);
      const before = await total();
      await count().fill('2');
      await expect(ledgerRow('quote.price.side.title')).toHaveCount(1);
      await expect(card().locator('[data-side-amount]')).toBeVisible();
      expect(num(await card().locator('[data-side-amount]').innerText())).toBe(2 * SIDE_PRICE[lang]);
      expect(num(await ledgerRow('quote.price.side.title').locator('td.v').innerText())).toBe(2 * SIDE_PRICE[lang]);
      // the total grows by the line, with the tax on it as on the rest (IL: VAT 18 % added; US: sales tax not set = 0)
      const taxPct = lang === 'he' ? 18 : 0;
      await expect.poll(total).toBeCloseTo(before + 2 * SIDE_PRICE[lang] * (1 + taxPct / 100), 2);
      await expect.poll(async () => (await stored()).calc?.sidePanels).toBe(2);
      // targets ≥ 44 pt
      expect((await count().boundingBox())!.height).toBeGreaterThanOrEqual(44);
      await card().scrollIntoViewIfNeeded();
      await shot('side_price_tablet_r2');
    });

    test('3. phone (390 pt): the line fits the screen, no sideways scroll', async () => {
      await page.setViewportSize(PHONE);
      await card().scrollIntoViewIfNeeded();
      await expect(card()).toBeVisible();
      await expect(count()).toHaveValue('2');
      await noSideways('price');
      const box = (await card().boundingBox())!;
      expect(box.x).toBeGreaterThanOrEqual(0);
      expect(box.x + box.width).toBeLessThanOrEqual(PHONE.width);
      expect((await count().boundingBox())!.height).toBeGreaterThanOrEqual(44);
      await shot('side_price_phone_r2');
      await page.setViewportSize(TABLET);
    });

    test('4. the customer\'s estimate shows the line (tablet and phone)', async () => {
      await btn('quote.price.showCustomer').click();
      await expect(page).toHaveURL(new RegExp(`#/jobs/${job}/quote/estimate$`));
      // r2 (owner's eye 1): the customer never saw the photos: the short name, count × price under it; no long name
      const row = page.locator('table.ledger.big tr').filter({ hasText: t('quote.estimate.sideLine') });
      await expect(row).toHaveCount(1);
      await expect(row).toContainText(t('quote.price.side.why', { n: 2, each: '' }).trim());
      // neither customer table (the lines, the payments) carries the carpenter's long name
      await expect(page.locator('table.ledger.big')).toHaveCount(2);
      await expect(page.locator('table.ledger.big').filter({ hasText: t('quote.price.side.title') })).toHaveCount(0);
      expect(num(await row.locator('td.v').innerText())).toBe(2 * SIDE_PRICE[lang]);
      await row.scrollIntoViewIfNeeded();
      await shot('side_estimate_tablet_r2');
      await page.setViewportSize(PHONE);
      await row.scrollIntoViewIfNeeded();
      await noSideways('estimate');
      await shot('side_estimate_phone_r2');
      await page.setViewportSize(TABLET);
    });
  });
}
