// T-055: the scale screen on a TOUCH phone (Android Chrome emulation: hasTouch, isMobile), Hebrew and English,
// on the local engine (fake login, fake map provider, $0, synthetic kitchen only). A finger swipe that starts on the
// photo scrolls the page (no front picked, no point placed); a finger that starts on a tile point drags the point and
// the page does not scroll.
// Touches go through Chromium's own input pipeline (CDP Input.dispatchTouchEvent), so touch-action is under test.
import { randomUUID } from 'node:crypto';
import { mkdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { expect, test, type BrowserContext, type CDPSession, type Page } from '@playwright/test';
import {
  API, BASE, cspGuard, DEVICE_TZ, emailLogin, exact, firstLoginSetup, knownUser, LANGS, LOCALE, msg, openLogin,
  PHOTO, PHOTO_H, PHOTO_W, USERS, watchCsp,
} from './helpers';

/** Owner's-eye shots (D-143): only when RULER_E2E_SHOTS names a folder; the synthetic kitchen only (rule A9). */
const SHOTS = process.env.RULER_E2E_SHOTS ?? '';
const WIDTH: Record<'he' | 'en', string> = { he: '600', en: '24' };
type Size = { width: number; height: number };
const PHONE: Size = { width: 390, height: 844 };
const SIZES: Size[] = [PHONE, { width: 844, height: 390 }, { width: 768, height: 1024 }, { width: 1366, height: 1024 }];
const sizeName = (s: Size) => `${s.width}x${s.height}`;

for (const lang of LANGS) {
  test.describe(`scale screen on a touch phone (${lang})`, () => {
    test.describe.configure({ mode: 'serial' });
    const user = USERS[lang].scale;
    const email = `scale-${lang}@e2e.invalid`;
    const auth = { Authorization: `Bearer fake:${user}` };
    let ctx: BrowserContext;
    let page: Page;
    let cdp: CDPSession;
    let job = '';
    let csp: string[] = [];
    const t = (key: string, params?: Record<string, string | number>) => msg(lang, key, params);
    const btn = (key: string, params?: Record<string, string | number>) => page.getByRole('button', { name: exact(t(key, params)) });
    const settle = () => page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => r(null)))));
    /** The page's own scroll: on a phone the whole shell scrolls (shell.css), on a tablet its content. */
    const scrollTop = () => page.evaluate(() => Math.max(document.querySelector('.shell')?.scrollTop ?? 0, document.querySelector('.shell .content')?.scrollTop ?? 0));
    const toTop = () => page.evaluate(() => { for (const s of ['.shell', '.shell .content']) { const e = document.querySelector(s); if (e) e.scrollTop = 0; } });
    /** A one-finger swipe through Chromium's input pipeline (touch-action and gesture scrolling apply). */
    async function swipe(from: [number, number], to: [number, number], steps = 12, mid?: () => Promise<void>) {
      await cdp.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ x: from[0], y: from[1] }] });
      for (let i = 1; i <= steps; i++) {
        const k = i / steps;
        await cdp.send('Input.dispatchTouchEvent', { type: 'touchMove', touchPoints: [{ x: from[0] + (to[0] - from[0]) * k, y: from[1] + (to[1] - from[1]) * k }] });
        await new Promise((r) => setTimeout(r, 16));
        if (i === steps - 2 && mid) await mid();
      }
      await cdp.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
      await settle();
    }
    /** The photo's box on screen and where an image point is drawn there (viewBox + xMidYMid meet, no margin). */
    async function photoBox() {
      const b = (await page.locator('svg.scale-svg').boundingBox())!;
      const k = Math.min(b.width / PHOTO_W, b.height / PHOTO_H);
      const ox = b.x + (b.width - PHOTO_W * k) / 2, oy = b.y + (b.height - PHOTO_H * k) / 2;
      return { b, k, at: (p: [number, number]): [number, number] => [ox + p[0] * k, oy + p[1] * k],
        img: (s: [number, number]): [number, number] => [(s[0] - ox) / k, (s[1] - oy) / k] };
    }
    /** The tile points as the screen holds them (image px, from the points' touch targets), or null before both are set. */
    async function savedTile() {
      const at = await page.locator('[data-tile-handle]').evaluateAll((hs) => hs.map((h) => (h as HTMLElement).dataset.at!.split(',').map(Number) as [number, number]));
      return at.length === 2 ? { a: at[0]!, b: at[1]! } : null;
    }
    /** The centre of tile point i's touch target (on screen) and its size. */
    async function handle(i: number) {
      const h = page.locator(`[data-tile-handle="${i}"]`);
      const r = (await h.boundingBox())!;
      return { c: [r.x + r.width / 2, r.y + r.height / 2] as [number, number], r };
    }
    const selected = () => page.locator('svg.scale-svg polygon.fr.on').count();

    test.beforeAll(async ({ browser }) => {
      ctx = await browser.newContext({ baseURL: BASE, locale: LOCALE[lang], timezoneId: DEVICE_TZ[lang], viewport: PHONE, hasTouch: true, isMobile: true, deviceScaleFactor: 3 });
      await watchCsp(ctx);
      page = await ctx.newPage();
      csp = cspGuard(page);
      cdp = await ctx.newCDPSession(page);
    });
    test.afterEach(() => { expect(csp, 'CSP violations').toEqual([]); });
    test.afterAll(async () => { await ctx?.close(); });

    test('1. login on a touch phone; a job with one synthetic photo and its automatic map', async () => {
      await openLogin(page, lang);
      await knownUser(page, email, user);
      await emailLogin(page, lang, email);
      await firstLoginSetup(page, lang, user);
      const r = page.request;
      const p = await r.post(`${API}/projects`, { headers: auth, data: { title: lang === 'he' ? 'מטבח קנה מידה' : 'Scale kitchen', training_consent: false } });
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
      await expect(page.locator('svg.scale-svg image')).toBeAttached();
    });

    test('2. T-055: a swipe that starts on the photo scrolls the page and changes nothing; no long task', async () => {
      await toTop();
      await settle();
      const { b } = await photoBox();
      // start on a front (the photo's middle), swipe up 260 px
      await page.evaluate(() => {
        (window as unknown as { __long: number[] }).__long = [];
        new PerformanceObserver((l) => { for (const e of l.getEntries()) (window as unknown as { __long: number[] }).__long.push(e.duration); })
          .observe({ type: 'longtask', buffered: false });
      });
      const x = b.x + b.width / 2, y = b.y + Math.min(b.height * 0.7, 500);
      const before = await scrollTop();
      await swipe([x, y], [x, y - 260]);
      await page.waitForTimeout(300);
      const after = await scrollTop();
      expect(after - before, `the page scrolled (${before} → ${after})`).toBeGreaterThan(100);
      expect(await selected(), 'a swipe picks no front').toBe(0);
      await expect(page.getByText(t('quote.scale.none'))).toBeVisible();
      // and back down: the photo area does not hold the page
      await swipe([x, y - 200], [x, y + 40]);
      await page.waitForTimeout(300);
      expect(await scrollTop(), 'scrolled back').toBeLessThan(after - 100);
      const long = await page.evaluate(() => (window as unknown as { __long: number[] }).__long);
      console.log(`T-055 ${lang}: long tasks during the swipes: ${long.length ? long.map((d) => Math.round(d)).join(', ') + ' ms' : 'none'}`);
      expect.soft(long.filter((d) => d > 200), 'no main-thread task over 200 ms during a swipe').toEqual([]);
    });

    test('3. a tap (no swipe) still picks the front; the tile points go where the finger taps, each with a ≥ 44 px target', async () => {
      await toTop();
      await settle();
      let pb = await photoBox();
      // a tap (no move) still picks a front
      const poly = page.locator('svg.scale-svg polygon[data-front]').first();
      const pr = (await poly.boundingBox())!;
      await page.touchscreen.tap(pr.x + pr.width / 2, pr.y + pr.height / 2);
      await expect.poll(selected).toBe(1);
      const width = page.locator('aside [data-scale-step="1"] .field input').first();
      await width.fill(WIDTH[lang]);
      await width.press('Tab');
      // the inch field's fraction keys (English, US quote) close on blur and move the button under a click: blur first
      await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
      await settle();
      await btn('quote.scale.markTile').click();
      await expect(btn('quote.scale.tilePoints', { n: 0 })).toHaveAttribute('aria-pressed', 'true');
      await page.locator('svg.scale-svg').evaluate((e) => e.scrollIntoView({ block: 'center' }));
      await settle();
      pb = await photoBox();
      // two taps, at known image points (the floor, under the cabinets)
      const A: [number, number] = [520, 1110], B: [number, number] = [760, 1110];
      const a = pb.at(A);
      await page.touchscreen.tap(a[0], a[1]);
      await expect(btn('quote.scale.tilePoints', { n: 1 })).toBeVisible();
      const b = pb.at(B);
      await page.touchscreen.tap(b[0], b[1]);
      await expect.poll(savedTile, { timeout: 10_000 }).not.toBeNull();
      const tile = (await savedTile())!;
      for (const [got, want] of [[tile.a, A], [tile.b, B]] as const) {
        expect(Math.abs(got[0] - want[0]), 'x where the finger tapped').toBeLessThanOrEqual(1 / pb.k + 0.5);
        expect(Math.abs(got[1] - want[1]), 'y where the finger tapped').toBeLessThanOrEqual(1 / pb.k + 0.5);
      }
      // each point's touch target ≥ 44 px, centred on the point
      for (const i of [0, 1]) {
        const h = await handle(i);
        expect(Math.min(h.r.width, h.r.height), 'touch target ≥ 44 px').toBeGreaterThanOrEqual(44);
        const want = pb.at(i ? B : A);
        expect(Math.hypot(h.c[0] - want[0], h.c[1] - want[1]), 'the target is centred on the point').toBeLessThanOrEqual(1.5);
      }
    });

    test('4. T-055: a finger on a point drags it, the page does not scroll', async () => {
      const pb = await photoBox();
      const h = await handle(0);
      const before = await scrollTop();
      const tile0 = (await savedTile())!;
      // grab 6 px off the point's centre (inside the target): the point moves with the finger, it does not jump
      const from: [number, number] = [h.c[0] + 6, h.c[1] - 6];
      await swipe(from, [from[0] - 40, from[1] - 60]);
      expect(Math.abs((await scrollTop()) - before), 'the page did not scroll during the drag').toBeLessThanOrEqual(1);
      await expect.poll(async () => (await savedTile())?.a[0], { timeout: 10_000 }).not.toBe(tile0.a[0]);
      const tile = (await savedTile())!;
      expect(Math.abs(tile.a[0] - (tile0.a[0] - 40 / pb.k)), 'x moved with the finger').toBeLessThanOrEqual(2 / pb.k);
      expect(Math.abs(tile.a[1] - (tile0.a[1] - 60 / pb.k)), 'y moved with the finger').toBeLessThanOrEqual(2 / pb.k);
      expect(tile.b, 'the other point stays').toEqual(tile0.b);
    });

  });
}
