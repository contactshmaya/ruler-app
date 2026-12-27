// T-123 (D-276 "Adopt 4"): the carpenter's job setup and the first-run pricing settings, one question per step with
// Previous / Next / Skip, and picture grids with a tick for the door style and the colour. Hebrew (RTL) and English,
// tablet (1366 × 1024, 1024 × 1366) and phone (390 × 844), on the local engine (fake login, $0, no photo at all).
// Owner's-eye shots of every step in both sizes when RULER_E2E_SHOTS names a folder (demo data only).
import { join } from 'node:path';
import { expect, test, type BrowserContext, type Page } from '@playwright/test';
import {
  BASE, cspGuard, DEVICE_TZ, emailLogin, engine, exact, firstLoginSetup, knownUser, LANGS, LOCALE, msg, openLogin, PIN, typePin, USERS,
  watchCsp, pinClock,
} from './helpers';

const SHOTS = process.env.RULER_E2E_SHOTS ?? '';
type Size = { width: number; height: number };
const SIZES: Record<string, Size> = { tabletL: { width: 1366, height: 1024 }, tabletP: { width: 1024, height: 1366 }, phone: { width: 390, height: 844 } };
const PHONE = SIZES.phone!;
const TABLET = SIZES.tabletL!;
const NAME: Record<'he' | 'en', string> = { he: 'מטבח הדגמה', en: 'Demo kitchen' };
const MATERIAL: Record<'he' | 'en', string> = { he: 'לוח הדגמה', en: 'Demo board' };
const RATE: Record<'he' | 'en', string> = { he: '450', en: '40' };

for (const lang of LANGS) {
  test.describe(`one question per step (${lang})`, () => {
    test.describe.configure({ mode: 'serial' });
    const user = USERS[lang].setup;
    const email = `setup-${lang}@e2e.invalid`;
    let ctx: BrowserContext;
    let page: Page;
    let csp: string[] = [];
    const t = (key: string, params?: Record<string, string | number>) => msg(lang, key, params);
    const btn = (key: string, params?: Record<string, string | number>) => page.getByRole('button', { name: exact(t(key, params)) });
    const wizard = () => page.locator('form.wizard');
    const count = (n: number, of: number) => expect(page.locator('[data-step-count]')).toHaveText(t('setup.stepOf', { n, of }));
    /** The page never scrolls sideways and every wizard button is a full touch target (>= 44 px). */
    async function layoutOk() {
      const r = await page.evaluate(() => {
        const bs = [...document.querySelectorAll<HTMLElement>('form.wizard button')].filter((b) => b.getBoundingClientRect().width > 0);
        return { sw: document.documentElement.scrollWidth, vw: innerWidth,
          small: bs.filter((b) => { const x = b.getBoundingClientRect(); return x.height < 44 || x.width < 44; }).length,
          // T-123 r2 (owner's eye 1-2): no label cut off, every foot arrow at full size (20 px) on every screen size
          clipped: bs.filter((b) => b.scrollWidth > b.clientWidth + 1).map((b) => b.textContent),
          arrows: [...document.querySelectorAll('form.wizard .wz-foot svg')].map((s) => Math.round(s.getBoundingClientRect().width)) };
      });
      expect(r.sw).toBeLessThanOrEqual(r.vw);
      expect(r.small).toBe(0);
      expect(r.clipped).toEqual([]);
      for (const w of r.arrows) expect(w).toBe(20);
    }
    /** Every size: layout checked, and a shot when asked (the same state in each size). */
    async function eachSize(name: string) {
      const back = page.viewportSize()!;
      for (const [k, size] of Object.entries(SIZES)) {
        await page.setViewportSize(size);
        await expect(wizard()).toBeVisible();
        await layoutOk();
        if (SHOTS) {
          await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
          await page.evaluate(() => new Promise((r) => requestAnimationFrame(() => r(null))));
          await page.screenshot({ path: join(SHOTS, `${name}_${k}_${lang}.png`) });
        }
      }
      await page.setViewportSize(back);
    }
    const lookKey = (job: string) => `ruler.quote.${user}.look.${job}`;

    test.beforeAll(async ({ browser }) => {
      ctx = await browser.newContext({ baseURL: BASE, locale: LOCALE[lang], timezoneId: DEVICE_TZ[lang], viewport: TABLET });
      await watchCsp(ctx);
      await pinClock(ctx);
      page = await ctx.newPage();
      csp = cspGuard(page);
    });
    test.afterEach(() => { expect(csp, 'CSP violations').toEqual([]); });
    test.afterAll(async () => { await ctx?.close(); });

    test('1. login → an empty job list', async () => {
      await openLogin(page, lang);
      await knownUser(page, email, user);
      await emailLogin(page, lang, email);
      await firstLoginSetup(page, lang, user);
      await expect(page.locator('html')).toHaveAttribute('dir', lang === 'he' ? 'rtl' : 'ltr');
    });

    test('2. new job, tablet: name → door style → colour, one per step; Previous keeps what was typed; the choices are kept', async () => {
      await btn('shell.jobs.new').click();
      await count(1, 3);
      await expect(page.getByRole('heading', { name: exact(t('setup.job.nameQ')) })).toBeVisible();
      await expect(btn('setup.back')).toBeDisabled();
      await page.getByRole('textbox', { name: t('shell.newJob.name') }).fill(NAME[lang]);
      await eachSize('job_1_name');
      await btn('setup.next').click();
      await count(2, 3);
      const models = page.getByRole('radiogroup', { name: t('setup.job.modelQ') });
      await expect(models.getByRole('radio')).toHaveCount(4);
      await expect(models.locator('.choice-tick')).toHaveCount(0);           // nothing chosen yet
      await models.getByRole('radio', { name: t('setup.model.frame') }).click();
      await expect(models.getByRole('radio', { name: t('setup.model.frame') })).toHaveAttribute('aria-checked', 'true');
      await expect(models.locator('[data-choice="frame"] .choice-tick')).toBeVisible();
      await expect(models.locator('.choice-tick')).toHaveCount(1);
      await eachSize('job_2_model');
      // Previous: the name is still there; Next brings the chosen style back
      await btn('setup.back').click();
      await count(1, 3);
      await expect(page.getByRole('textbox', { name: t('shell.newJob.name') })).toHaveValue(NAME[lang]);
      await btn('setup.next').click();
      await expect(models.getByRole('radio', { name: t('setup.model.frame') })).toHaveAttribute('aria-checked', 'true');
      await btn('setup.next').click();
      await count(3, 3);
      const colours = page.getByRole('radiogroup', { name: t('setup.job.colourQ') });
      await expect(colours.getByRole('radio')).toHaveCount(6);
      // T-123 r2 (owner's eye 3): the tick on dark colours (white ring), then cream as before
      for (const dark of ['navy', 'grey']) {
        await colours.getByRole('radio', { name: t(`swatch.${dark}`) }).click();
        await expect(colours.locator(`[aria-checked="true"] .choice-tick`)).toBeVisible();
        await eachSize(`job_3_colour_${dark}`);
      }
      await colours.getByRole('radio', { name: t('swatch.cream') }).click();
      await expect(colours.locator('.choice-tick')).toHaveCount(1);
      await eachSize('job_3_colour');
      await btn('shell.newJob.create').click();
      await expect(page).toHaveURL(/#\/jobs\/[A-Za-z0-9_-]+\/photos$/);
      const job = page.url().match(/#\/jobs\/([A-Za-z0-9_-]+)\/photos$/)![1]!;
      await expect(page.getByRole('heading', { level: 1, name: exact(NAME[lang]) })).toBeVisible();
      expect((await engine(page.request, user, 'GET', `/projects/${job}`)).body).toMatchObject({ title: NAME[lang] });
      expect(JSON.parse((await page.evaluate((k) => localStorage.getItem(k), lookKey(job)))!)).toEqual({ model: 'frame', colour: '#E8E4DA' });
    });

    test('3. new job, phone: Skip on every step = a job with no name and nothing chosen (the old blank form)', async () => {
      await page.setViewportSize(PHONE);
      await btn('shell.back').click();
      await btn('shell.jobs.new').click();
      await page.getByRole('textbox', { name: t('shell.newJob.name') }).fill('typed then skipped');
      await btn('setup.skip').click();
      await count(2, 3);
      await page.getByRole('radio', { name: t('setup.model.groove') }).click();
      await btn('setup.skip').click();
      await count(3, 3);
      await layoutOk();
      await btn('setup.skip').click();
      await expect(page).toHaveURL(/#\/jobs\/[A-Za-z0-9_-]+\/photos$/);
      const job = page.url().match(/#\/jobs\/([A-Za-z0-9_-]+)\/photos$/)![1]!;
      expect((await engine(page.request, user, 'GET', `/projects/${job}`)).body).toMatchObject({ title: '' });
      expect(await page.evaluate((k) => localStorage.getItem(k), lookKey(job))).toBeNull();
      await page.setViewportSize(TABLET);
      await btn('shell.back').click();
    });

    test('4. first pricing settings: ten questions; Next saves, Skip keeps the default; then the full form shows the values', async () => {
      await btn('quote.settings.open').click();
      await typePin(page, PIN);
      await expect(page.getByRole('heading', { level: 1, name: exact(t('quote.settings.title')) })).toBeVisible();
      const ids = ['kind', 'method', 'material', 'handles', 'hinges', 'delivery', 'install', 'sidePanel', 'profit', 'tax'];
      const q = (i: number) => expect(page.getByRole('heading', { level: 2, name: exact(t(`quote.setup.q.${ids[i]}`)) })).toBeVisible();
      await count(1, 10);
      await q(0);
      await expect(page.locator('[data-choice="calculated"] .choice-tick')).toBeVisible();   // the default, ticked
      await eachSize('price_1_kind');
      await btn('setup.skip').click();
      await count(2, 10); await q(1);
      await page.locator('[data-choice="fee"]').click();
      await page.getByRole('textbox', { name: exact(t('quote.settings.perFront')) }).fill('12');
      await eachSize('price_2_method');
      await btn('setup.next').click();
      await count(3, 10); await q(2);
      await page.getByRole('textbox', { name: exact(t('quote.settings.materialName', { n: 1 })) }).fill(MATERIAL[lang]);
      const unit = t(`quote.settings.perUnit.${lang === 'he' ? 'm2' : 'ft2'}`);
      await page.getByRole('textbox', { name: exact(t('quote.settings.rate', { unit, n: 1 })) }).fill(RATE[lang]);
      await eachSize('price_3_material');
      await btn('setup.next').click();
      await count(4, 10); await q(3);
      // a budget chosen and typed, then skipped: handles stay "reuse"
      await page.locator('[data-choice="new"]').click();
      await page.getByRole('textbox', { name: exact(t('quote.settings.handles')) }).fill('99');
      await eachSize('price_4_handles');
      await btn('setup.skip').click();
      await count(5, 10); await q(4);
      await eachSize('price_5_hinges');
      // Previous: back on handles, which show the old default again (the skipped draft is gone)
      await btn('setup.back').click();
      await count(4, 10);
      await expect(page.locator('[data-choice="reuse"]')).toHaveAttribute('aria-checked', 'true');
      await btn('setup.next').click();
      await count(5, 10);
      await btn('setup.skip').click();
      await count(6, 10); await q(5);
      await eachSize('price_6_delivery');
      await btn('setup.skip').click();
      await count(7, 10); await q(6);
      await eachSize('price_7_install');
      await btn('setup.skip').click();
      // T-130: the side panel price (blank = not set); typed and kept
      await count(8, 10); await q(7);
      await expect(page.getByRole('textbox', { name: exact(t('quote.settings.sidePanel')) })).toHaveValue('');
      await page.getByRole('textbox', { name: exact(t('quote.settings.sidePanel')) }).fill('140');
      await eachSize('price_7b_sidepanel');
      await btn('setup.next').click();
      await count(9, 10); await q(8);
      await page.getByRole('textbox', { name: exact(t('quote.settings.profit')) }).fill('20');
      await eachSize('price_8_profit');
      await btn('setup.next').click();
      await count(10, 10); await q(9);
      await eachSize('price_9_tax');
      await btn('setup.finish').click();
      // the full form, with what was kept and the defaults of what was skipped
      await expect(wizard()).toHaveCount(0);
      await expect(page.locator('[data-save="saved"]')).toBeVisible();
      await expect(page.getByRole('textbox', { name: exact(t('quote.settings.materialName', { n: 1 })) })).toHaveValue(MATERIAL[lang]);
      await expect(page.getByRole('textbox', { name: exact(t('quote.settings.perFront')) })).toHaveValue('12');
      await expect(page.getByRole('textbox', { name: exact(t('quote.settings.profit')) })).toHaveValue('20');
      await expect(page.getByRole('textbox', { name: exact(t('quote.settings.sidePanel')) })).toHaveValue('140');
      await expect(page.getByRole('radiogroup', { name: t('quote.settings.handles') }).getByRole('radio', { name: t('quote.settings.reuseHandles') }))
        .toHaveAttribute('aria-checked', 'true');
      await expect(page.getByRole('radiogroup', { name: t('quote.settings.type') }).getByRole('radio', { name: t('quote.settings.calculated') }))
        .toHaveAttribute('aria-checked', 'true');
      await expect(page.getByRole('textbox', { name: exact(t('quote.settings.taxRate')) })).toHaveValue(lang === 'he' ? '18' : '');
      if (SHOTS) await page.screenshot({ path: join(SHOTS, `price_10_form_tabletL_${lang}.png`) });
    });

    test('5. the steps are not asked again; "Step by step" opens them; "All settings on one page" leaves them', async () => {
      await btn('shell.back').click();
      await btn('quote.settings.open').click();
      await typePin(page, PIN);
      await expect(page.getByRole('textbox', { name: exact(t('quote.settings.materialName', { n: 1 })) })).toHaveValue(MATERIAL[lang]);
      await expect(wizard()).toHaveCount(0);
      await btn('quote.setup.open').click();
      await count(1, 10);
      await expect(page.getByRole('textbox', { name: exact(t('quote.settings.materialName', { n: 1 })) })).toHaveCount(0);
      await page.setViewportSize(PHONE);
      await layoutOk();
      await btn('quote.setup.all').click();
      await expect(wizard()).toHaveCount(0);
      await expect(page.getByRole('textbox', { name: exact(t('quote.settings.profit')) })).toHaveValue('20');
      await page.setViewportSize(TABLET);
    });
  });
}
