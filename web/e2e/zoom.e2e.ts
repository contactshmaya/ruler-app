// T-053: pinch-zoom and pan inside the photo, on a TOUCH phone (Android Chrome emulation), Hebrew and English, on the
// local engine (fake login, fake map + render providers, $0, synthetic kitchen only).
//   Scale screen: two fingers pinch the photo bigger; zoomed, one finger pans the photo (the page stays) and a tap still
//   picks the front / places the point exactly under the finger; the whole-photo button goes back to fit, and then a
//   swipe on the photo scrolls the page again (T-055). The + / − / whole-photo buttons are ≥ 44 px.
//   Preview: a double tap zooms in and back out; + zooms; zoomed, one finger pans the picture. The preview button stays
//   busy until the new picture is on screen (part 2).
//   r3: a zoomed tile-point drag (magnifier) lands right; at the A10 sizes no zoom button or label covers the photo at fit,
//   and the label stays off a zoomed photo (owner's eye N1 / N2).
//   T-067: on a sideways phone (844 × 390, 667 × 375, 740 × 360) the preview's first view shows the whole picture and its zoom buttons.
// Touches go through Chromium's own input pipeline (CDP Input.dispatchTouchEvent), so touch-action is under test.
import { randomUUID } from 'node:crypto';
import { mkdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { expect, test, type BrowserContext, type CDPSession, type Page } from '@playwright/test';
import {
  API, BASE, cspGuard, DEVICE_TZ, emailLogin, exact, firstLoginSetup, knownUser, LANGS, LOCALE, msg, openLogin,
  PHOTO, USERS, watchCsp, pinClock,
} from './helpers';

const SHOTS = process.env.RULER_E2E_SHOTS ?? '';
type Size = { width: number; height: number };
const PHONE: Size = { width: 390, height: 844 };
const SIZES: Size[] = [PHONE, { width: 844, height: 390 }, { width: 768, height: 1024 }, { width: 1366, height: 1024 }];
// T-065: short sideways phones (375 px and 360 px tall): the overlap test 6b runs there too
const SHORT_LAND: Size[] = [{ width: 667, height: 375 }, { width: 740, height: 360 }];
const sizeName = (s: Size) => `${s.width}x${s.height}`;
const WIDTH: Record<'he' | 'en', string> = { he: '600', en: '24' };
type Pt = [number, number];

for (const lang of LANGS) {
  test.describe(`T-053 zoom on a touch phone (${lang})`, () => {
    test.describe.configure({ mode: 'serial' });
    const user = USERS[lang].zoom;
    const email = `zoom-${lang}@e2e.invalid`;
    const auth = { Authorization: `Bearer fake:${user}` };
    let ctx: BrowserContext;
    let page: Page;
    let cdp: CDPSession;
    let job = '';
    let photo = '';
    let csp: string[] = [];
    const t = (key: string, params?: Record<string, string | number>) => msg(lang, key, params);
    const btn = (key: string, params?: Record<string, string | number>) => page.getByRole('button', { name: exact(t(key, params)) });
    const settle = () => page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => r(null)))));
    const scrollTop = () => page.evaluate(() => Math.max(document.querySelector('.shell')?.scrollTop ?? 0, document.querySelector('.shell .content')?.scrollTop ?? 0));
    const toTop = () => page.evaluate(() => { for (const s of ['.shell', '.shell .content']) { const e = document.querySelector(s); if (e) e.scrollTop = 0; } });
    const touch = (type: string, pts: Pt[]) => cdp.send('Input.dispatchTouchEvent', { type, touchPoints: pts.map(([x, y], id) => ({ x, y, id })) });
    async function swipe(from: Pt, to: Pt, steps = 12) {
      await touch('touchStart', [from]);
      for (let i = 1; i <= steps; i++) {
        const k = i / steps;
        await touch('touchMove', [[from[0] + (to[0] - from[0]) * k, from[1] + (to[1] - from[1]) * k]]);
        await new Promise((r) => setTimeout(r, 16));
      }
      await touch('touchEnd', []);
      await settle();
    }
    /** Two fingers from a0 / b0 spread to a1 / b1 together. */
    async function pinch(a0: Pt, b0: Pt, a1: Pt, b1: Pt, steps = 12) {
      await touch('touchStart', [a0, b0]);
      for (let i = 1; i <= steps; i++) {
        const k = i / steps;
        const l = (p: Pt, q: Pt): Pt => [p[0] + (q[0] - p[0]) * k, p[1] + (q[1] - p[1]) * k];
        await touch('touchMove', [l(a0, a1), l(b0, b1)]);
        await new Promise((r) => setTimeout(r, 16));
      }
      await touch('touchEnd', []);
      await settle();
    }
    async function tapAt(p: Pt) { await touch('touchStart', [p]); await touch('touchEnd', []); await settle(); }
    /** Two taps back to back (the double-tap window is 300 ms; nothing waits between them). */
    async function doubleTap(p: Pt) {
      for (let i = 0; i < 2; i++) { await touch('touchStart', [p]); await touch('touchEnd', []); }
      await settle();
    }
    /** The scale photo's box and its view (from the SVG viewBox: screen = (image − vb.xy) × box / vb.wh). */
    async function scaleView() {
      const svg = page.locator('svg.scale-svg');
      const b = (await svg.boundingBox())!;
      const vb = (await svg.getAttribute('viewBox'))!.split(' ').map(Number) as [number, number, number, number];
      const k = Math.min(b.width / vb[2], b.height / vb[3]);
      const ox = b.x + (b.width - vb[2] * k) / 2 - vb[0] * k, oy = b.y + (b.height - vb[3] * k) / 2 - vb[1] * k;
      return { b, k, at: (p: Pt): Pt => [ox + p[0] * k, oy + p[1] * k], img: (s: Pt): Pt => [(s[0] - ox) / k, (s[1] - oy) / k] };
    }
    const zoomLevel = async () => Number(await page.locator('.zoom-btns').getAttribute('data-zoom'));
    const selected = () => page.locator('svg.scale-svg polygon.fr.on').count();
    async function savedTile() {
      const at = await page.locator('[data-tile-handle]').evaluateAll((hs) => hs.map((h) => (h as HTMLElement).dataset.at!.split(',').map(Number) as Pt));
      return at.length === 2 ? { a: at[0]!, b: at[1]! } : null;
    }

    test.beforeAll(async ({ browser }) => {
      ctx = await browser.newContext({ baseURL: BASE, locale: LOCALE[lang], timezoneId: DEVICE_TZ[lang], viewport: PHONE, hasTouch: true, isMobile: true, deviceScaleFactor: 3 });
      await watchCsp(ctx);
      await pinClock(ctx);                    // T-062: the run's pinned clock
      page = await ctx.newPage();
      csp = cspGuard(page);
      cdp = await ctx.newCDPSession(page);
    });
    test.afterEach(() => { expect(csp, 'CSP violations').toEqual([]); });
    test.afterAll(async () => { await ctx?.close(); });

    test('1. login on a touch phone; a job with one synthetic photo and its automatic map; the scale screen', async () => {
      await openLogin(page, lang);
      await knownUser(page, email, user);
      await emailLogin(page, lang, email);
      await firstLoginSetup(page, lang, user);
      const r = page.request;
      const p = await r.post(`${API}/projects`, { headers: auth, data: { title: lang === 'he' ? 'מטבח זום' : 'Zoom kitchen', training_consent: false } });
      expect(p.status()).toBeLessThan(300);
      job = ((await p.json()) as { project_id: string }).project_id;
      const u = await r.post(`${API}/projects/${job}/photos?request_id=${randomUUID()}&allow_small=false`,
        { headers: { ...auth, 'Content-Type': 'image/jpeg' }, data: readFileSync(PHOTO) });
      expect(u.status()).toBeLessThan(300);
      photo = ((await u.json()) as { photo_id: string }).photo_id;
      const a = await r.post(`${API}/jobs/auto-map`, { headers: auth, data: { photo_id: photo, request_id: randomUUID(),
        provider_consent: true, consent_version: '2026-12-22' } });
      expect(a.status()).toBeLessThan(300);
      const jid = ((await a.json()) as { job_id: string }).job_id;
      await expect.poll(async () => ((await (await r.get(`${API}/jobs/${jid}`, { headers: auth })).json()) as { status: string }).status,
        { timeout: 30_000 }).toBe('done');
      await page.evaluate((j) => { location.hash = `#/jobs/${j}/quote/scale`; }, job);
      await expect(page.getByRole('heading', { name: exact(t('quote.scale.step1')) })).toBeVisible();
      await expect(page.locator('svg.scale-svg image')).toBeAttached();
    });

    test('2. scale: the zoom buttons are ≥ 44 px; − and whole photo are off at fit', async () => {
      for (const k of ['zoom.in', 'zoom.out', 'zoom.fit']) {
        const r = (await btn(k).boundingBox())!;
        expect(Math.min(r.width, r.height), `${k} ≥ 44 px`).toBeGreaterThanOrEqual(44);
      }
      await expect(btn('zoom.in')).toBeEnabled();
      await expect(btn('zoom.out')).toBeDisabled();
      await expect(btn('zoom.fit')).toBeDisabled();
      await expect(page.locator('.scale-wrap')).not.toHaveAttribute('data-zoomed', 'true');
    });

    test('3. scale: two fingers pinch the photo bigger, the page stays; zoomed, one finger pans the photo and picks nothing', async () => {
      await page.locator('svg.scale-svg').evaluate((e) => e.scrollIntoView({ block: 'center' }));
      await settle();
      const v0 = await scaleView();
      const c: Pt = [v0.b.x + v0.b.width / 2, v0.b.y + v0.b.height / 2];
      const mid = v0.img(c);
      const before = await scrollTop();
      await pinch([c[0] - 30, c[1]], [c[0] + 30, c[1]], [c[0] - 90, c[1]], [c[0] + 90, c[1]]);
      await expect(page.locator('.scale-wrap')).toHaveAttribute('data-zoomed', 'true');
      const z = await zoomLevel();
      console.log(`T-053 ${lang}: pinch 60 → 180 px gave zoom ${z.toFixed(2)} × fit`);
      expect(z, 'the pinch zoomed about 3 ×').toBeGreaterThan(2.5);
      expect(Math.abs((await scrollTop()) - before), 'the page did not scroll or zoom during the pinch').toBeLessThanOrEqual(1);
      const v1 = await scaleView();
      const m = v1.at(mid);
      expect(Math.hypot(m[0] - c[0], m[1] - c[1]), 'the photo point between the fingers stayed under them').toBeLessThanOrEqual(3);
      expect(await selected(), 'a pinch picks no front').toBe(0);
      // one finger: pans the photo by its travel, the page does not scroll, nothing is picked
      const s0 = await scrollTop();
      await swipe([c[0], c[1] + 40], [c[0] - 60, c[1] - 40]);
      const v2 = await scaleView();
      const p2 = v2.at(mid);
      expect(Math.abs((await scrollTop()) - s0), 'zoomed: the page does not scroll under one finger').toBeLessThanOrEqual(1);
      expect(Math.abs(p2[0] - (m[0] - 60)), 'the photo moved with the finger, x').toBeLessThanOrEqual(3);
      expect(Math.abs(p2[1] - (m[1] - 80)), 'the photo moved with the finger, y').toBeLessThanOrEqual(3);
      expect(await selected(), 'a pan picks no front').toBe(0);
      await expect(btn('zoom.out')).toBeEnabled();
      await expect(btn('zoom.fit')).toBeEnabled();
    });

    test('4. scale: zoomed, a tap picks the front under the finger and a tile point lands exactly under it', async () => {
      // a front fully in view: tap its middle
      const v = await scaleView();
      const fronts = await page.locator('svg.scale-svg polygon[data-front]').evaluateAll((ps) => ps.map((p) => {
        const r = p.getBoundingClientRect();
        return { id: (p as SVGElement).dataset.front!, x: r.x + r.width / 2, y: r.y + r.height / 2, w: r.width, h: r.height };
      }));
      const inBox = fronts.find((f) => f.x > v.b.x + 40 && f.x < v.b.x + v.b.width - 40 && f.y > v.b.y + 40 && f.y < v.b.y + v.b.height - 40
        && f.w > 30 && f.h > 30);
      expect(inBox, 'a front in view while zoomed').toBeTruthy();
      await tapAt([inBox!.x, inBox!.y]);
      await expect.poll(async () => page.locator('svg.scale-svg polygon.fr.on').getAttribute('data-front')).toBe(inBox!.id);
      const width = page.locator('aside [data-scale-step="1"] .field input').first();
      await width.fill(WIDTH[lang]);
      await width.press('Tab');
      await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
      await settle();
      await btn('quote.scale.markTile').click();
      await page.locator('svg.scale-svg').evaluate((e) => e.scrollIntoView({ block: 'center' }));
      await settle();
      await expect(page.locator('.scale-wrap')).toHaveAttribute('data-zoomed', 'true');   // marking keeps the zoom
      const vz = await scaleView();
      const A: Pt = [vz.b.x + vz.b.width * 0.35, vz.b.y + vz.b.height * 0.6];
      const B: Pt = [vz.b.x + vz.b.width * 0.65, vz.b.y + vz.b.height * 0.6];
      await tapAt(A);
      await expect(btn('quote.scale.tilePoints', { n: 1 })).toBeVisible();
      await tapAt(B);
      await expect.poll(savedTile, { timeout: 10_000 }).not.toBeNull();
      const tile = (await savedTile())!;
      for (const [got, want] of [[tile.a, vz.img(A)], [tile.b, vz.img(B)]] as const) {
        expect(Math.abs(got[0] - want[0]), 'x under the finger (zoomed)').toBeLessThanOrEqual(1 / vz.k + 0.5);
        expect(Math.abs(got[1] - want[1]), 'y under the finger (zoomed)').toBeLessThanOrEqual(1 / vz.k + 0.5);
      }
      // each point's touch target sits on its cross
      for (const i of [0, 1]) {
        const h = (await page.locator(`[data-tile-handle="${i}"]`).boundingBox())!;
        const x = (await page.locator(`svg.scale-svg [data-tile-cross="${i}"]`).boundingBox())!;
        expect(Math.hypot(h.x + h.width / 2 - (x.x + x.width / 2), h.y + h.height / 2 - (x.y + x.height / 2)), 'target on its cross').toBeLessThanOrEqual(1.5);
      }
      if (SHOTS) { mkdirSync(SHOTS, { recursive: true }); await page.screenshot({ path: join(SHOTS, `scale_zoomed_points_${sizeName(PHONE)}_${lang}.png`), scale: 'css' }); }
    });

    test('4b. scale, zoomed: a finger drags a tile point (magnifier shown), it lands at the right image point, the page and the zoom stay', async () => {
      await expect(page.locator('.scale-wrap')).toHaveAttribute('data-zoomed', 'true');
      const v = await scaleView();
      const vb0 = await page.locator('svg.scale-svg').getAttribute('viewBox');
      const tile0 = (await savedTile())!;
      const hb = (await page.locator('[data-tile-handle="0"]').boundingBox())!;
      const from: Pt = [hb.x + hb.width / 2 + 6, hb.y + hb.height / 2 - 6];   // 6 px off the point: no jump
      const to: Pt = [from[0] - 40, from[1] - 30];
      const before = await scrollTop();
      let loupe = false;
      await touch('touchStart', [from]);
      for (let i = 1; i <= 12; i++) {
        await touch('touchMove', [[from[0] + (to[0] - from[0]) * i / 12, from[1] + (to[1] - from[1]) * i / 12]]);
        await new Promise((r) => setTimeout(r, 16));
        if (i === 10) {
          loupe = await page.locator('[data-loupe]').isVisible();
          if (SHOTS) { mkdirSync(SHOTS, { recursive: true }); await page.screenshot({ path: join(SHOTS, `scale_zoomed_drag_loupe_${sizeName(PHONE)}_${lang}.png`), scale: 'css' }); }
        }
      }
      await touch('touchEnd', []);
      await settle();
      expect(loupe, 'the magnifier shows while dragging, zoomed').toBe(true);
      await expect(page.locator('[data-loupe]')).toHaveCount(0);
      expect(Math.abs((await scrollTop()) - before), 'the page did not scroll').toBeLessThanOrEqual(1);
      expect(await page.locator('svg.scale-svg').getAttribute('viewBox'), 'the photo did not pan under a point drag').toBe(vb0);
      await expect.poll(async () => (await savedTile())?.a[0], { timeout: 10_000 }).not.toBe(tile0.a[0]);
      const tile = (await savedTile())!;
      console.log(`T-053 ${lang}: zoomed drag at ${v.k.toFixed(3)} screen px per image px moved point 1 by ${(tile.a[0] - tile0.a[0]).toFixed(2)}, ${(tile.a[1] - tile0.a[1]).toFixed(2)} image px (want ${(-40 / v.k).toFixed(2)}, ${(-30 / v.k).toFixed(2)})`);
      expect(Math.abs(tile.a[0] - (tile0.a[0] - 40 / v.k)), 'x moved by the finger / zoomed scale').toBeLessThanOrEqual(2 / v.k);
      expect(Math.abs(tile.a[1] - (tile0.a[1] - 30 / v.k)), 'y moved by the finger / zoomed scale').toBeLessThanOrEqual(2 / v.k);
      expect(tile.b, 'the other point stays').toEqual(tile0.b);
    });

    test('5. scale: the whole-photo button goes back to fit; then a swipe on the photo scrolls the page again (T-055)', async () => {
      await btn('zoom.fit').click();
      await expect(page.locator('.scale-wrap')).not.toHaveAttribute('data-zoomed', 'true');
      expect(await zoomLevel()).toBe(1);
      await toTop();
      await settle();
      const b = (await page.locator('svg.scale-svg').boundingBox())!;
      const x = b.x + b.width / 2, y = b.y + Math.min(b.height * 0.7, 500);
      const before = await scrollTop();
      await swipe([x, y], [x, y - 260]);
      await page.waitForTimeout(300);
      expect((await scrollTop()) - before, 'not zoomed: the page scrolls over the photo').toBeGreaterThan(100);
      // + zooms one step (2 ×), − back to fit
      await page.locator('svg.scale-svg').evaluate((e) => e.scrollIntoView({ block: 'center' }));
      await btn('zoom.in').click();
      expect(await zoomLevel()).toBeCloseTo(2, 2);
      await btn('zoom.out').click();
      expect(await zoomLevel()).toBe(1);
    });

    test('5b. preview: the button stays busy until the new picture is on screen, not only until the job ends', async () => {
      await page.evaluate((x) => { location.hash = `#/jobs/${x.j}/photo/${x.p}/preview`; }, { j: job, p: photo });
      const make = btn('shell.preview.make');
      await expect(make).toBeEnabled({ timeout: 15_000 });
      // hold the finished render's picture download for 2.5 s (a slow phone line)
      const HOLD = 2500;
      let held = 0;
      await page.route(/\/jobs\/[^/]+\/image$/, async (r) => { held++; await new Promise((ok) => setTimeout(ok, HOLD)); await r.continue(); });
      await make.click();
      await expect(page.locator('[data-preview-phase]')).toBeVisible();
      await expect.poll(async () => page.locator('[data-preview-phase]').getAttribute('data-preview-phase'), { timeout: 30_000 }).toBe('loading');
      await expect(make, 'the job is done but the picture is not shown yet: still busy').toBeDisabled();
      await expect(page.getByText(t('shell.preview.loading'))).toBeVisible();
      if (SHOTS) {                                         // owner's eye N4: the busy button and its status line
        mkdirSync(SHOTS, { recursive: true });
        await make.scrollIntoViewIfNeeded();
        await page.screenshot({ path: join(SHOTS, `preview_busy_${sizeName(PHONE)}_${lang}.png`), scale: 'css' });
      }
      await expect(make).toBeEnabled({ timeout: 30_000 });
      expect(held, 'the picture download was held').toBeGreaterThan(0);
      // when the button came back the new picture was on screen (decoded)
      const shown = await page.locator('.stage img').evaluate((e) => (e as HTMLImageElement).complete && (e as HTMLImageElement).naturalWidth > 0);
      expect(shown, 'the picture had loaded when the button came back').toBe(true);
      await expect(page.locator('[data-label="preview"]')).toBeVisible();
      const ms = (await page.locator('.stage').getAttribute('data-preview-ms'))!.split(',').map(Number);
      console.log(`T-053 ${lang}: tap → job done ${ms[0]} ms, job done → picture shown ${ms[1]} ms (download held ${HOLD} ms)`);
      expect(ms[1], 'the wait covered the held download').toBeGreaterThanOrEqual(HOLD - 100);
      await page.unroute(/\/jobs\/[^/]+\/image$/);
    });

    test('6. preview: a double tap zooms in and back out; + zooms; zoomed, one finger pans the picture and the page stays', async () => {
      await expect(page.locator('[data-label="preview"]')).toBeVisible({ timeout: 30_000 });
      await expect(btn('shell.preview.make')).toBeEnabled({ timeout: 15_000 });
      const stage = page.locator('.stage');
      const img = page.locator('.stage img');
      await img.evaluate((e) => e.scrollIntoView({ block: 'center' }));
      await settle();
      const r = (await img.boundingBox())!;
      const c: Pt = [r.x + r.width / 2, r.y + r.height / 2];
      await doubleTap(c);
      await expect(stage).toHaveAttribute('data-zoomed', 'true');
      expect(await zoomLevel()).toBeCloseTo(2, 2);
      const before = await scrollTop();
      const tr0 = await img.evaluate((e) => getComputedStyle(e).transform);
      await swipe([c[0], c[1]], [c[0] - 50, c[1] - 30]);
      expect(Math.abs((await scrollTop()) - before), 'zoomed: the page does not scroll').toBeLessThanOrEqual(1);
      expect(await img.evaluate((e) => getComputedStyle(e).transform), 'the picture moved').not.toBe(tr0);
      if (SHOTS) { mkdirSync(SHOTS, { recursive: true }); await page.screenshot({ path: join(SHOTS, `preview_zoomed_${sizeName(PHONE)}_${lang}.png`), scale: 'css' }); }
      await page.waitForTimeout(400);                     // not a double tap with the swipe's end
      await doubleTap(c);
      await expect(stage).not.toHaveAttribute('data-zoomed', 'true');
      await btn('zoom.in').click();
      await expect(stage).toHaveAttribute('data-zoomed', 'true');
      await btn('zoom.fit').click();
      await expect(stage).not.toHaveAttribute('data-zoomed', 'true');
      for (const k of ['zoom.in', 'zoom.out', 'zoom.fit']) {
        const b = (await btn(k).boundingBox())!;
        expect(Math.min(b.width, b.height), `${k} ≥ 44 px`).toBeGreaterThanOrEqual(44);
      }
    });

    test('6b. owner\'s eye N1 / N2 at the A10 sizes: at fit no zoom button and no label on the photo; zoomed, the label stays off the photo', async () => {
      type R = { x: number; y: number; width: number; height: number };
      const meet = (a: R, b: R) => Math.min(a.x + a.width, b.x + b.width) - Math.max(a.x, b.x) > 0.5 && Math.min(a.y + a.height, b.y + b.height) - Math.max(a.y, b.y) > 0.5;
      const box = async (sel: string) => (await page.locator(sel).first().boundingBox())!;
      for (const size of [...SIZES, ...SHORT_LAND]) {
        const where = sizeName(size);
        await page.setViewportSize(size);
        // preview: the picture's own box at fit
        await page.evaluate((x) => { location.hash = `#/jobs/${x.j}/photo/${x.p}/preview`; }, { j: job, p: photo });
        await expect(page.locator('[data-label="preview"]')).toBeVisible({ timeout: 15_000 });
        await expect(btn('zoom.in')).toBeVisible();
        await page.locator('.stage').evaluate((e) => e.scrollIntoView({ block: 'center' }));
        await settle();
        const pic = await box('.stage img');
        expect.soft(meet(await box('.stage .zoom-btns'), pic), `${where} preview: zoom buttons on the picture at fit`).toBe(false);
        expect.soft(meet(await box('[data-label="preview"]'), pic), `${where} preview: label on the picture`).toBe(false);
        await btn('zoom.in').click();
        await settle();
        expect.soft(meet(await box('[data-label="preview"]'), pic), `${where} preview zoomed: label on the picture's box`).toBe(false);
        // zoomed, the picture is drawn only inside its own box: just above it (the label band) is not the picture
        const above = await page.evaluate(([x, y]) => document.elementFromPoint(x!, y!)?.tagName ?? null, [pic.x + pic.width / 2, pic.y - 6]);
        expect.soft(above, `${where} preview zoomed: the picture reaches above its box`).not.toBe('IMG');
        await btn('zoom.fit').click();
        // scale: the photo as drawn at fit, and its box (a zoomed photo fills the box)
        await page.evaluate((j) => { location.hash = `#/jobs/${j}/quote/scale`; }, job);
        await expect(page.locator('svg.scale-svg image')).toBeAttached();
        await expect(btn('zoom.in')).toBeVisible();
        await page.locator('svg.scale-svg').evaluate((e) => e.scrollIntoView({ block: 'center' }));
        await settle();
        const ph = await box('svg.scale-svg > image');
        const sv = await box('svg.scale-svg');
        expect.soft(meet(await box('.cv .zoom-btns'), ph), `${where} scale: zoom buttons on the photo at fit`).toBe(false);
        expect.soft(meet(await box('.cv > .tag'), sv), `${where} scale: label on the photo box`).toBe(false);
        await btn('zoom.in').click();
        await settle();
        expect.soft(meet(await box('.cv > .tag'), await box('svg.scale-svg')), `${where} scale zoomed: label on the photo box`).toBe(false);
        await btn('zoom.fit').click();
      }
      await page.setViewportSize(PHONE);
    });

    test('6c. T-067: on a sideways phone the preview\'s first view shows the whole picture and all three zoom buttons, clear of the bars and of each other', async () => {
      type R = { x: number; y: number; width: number; height: number };
      const meet = (a: R, b: R) => Math.min(a.x + a.width, b.x + b.width) - Math.max(a.x, b.x) > 0.5 && Math.min(a.y + a.height, b.y + b.height) - Math.max(a.y, b.y) > 0.5;
      const box = async (sel: string) => (await page.locator(sel).first().boundingBox())!;
      for (const size of [{ width: 844, height: 390 }, ...SHORT_LAND]) {
        const where = sizeName(size);
        await page.setViewportSize(size);
        await page.evaluate((x) => { location.hash = `#/jobs/${x.j}/photo/${x.p}/preview`; }, { j: job, p: photo });
        await expect(page.locator('[data-label="preview"]')).toBeVisible({ timeout: 15_000 });
        await expect(btn('zoom.in')).toBeVisible();
        await expect.poll(() => page.locator('.stage img').evaluate((e) => (e as HTMLImageElement).complete && (e as HTMLImageElement).naturalWidth > 0)).toBe(true);
        await toTop();
        await settle();
        await settle();
        const pic = await box('.stage img');
        const bars = await box('.stepper');
        console.log(`T-067 ${lang} ${where} preview: picture ${pic.x.toFixed(1)}, ${pic.y.toFixed(1)} ${pic.width.toFixed(1)} × ${pic.height.toFixed(1)}; bars end at ${(bars.y + bars.height).toFixed(1)}`);
        expect(pic.y, `${where}: the picture starts under the bars`).toBeGreaterThanOrEqual(bars.y + bars.height);
        expect(pic.y + pic.height, `${where}: the whole picture is on the first view`).toBeLessThanOrEqual(size.height);
        expect(pic.x, `${where}: the picture's start edge is on screen`).toBeGreaterThanOrEqual(0);
        expect(pic.x + pic.width, `${where}: the picture's end edge is on screen`).toBeLessThanOrEqual(size.width);
        for (const k of ['zoom.in', 'zoom.out', 'zoom.fit']) {
          const b = (await btn(k).boundingBox())!;
          expect(Math.min(b.width, b.height), `${where}: ${k} ≥ 44 px`).toBeGreaterThanOrEqual(44);
          expect(b.y, `${where}: ${k} under the bars`).toBeGreaterThanOrEqual(bars.y + bars.height);
          expect(b.y + b.height, `${where}: ${k} is on the first view`).toBeLessThanOrEqual(size.height);
          expect(b.x >= 0 && b.x + b.width <= size.width, `${where}: ${k} inside the screen's width`).toBe(true);
          expect(meet(b, pic), `${where}: ${k} on the picture`).toBe(false);
          // the button itself takes a tap there (nothing on top of it)
          const top = await page.evaluate(([x, y]) => document.elementFromPoint(x!, y!)?.closest('button')?.getAttribute('aria-label') ?? null, [b.x + b.width / 2, b.y + b.height / 2]);
          expect(top, `${where}: ${k} is the element under its own centre`).toBe(t(k));
        }
        expect(meet(await box('[data-label="preview"]'), pic), `${where}: the label on the picture`).toBe(false);
        const sideways = await page.evaluate(() => { const s = document.querySelector('.shell')!; return s.scrollWidth - s.clientWidth; });
        expect(sideways, `${where}: no sideways page scroll`).toBeLessThanOrEqual(0);
      }
      await page.setViewportSize(PHONE);
    });

    test('7. owner\'s eye shots (A10 sizes): scale and preview, at fit and zoomed', async () => {
      test.skip(!SHOTS, 'RULER_E2E_SHOTS not set');
      mkdirSync(SHOTS, { recursive: true });
      for (const size of [...SIZES, ...SHORT_LAND]) {
        await page.setViewportSize(size);
        await page.evaluate((x) => { location.hash = `#/jobs/${x.j}/photo/${x.p}/preview`; }, { j: job, p: photo });
        await expect(page.locator('[data-label="preview"]')).toBeVisible({ timeout: 15_000 });
        await toTop();
        await settle();
        await page.screenshot({ path: join(SHOTS, `preview_${sizeName(size)}_${lang}.png`), scale: 'css' });
        await btn('zoom.in').click();
        await settle();
        await page.screenshot({ path: join(SHOTS, `preview_zoom2_${sizeName(size)}_${lang}.png`), scale: 'css' });
        await btn('zoom.fit').click();
        await page.evaluate((j) => { location.hash = `#/jobs/${j}/quote/scale`; }, job);
        await expect(page.locator('svg.scale-svg image')).toBeAttached();
        await toTop();
        await settle();
        await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
        await page.screenshot({ path: join(SHOTS, `scale_${sizeName(size)}_${lang}.png`), scale: 'css' });
        await page.locator('svg.scale-svg').evaluate((e) => e.scrollIntoView({ block: 'center' }));
        await btn('zoom.in').click();
        await settle();
        await page.screenshot({ path: join(SHOTS, `scale_zoom2_${sizeName(size)}_${lang}.png`), scale: 'css' });
        await btn('zoom.fit').click();
      }
      await page.setViewportSize(PHONE);
    });
  });
}
