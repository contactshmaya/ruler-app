// T-152 (stack 2 owner's eye, 2026-12-28): three small layout checks, tablet landscape + portrait and an upright phone,
// Hebrew + English, on the local engine (fake login, fake map + render providers, $0, synthetic kitchen only, rule A9):
//   1. the preview's colour row and "Show the preview" sit above the bottom (summary) bar on the first view (tablet:
//      it sat under the bar in Hebrew at 1366 x 1024);
//   2. a kitchen with two photos: "Show the preview" stays whole in the phone's first view while a colour is painted;
//   3. the quote picture's front numbers are readable on a phone (they were about 8 px high at 390 px wide).
// The layout checks always run; the screenshots only when RULER_E2E_SHOTS names a folder.
import { randomUUID } from 'node:crypto';
import { mkdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { expect, test, type BrowserContext, type Page } from '@playwright/test';
import { API, BASE, cspGuard, DEVICE_TZ, emailLogin, firstLoginSetup, knownUser, LANGS, LOCALE, openLogin, PHOTO, USERS, watchCsp, pinClock } from './helpers';

const SHOTS = process.env.RULER_E2E_SHOTS ?? '';
const SIZES = [{ width: 1366, height: 1024 }, { width: 1024, height: 1366 }, { width: 390, height: 844 }] as const;
const sz = (v: { width: number; height: number }) => `${v.width}x${v.height}`;
/** The quote picture's front numbers: never smaller than this on screen (px, the label's drawn height). */
const MIN_LABEL_PX = 14;
/** r3: the preview picture's height on a sideways tablet (1366 x 1024, two photos): 634.9 px reached (the 62dvh cap, as
 * before T-152; 489 px after r1). */
const MIN_PICTURE_PX = 634;

for (const lang of LANGS) {
  test.describe(`T-152 layout (${lang})`, () => {
    test.describe.configure({ mode: 'serial' });
    const user = USERS[lang]?.t152 ?? '';
    const email = `t152-${lang}@e2e.invalid`;
    const auth = { Authorization: `Bearer fake:${user}` };
    let ctx: BrowserContext;
    let page: Page;
    let csp: string[] = [];
    let job = '';
    const photos: string[] = [];
    const go = async (hash: string) => { await page.evaluate((h) => { location.hash = h; }, hash); };
    const shot = async (name: string, v: { width: number; height: number }) => {
      if (!SHOTS) return;
      mkdirSync(SHOTS, { recursive: true });
      await page.screenshot({ path: join(SHOTS, `t152_${name}_${sz(v)}_${lang}.png`) });
    };
    /** The first view's bottom: the summary bar's top where it is a fixed row (tablet), else the screen's bottom. */
    const viewBottom = async () => page.evaluate(() => {
      const r = document.querySelector('.sumbar')?.getBoundingClientRect();
      return r && r.height > 0 && r.top < window.innerHeight ? r.top : window.innerHeight;
    });
    const toTop = async () => page.evaluate(() => { for (const el of document.querySelectorAll('.shell, .content')) el.scrollTo(0, 0); });
    const bottomOf = async (sel: string) => page.locator(sel).first().evaluate((el) => el.getBoundingClientRect().bottom);

    test.beforeAll(async ({ browser }) => {
      ctx = await browser.newContext({ baseURL: BASE, locale: LOCALE[lang], timezoneId: DEVICE_TZ[lang], viewport: SIZES[0], hasTouch: true });
      await watchCsp(ctx);
      await pinClock(ctx);
      page = await ctx.newPage();
      csp = cspGuard(page);
    });
    test.afterEach(() => { expect(csp, 'CSP violations').toEqual([]); });
    test.afterAll(async () => { await ctx?.close(); });

    test('0. a demo job: 2 synthetic photos with automatic maps', async () => {
      await openLogin(page, lang);
      await knownUser(page, email, user);
      await emailLogin(page, lang, email);
      await firstLoginSetup(page, lang, user);
      const r = page.request;
      const p = await r.post(`${API}/projects`, { headers: auth, data: { title: lang === 'he' ? 'מטבח לדוגמה' : 'Sample kitchen', training_consent: false } });
      expect(p.status()).toBeLessThan(300);
      job = ((await p.json()) as { project_id: string }).project_id;
      const bytes = readFileSync(PHOTO);
      for (let i = 0; i < 2; i++) {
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
    });

    test('1 + 2 + 3. colour row and "Show the preview" in the first view (painting, done, 2 photos); quote numbers readable', async () => {
      const colours = ['navy', 'brick', 'brown'] as const;
      for (const [i, v] of SIZES.entries()) {
        await page.setViewportSize(v);
        await go(`#/jobs/${job}/photo/${photos[0]}/preview`);
        const make = page.locator('button.btn-primary.btn-lg');
        await expect(make).toBeEnabled({ timeout: 20_000 });
        await expect(page.locator('.photo-chips button')).toHaveCount(2);
        await page.locator(`[data-swatch="${colours[i]}"]`).click();
        await expect(page.locator('.swatches[data-locked="true"]')).toBeVisible();
        await toTop();                                     // the first view (the tap scrolled the swatch into view)
        await shot('preview_painting', v);
        const bottom = await viewBottom();
        expect.soft(await bottomOf('button.btn-primary.btn-lg'), `${sz(v)} painting: "Show the preview" above the view's bottom (${bottom})`).toBeLessThanOrEqual(bottom + 0.5);
        expect.soft(await bottomOf('.swatches'), `${sz(v)} painting: colour row above the view's bottom`).toBeLessThanOrEqual(bottom + 0.5);
        await expect(page.locator('[data-picture-colour]:not([data-making])')).toBeVisible({ timeout: 60_000 });
        await toTop();
        await page.waitForTimeout(400);
        await shot('preview_done', v);
        const bottom2 = await viewBottom();
        expect.soft(await bottomOf('.swatches'), `${sz(v)} done: colour row above the view's bottom (${bottom2})`).toBeLessThanOrEqual(bottom2 + 0.5);
        expect.soft(await bottomOf('button.btn-primary.btn-lg'), `${sz(v)} done: "Show the preview" above the view's bottom`).toBeLessThanOrEqual(bottom2 + 0.5);
        // r3 (owner's eye FIX; T-053 N1 / N2 kept): sideways tablet, the picture keeps as much height as the thin band
        // allows (two photos); the label and the zoom buttons stay off the picture
        if (v.width > v.height) {
          const img = (await page.locator('.preview-wrap .stage img').boundingBox())!;
          console.log(`t152 ${lang} ${sz(v)}: preview picture ${img.height.toFixed(1)} px high`);
          expect.soft(img.height, `${sz(v)}: preview picture height`).toBeGreaterThanOrEqual(MIN_PICTURE_PX);
          for (const sel of ['.preview-wrap .stage .tag', '.preview-wrap .stage .zoom-btns']) {
            const b = (await page.locator(sel).boundingBox())!;
            const meet = Math.min(b.x + b.width, img.x + img.width) - Math.max(b.x, img.x) > 0.5 && Math.min(b.y + b.height, img.y + img.height) - Math.max(b.y, img.y) > 0.5;
            expect.soft(meet, `${sz(v)}: ${sel} off the picture`).toBe(false);
          }
        }
        for (const b of await page.locator('.preview-wrap .zoom-btn').all()) expect.soft((await b.boundingBox())!.height).toBeGreaterThanOrEqual(44);
        // targets stay >= 44 px
        for (const b of await page.locator('[data-swatch]').all()) expect.soft((await b.boundingBox())!.height).toBeGreaterThanOrEqual(44);
      }
      await page.setViewportSize(SIZES[0]);
      // 3. the quote picture's front numbers are readable on every size (same test: soft checks, so every shot is taken)
      for (const v of SIZES) {
        await page.setViewportSize(v);
        await go(`#/jobs/${job}/quote/scale`);
        await expect(page.locator('.quote-screen .spin')).toHaveCount(0, { timeout: 15_000 });
        const labels = page.locator('svg.scale-svg text.fr-label');
        await expect(labels.first()).toBeVisible({ timeout: 20_000 });
        await toTop();
        await page.waitForTimeout(400);
        await shot('quote_numbers', v);
        const hs = await labels.evaluateAll((els) => els.map((e) => e.getBoundingClientRect().height));
        expect(hs.length).toBeGreaterThan(0);
        expect.soft(Math.min(...hs), `${sz(v)}: smallest front number's height on screen`).toBeGreaterThanOrEqual(MIN_LABEL_PX);
        // T-157 (T-152 owner's eye side note): on the upright phone the quote picture's zoom buttons sit above the
        // action bar in the first view (they sat under it), each still a 44 px target
        if (v.width < 600) {
          const zb = (await page.locator('.cv .zoom-btns').boundingBox())!;
          const bar = (await page.locator('.quote-screen > .actionbar').boundingBox())!;
          console.log(`t157 ${lang} ${sz(v)}: quote zoom buttons ${zb.y.toFixed(1)}-${(zb.y + zb.height).toFixed(1)}, action bar top ${bar.y.toFixed(1)}`);
          expect.soft(zb.y + zb.height, `${sz(v)}: quote zoom buttons above the action bar (${bar.y})`).toBeLessThanOrEqual(bar.y + 0.5);
          expect.soft(zb.y, `${sz(v)}: quote zoom buttons on the screen`).toBeGreaterThanOrEqual(0);
          for (const b of await page.locator('.cv .zoom-btn').all()) expect.soft(Math.min((await b.boundingBox())!.width, (await b.boundingBox())!.height)).toBeGreaterThanOrEqual(44);
        }
      }
      await page.setViewportSize(SIZES[0]);
    });
  });
}
