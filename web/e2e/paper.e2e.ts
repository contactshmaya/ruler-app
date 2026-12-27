// T-116 (D-268 point 4): the estimate printed to sign by hand, then marked "signed on paper", in a real browser
// (Chromium, tablet landscape), Hebrew and English, on the local engine (fake login, fake map provider, $0, synthetic
// kitchen only). A synthetic job reaches the customer's estimate through the app's own steps (pricing settings → the
// scale → the price behind the code); "Print to sign by hand" opens the print sheet (window.print, counted) and the
// printed PDF carries the estimate's reference line (name, date, total), the agreement line, the customer's name, a
// signature line and an EMPTY date line (r2, Vera 6: the customer writes the day), page numbers, without the screen
// pad or the tick; then "Mark as signed on paper" with a date saves the signed copy marked "paper", and the Measuring
// step opens as after a screen signature (D-90 / D-124 / D-159).
import { randomUUID } from 'node:crypto';
import { readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { expect, test, type BrowserContext, type Page } from '@playwright/test';
import { pdfHas, readPdf } from './pdf';
import {
  API, BASE, cspGuard, DEVICE_TZ, emailLogin, exact, firstLoginSetup, knownUser, LANGS, LOCALE, msg, openLogin, PHOTO, PIN, pinClock,
  runNow, typePin, USERS, watchCsp,
} from './helpers';

/** Owner's-eye shots (D-143): only when RULER_E2E_SHOTS names a folder; the synthetic kitchen only (rule A9). */
const SHOTS = process.env.RULER_E2E_SHOTS ?? '';
const CUSTOMER = 'Synthetic Customer';                                       // a test name, never a real person
const MATERIAL = 'Synthetic board';
const RATE: Record<'he' | 'en', string> = { he: '500', en: '50' };
const WIDTH: Record<'he' | 'en', string> = { he: '600', en: '24' };

for (const lang of LANGS) {
  test.describe(`print to sign by hand, then signed on paper (${lang})`, () => {
    test.describe.configure({ mode: 'serial' });
    const user = USERS[lang].paper;
    const email = `paper-${lang}@e2e.invalid`;
    let ctx: BrowserContext;
    let page: Page;
    let job = '';
    let csp: string[] = [];
    const t = (key: string, params?: Record<string, string | number>) => msg(lang, key, params);
    const btn = (key: string) => page.getByRole('button', { name: exact(t(key)) });
    const auth = { Authorization: `Bearer fake:${user}` };
    const quoteKey = () => `ruler.quote.${user}.job.${job}`;
    const stored = async () => JSON.parse((await page.evaluate((k) => localStorage.getItem(k), quoteKey())) ?? '{}') as
      { signed?: { name: string; strokes: unknown[]; method?: string; paperDay?: string; markedAt?: string } | null };
    const prints = () => page.evaluate(() => (window as unknown as { __prints: number }).__prints);
    const shot = async (name: string) => {
      if (!SHOTS) return;
      await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
      await page.evaluate(() => new Promise((r) => requestAnimationFrame(() => r(null))));
      await page.screenshot({ path: join(SHOTS, `${name}_${lang}.png`) });
    };
    /** Today on the run's pinned clock, in the browser's time zone, as YYYY-MM-DD and as the quote's printed day. */
    const today = () => page.evaluate(() => {
      const d = new Date();
      return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
    });

    test.beforeAll(async ({ browser }) => {
      ctx = await browser.newContext({ baseURL: BASE, locale: LOCALE[lang], timezoneId: DEVICE_TZ[lang], viewport: { width: 1366, height: 1024 } });
      await watchCsp(ctx);
      await pinClock(ctx);
      // the print sheet can't be driven in a test: window.print is counted instead (the PDF comes from page.pdf below)
      await ctx.addInitScript(() => { (window as unknown as { __prints: number }).__prints = 0; window.print = () => { (window as unknown as { __prints: number }).__prints++; }; });
      page = await ctx.newPage();
      csp = cspGuard(page);
    });
    test.afterEach(() => { expect(csp, 'CSP violations').toEqual([]); });
    test.afterAll(async () => { await ctx?.close(); });

    test('1. a synthetic job reaches the customer\'s estimate through the app\'s own steps', async () => {
      await openLogin(page, lang);
      await knownUser(page, email, user);
      await emailLogin(page, lang, email);
      await firstLoginSetup(page, lang, user);
      await btn('quote.settings.open').click();
      await typePin(page, PIN);
      await expect(page.getByRole('heading', { level: 1, name: exact(t('quote.settings.title')) })).toBeVisible();
      await btn('quote.setup.all').click();      // T-123: new settings open as steps; this test fills the full form
      await page.getByRole('textbox', { name: exact(t('quote.settings.materialName', { n: 1 })) }).fill(MATERIAL);
      const unit = t(`quote.settings.perUnit.${lang === 'he' ? 'm2' : 'ft2'}`);
      await page.getByRole('textbox', { name: exact(t('quote.settings.rate', { unit, n: 1 })) }).fill(RATE[lang]);
      await expect(page.locator('[data-save="saved"]')).toBeVisible();
      const r = page.request;
      const p = await r.post(`${API}/projects`, { headers: auth, data: { title: lang === 'he' ? 'מטבח נייר' : 'Paper kitchen', training_consent: false } });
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
      await btn('quote.price.showCustomer').click();
      await expect(page).toHaveURL(new RegExp(`#/jobs/${job}/quote/estimate$`));
      await expect(page.locator('[data-paper-sign]')).toBeVisible();
      // nothing signed yet: the Measuring step is not offered
      await expect(page.locator('.actionbar').getByRole('button', { name: exact(t('quote.flow.measure')) })).toHaveCount(0);
    });

    test('2. "Print to sign by hand": the printed page has the customer\'s name, a signature line and the date', async () => {
      await page.getByRole('textbox', { name: t('quote.estimate.fullName') }).fill(CUSTOMER);
      const printBtn = btn('quote.estimate.paperBtn');
      await printBtn.scrollIntoViewIfNeeded();
      expect((await printBtn.boundingBox())!.height).toBeGreaterThanOrEqual(44);
      await page.locator('[data-paper-sign]').scrollIntoViewIfNeeded();
      await shot('estimate_1366');
      await page.setViewportSize({ width: 390, height: 844 });
      await page.locator('[data-paper-sign]').scrollIntoViewIfNeeded();
      expect((await printBtn.boundingBox())!.height).toBeGreaterThanOrEqual(44);
      await shot('estimate_390');
      await page.setViewportSize({ width: 1366, height: 1024 });

      const before = await prints();
      await printBtn.click();
      expect(await prints()).toBe(before + 1);
      await expect(page.locator('section[data-paper-print]')).toHaveCount(1);
      await page.emulateMedia({ media: 'print' });
      const lines = page.locator('[data-paper-lines]');
      await expect(lines).toBeVisible();
      await expect(page.locator('.sigpad')).toBeHidden();                       // no screen pad, name box or tick on paper
      await expect(page.getByRole('checkbox', { name: t('quote.estimate.agree') })).toBeHidden();
      await expect(page.locator('.topbar')).toBeHidden();
      await expect(page.locator('[data-paper-sign]')).toBeHidden();             // the screen-only buttons
      // r2 (Vera 6): the date line prints empty; r2 (owner's eye 1): the reference line names the estimate, its date and total
      expect((await lines.locator('[data-paper-date] .paper-fill').innerText()).trim()).toBe('');
      const ref = (await lines.locator('[data-paper-ref]').innerText()).replace(/[\u2066-\u2069]/g, '');
      const total = (await page.locator('tr.total-row td.v').innerText()).trim();
      expect(ref).toContain(total);
      // r2 (owner's eye 2, 3): no empty preview box and no ticked boxes on paper
      await expect(page.locator('[data-render="none"]')).toBeHidden();
      await expect(page.locator('.excl-ro input')).toHaveCount(3);
      for (const box of await page.locator('.excl-ro input').all()) await expect(box).toBeHidden();
      // T-108 stays: nothing printed uses tabular digits
      const tnum = await page.evaluate(() => [...document.querySelectorAll('.shell *')]
        .filter((el) => el.getClientRects().length > 0 && getComputedStyle(el).fontVariantNumeric.includes('tabular-nums'))
        .map((el) => `${el.tagName.toLowerCase()}.${el.className}`));
      expect(tnum, 'printed elements with tabular-nums').toEqual([]);
      if (SHOTS) await page.screenshot({ path: join(SHOTS, `print_to_sign_${lang}.png`), fullPage: true });
      const bytes = await page.pdf({ preferCSSPageSize: true, printBackground: true });
      if (SHOTS) writeFileSync(join(SHOTS, `print_to_sign_${lang}.pdf`), bytes);
      const pdf = readPdf(bytes);
      await page.emulateMedia({ media: 'screen' });
      const has = (s: string) => pdfHas(pdf, s);
      const wanted = [t('quote.estimate.paperName'), t('quote.estimate.paperSignature'), t('quote.estimate.paperDate'), CUSTOMER, total,
        t('quote.estimate.titleCalc'), `1 / ${pdf.pages.length}`];
      if (!wanted.every(has)) console.log(`[pdf ${lang}] text objects:`, JSON.stringify(pdf.pages.map((p) => p.objects)));
      for (const s of wanted) expect(has(s), `PDF text has «${s}»`).toBe(true);
      // (the pad's hint has the same word as the printed «Signature» label: the pad itself is checked hidden above)
      for (const s of [t('quote.estimate.paperBtn'), t('quote.estimate.paperMark'), t('quote.estimate.signBtn'), t('quote.estimate.noPreview'), email]) {
        expect(has(s), `PDF text has no «${s}»`).toBe(false);
      }
      // r2 (Vera 7): the paper mode ends when that print ends (the browser's afterprint)
      await page.evaluate(() => window.dispatchEvent(new Event('afterprint')));
      await expect(page.locator('section[data-paper-print]')).toHaveCount(0);
      // the plain PDF button prints the estimate as before (the screen signature box, not the paper lines)
      await page.locator('.actionbar').getByRole('button', { name: exact(t('quote.estimate.pdf')) }).click();
      expect(await prints()).toBe(before + 2);
      await expect(page.locator('section[data-paper-print]')).toHaveCount(0);
    });

    test('3. "Mark as signed on paper" with a date: saved as paper, and Measuring opens as after a screen signature', async () => {
      await btn('quote.estimate.paperMark').click();
      const form = page.locator('[data-paper-form]');
      // r2 (owner's eye 5): the day in the quote's country order, the same on every device (he/IL 26/12/2026, en/US 12/26/2026)
      const date = form.locator('input[data-paper-day]');
      const now = await today();
      const shown = (iso: string) => { const [y, m, d] = iso.split('-'); return lang === 'he' ? `${d}/${m}/${y}` : `${m}/${d}/${y}`; };
      await expect(date).toHaveValue(shown(now));
      const save = btn('quote.estimate.paperSave');
      // a day after today can't be saved; the line says what is missing
      const next = new Date(runNow() + 3 * 86_400_000).toISOString().slice(0, 10);
      await date.fill(shown(next));
      await expect(save).toBeDisabled();
      await expect(page.locator('#paper-missing')).toHaveText(`${t('quote.estimate.paperMissingTitle')} ${t('quote.estimate.missingPaperDay')}`);
      await date.fill(shown(now));
      await expect(save).toBeEnabled();
      await shot('mark_paper');
      await save.click();
      await expect(page.locator('[data-signed-method="paper"]')).toBeVisible();
      await expect(page.locator('.signer')).toHaveText(CUSTOMER);
      await expect(page.locator('svg.sig-done')).toHaveCount(0);
      await expect.poll(async () => (await stored()).signed?.method).toBe('paper');
      const sg = (await stored()).signed!;
      expect(sg).toMatchObject({ name: CUSTOMER, method: 'paper', paperDay: now, strokes: [] });
      expect(typeof sg.markedAt).toBe('string');
      await page.locator('[data-signed-method="paper"]').scrollIntoViewIfNeeded();
      await shot('signed_paper');
      // the same unlock as a screen signature: the Measuring step, then Openings (D-159)
      await page.locator('.actionbar').getByRole('button', { name: exact(t('quote.flow.measure')) }).click();
      await expect(page).toHaveURL(new RegExp(`#/jobs/${job}/quote/measure$`));
      await expect(page.getByText(t('quote.measure.notSigned'))).toHaveCount(0);
      const flow = page.getByRole('navigation', { name: t('quote.flow.title') });
      await flow.getByRole('button', { name: new RegExp(t('quote.flow.openings')) }).click();
      await expect(page).toHaveURL(new RegExp(`#/jobs/${job}/quote/openings$`));
      await expect(page.locator('section.op-draw')).toBeVisible();
    });
  });
}
