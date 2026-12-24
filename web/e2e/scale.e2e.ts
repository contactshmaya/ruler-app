// T-055 / T-054: the scale screen on a TOUCH phone (Android Chrome emulation: hasTouch, isMobile), Hebrew and English,
// on the local engine (fake login, fake map provider, $0, synthetic kitchen only).
//   T-055: a finger swipe that starts on the photo scrolls the page (no front picked, no point placed); a finger that
//          starts on a tile point drags the point and the page does not scroll.
//   T-054: the tile points are a thin cross with a gap in the middle (no dot), each with a ≥ 44 px touch target; a tap
//          places a point where the finger / pen is, with no offset; a drag shows the magnifier and moves the point.
//   T-060: on an inch quote, with the tile box focused (its fraction keys open), ONE tap on "Mark a tile" starts the
//          marking (the keys' room no longer goes before that tap ends); 390 × 844 and 844 × 390, HE + EN screens.
//   T-067: on an upright phone the photo comes back into view (smoothly, once) when the tile marking starts; HE + EN.
// Touches go through Chromium's own input pipeline (CDP Input.dispatchTouchEvent), so touch-action is under test.
import { randomUUID } from 'node:crypto';
import { mkdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { expect, test, type BrowserContext, type CDPSession, type Page } from '@playwright/test';
import {
  API, BASE, cspGuard, DEVICE_TZ, emailLogin, exact, firstLoginSetup, knownUser, LANGS, LOCALE, msg, openLogin,
  PHOTO, PHOTO_H, PHOTO_W, USERS, watchCsp, pinClock,
} from './helpers';

/** Owner's-eye shots (D-143): only when RULER_E2E_SHOTS names a folder; the synthetic kitchen only (rule A9). */
const SHOTS = process.env.RULER_E2E_SHOTS ?? '';
const WIDTH: Record<'he' | 'en', string> = { he: '600', en: '24' };
type Size = { width: number; height: number };
const PHONE: Size = { width: 390, height: 844 };
const LAND: Size = { width: 844, height: 390 };
// T-065: short sideways phones (375 px tall, e.g. iPhone SE / mini; 360 px tall, small Android): 5b runs there too
const SHORT_LAND: Size[] = [{ width: 667, height: 375 }, { width: 740, height: 360 }];
const SIZES: Size[] = [PHONE, LAND, { width: 768, height: 1024 }, { width: 1366, height: 1024 }];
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
      await pinClock(ctx);                    // T-062: the run's pinned clock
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

    test('3. T-054: a tap picks the front; the tile points go where the finger taps (no offset), as a cross with a ≥ 44 px target', async () => {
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
      // the marker: a cross of thin strokes with a gap in the middle, no filled dot; the touch target ≥ 44 px
      await expect(page.locator('svg.scale-svg circle.tile-pt')).toHaveCount(0);
      const cross = page.locator('svg.scale-svg [data-tile-cross]');
      await expect(cross).toHaveCount(2);
      const arms = await cross.first().evaluate((g) => [...g.querySelectorAll('line')].map((l) => ({
        w: parseFloat(getComputedStyle(l).strokeWidth), x1: +l.getAttribute('x1')!, y1: +l.getAttribute('y1')!, x2: +l.getAttribute('x2')!, y2: +l.getAttribute('y2')!,
      })));
      expect(arms.length, 'four arms, each with a dark edge and a light core').toBe(8);
      expect(Math.max(...arms.map((a) => a.w)), 'thin strokes (screen px)').toBeLessThanOrEqual(3);
      const gap = Math.min(...arms.map((a) => Math.min(Math.hypot(a.x1 - A[0], a.y1 - A[1]), Math.hypot(a.x2 - A[0], a.y2 - A[1]))));
      expect(gap * pb.k, 'a gap at the centre (screen px)').toBeGreaterThanOrEqual(3);
      for (const i of [0, 1]) {
        const h = await handle(i);
        expect(Math.min(h.r.width, h.r.height), 'touch target ≥ 44 px').toBeGreaterThanOrEqual(44);
        const want = pb.at(i ? B : A);
        expect(Math.hypot(h.c[0] - want[0], h.c[1] - want[1]), 'the target is centred on the point').toBeLessThanOrEqual(1.5);
      }
    });

    test('4. T-055 + T-054: a finger on a point drags it (magnifier shown), the page does not scroll', async () => {
      const pb = await photoBox();
      const h = await handle(0);
      const before = await scrollTop();
      const tile0 = (await savedTile())!;
      let loupe = false;
      // grab 6 px off the point's centre (inside the target): the point moves with the finger, it does not jump
      const from: [number, number] = [h.c[0] + 6, h.c[1] - 6];
      await swipe(from, [from[0] - 40, from[1] - 60], 12, async () => {
        loupe = await page.locator('[data-loupe]').isVisible();
        if (SHOTS) {
          mkdirSync(SHOTS, { recursive: true });
          await page.screenshot({ path: join(SHOTS, `scale_drag_loupe_${sizeName(PHONE)}_${lang}.png`), scale: 'css' });
          const lb = (await page.locator('[data-loupe]').boundingBox())!;
          await page.screenshot({ path: join(SHOTS, `scale_loupe_zoom_${sizeName(PHONE)}_${lang}.png`), scale: 'device', clip: lb });
        }
      });
      expect(loupe, 'the magnifier shows while dragging').toBe(true);
      await expect(page.locator('[data-loupe]')).toHaveCount(0);
      expect(Math.abs((await scrollTop()) - before), 'the page did not scroll during the drag').toBeLessThanOrEqual(1);
      await expect.poll(async () => (await savedTile())?.a[0], { timeout: 10_000 }).not.toBe(tile0.a[0]);
      const tile = (await savedTile())!;
      expect(Math.abs(tile.a[0] - (tile0.a[0] - 40 / pb.k)), 'x moved with the finger').toBeLessThanOrEqual(2 / pb.k);
      expect(Math.abs(tile.a[1] - (tile0.a[1] - 60 / pb.k)), 'y moved with the finger').toBeLessThanOrEqual(2 / pb.k);
      expect(tile.b, 'the other point stays').toEqual(tile0.b);
    });

    test('5. T-054: a pen drags a point with no offset (pointerType pen)', async () => {
      const pb = await photoBox();
      const h = await handle(1);
      const tile0 = (await savedTile())!;
      const mouse = async (type: string, x: number, y: number, buttons: number) => cdp.send('Input.dispatchMouseEvent',
        { type, x, y, button: 'left', buttons, clickCount: 1, pointerType: 'pen' } as never);
      await mouse('mousePressed', h.c[0], h.c[1], 1);
      for (let i = 1; i <= 8; i++) await mouse('mouseMoved', h.c[0] + 3 * i, h.c[1] + 2 * i, 1);
      await mouse('mouseReleased', h.c[0] + 24, h.c[1] + 16, 0);
      await expect.poll(async () => (await savedTile())?.b[0], { timeout: 10_000 }).not.toBe(tile0.b[0]);
      const tile = (await savedTile())!;
      const want = pb.img([h.c[0] + 24, h.c[1] + 16]);
      expect(Math.abs(tile.b[0] - want[0]), 'pen x, no offset').toBeLessThanOrEqual(1 / pb.k + 0.5);
      expect(Math.abs(tile.b[1] - want[1]), 'pen y, no offset').toBeLessThanOrEqual(1 / pb.k + 0.5);
    });

    test('5b. T-054 r3: the photo keeps its full size; a point on its corner shows its whole cross and target (past the photo box) and can be grabbed; labels stay off the crosses', async () => {
      const pen = async (type: string, x: number, y: number, buttons: number) => cdp.send('Input.dispatchMouseEvent',
        { type, x, y, button: 'left', buttons, clickCount: 1, pointerType: 'pen' } as never);
      /** Pen-drag point 2 past the photo's bottom-right corner: it stops on the corner (1800, 1200). */
      const toCorner = async () => {
        const pb = await photoBox();
        const h = await handle(1);
        const to = pb.at([PHOTO_W, PHOTO_H]);
        await pen('mousePressed', h.c[0], h.c[1], 1);
        for (let i = 1; i <= 6; i++) await pen('mouseMoved', h.c[0] + (to[0] + 30 - h.c[0]) * i / 6, h.c[1] + (to[1] + 30 - h.c[1]) * i / 6, 1);
        await pen('mouseReleased', to[0] + 30, to[1] + 30, 0);
        await expect.poll(async () => (await savedTile())?.b).toEqual([PHOTO_W, PHOTO_H]);
      };
      const inside = (a: { x: number; y: number; width: number; height: number }, b: { x: number; y: number; width: number; height: number }) =>
        a.x >= b.x - 0.5 && a.y >= b.y - 0.5 && a.x + a.width <= b.x + b.width + 0.5 && a.y + a.height <= b.y + b.height + 0.5;
      for (const size of [LAND, ...SHORT_LAND, PHONE]) {
        const where = sizeName(size);
        await page.setViewportSize(size);
        await page.locator('svg.scale-svg').evaluate((e) => e.scrollIntoView({ block: 'center' }));
        await settle();
        await toCorner();
        await settle();
        const svgBox = (await page.locator('svg.scale-svg').boundingBox())!;
        // the photo is not made smaller for the markers: it fills its box in the limiting direction
        const imgBox = (await page.locator('svg.scale-svg > image').boundingBox())!;
        console.log(`T-054 r3 ${lang} ${where}: photo ${imgBox.width.toFixed(1)} × ${imgBox.height.toFixed(1)} px in a ${svgBox.width.toFixed(1)} × ${svgBox.height.toFixed(1)} px box`);
        expect(Math.max(imgBox.width / svgBox.width, imgBox.height / svgBox.height), `${where}: the photo fills its box`).toBeGreaterThan(0.995);
        const crossBox = (await page.locator('svg.scale-svg [data-tile-cross="1"]').boundingBox())!;
        const h = await handle(1);
        // the corner's cross and target reach past the photo box (that is the case under test) ...
        expect(inside(crossBox, svgBox) && inside(h.r, svgBox), `${where}: the corner marker reaches past the photo box`).toBe(false);
        // ... and nothing clips them. For each marker, start AT the marker and walk up through every ancestor, the photo
        // box (the <svg>, whose default overflow is hidden) included: each one that clips its overflow cuts the
        // visible area to its own box, and so does the screen. The marker's whole box must lie in what is left.
        const clipOf = (sel: string) => page.evaluate((q) => {
          const el = document.querySelector(q)!;
          let c = { x: 0, y: 0, width: innerWidth, height: innerHeight };
          const clipped: string[] = [];
          for (let a = el.parentElement; a; a = a.parentElement) {
            const st = getComputedStyle(a);
            if (st.overflowX !== 'visible' || st.overflowY !== 'visible') {
              const r = a.getBoundingClientRect();
              clipped.push(`${a.tagName.toLowerCase()}.${String(a.getAttribute('class') ?? '').split(' ')[0]}`);
              const x0 = Math.max(c.x, r.left), y0 = Math.max(c.y, r.top), x1 = Math.min(c.x + c.width, r.right), y1 = Math.min(c.y + c.height, r.bottom);
              c = { x: x0, y: y0, width: x1 - x0, height: y1 - y0 };
            }
          }
          return { c, clipped };
        }, sel);
        const crossClip = await clipOf('svg.scale-svg [data-tile-cross="1"]');
        const targetClip = await clipOf('[data-tile-handle="1"]');
        expect.soft(inside(crossBox, crossClip.c), `${where}: the corner point's whole cross is shown (clipped by ${crossClip.clipped.join(' > ') || 'nothing'})`).toBe(true);
        expect.soft(inside(h.r, targetClip.c), `${where}: its whole 44 px target is on screen and not clipped (clipped by ${targetClip.clipped.join(' > ') || 'nothing'})`).toBe(true);
        expect(h.r.y + h.r.height, `${where}: the target is above the action bar`).toBeLessThanOrEqual(
          (await page.locator('.actionbar').boundingBox())!.y + 0.5);
        // the round target is what the finger hits at its outer edge too, toward the photo's corner (20 of its 22 px
        // radius, on the diagonal; nothing on top of it)
        const hit = await page.evaluate(([x, y]) => (document.elementFromPoint(x!, y!) as HTMLElement | null)?.dataset.tileHandle ?? null,
          [h.c[0] + 20 / Math.SQRT2, h.c[1] + 20 / Math.SQRT2]);
        expect(hit, `${where}: the target's outer corner is touchable`).toBe('1');
        // a finger on the target's outer part grabs the point; the page does not scroll
        const pb = await photoBox();
        const before = await scrollTop();
        const from: [number, number] = [h.c[0] + 15, h.c[1] + 15];
        await swipe(from, [from[0] - 30, from[1] - 20]);
        expect(Math.abs((await scrollTop()) - before), `${where}: no page scroll`).toBeLessThanOrEqual(1);
        const b = (await savedTile())!.b;
        expect(Math.abs(b[0] - (PHOTO_W - 30 / pb.k)), `${where}: grabbed, x`).toBeLessThanOrEqual(2 / pb.k);
        expect(Math.abs(b[1] - (PHOTO_H - 20 / pb.k)), `${where}: grabbed, y`).toBeLessThanOrEqual(2 / pb.k);
      }
      // labels stay off the crosses at every size (the label moves, never the point)
      await page.setViewportSize(PHONE);
      await toCorner();
      for (const size of [...SIZES, ...SHORT_LAND]) {
        await page.setViewportSize(size);
        await settle();
        const hits = await page.evaluate(() => {
          const r = (e: Element) => e.getBoundingClientRect();
          const meet = (a: DOMRect, b: DOMRect) => Math.min(a.right, b.right) - Math.max(a.left, b.left) > 0 && Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 0;
          const out: string[] = [];
          for (const x of document.querySelectorAll('svg.scale-svg [data-tile-cross]')) {
            for (const l of document.querySelectorAll('svg.scale-svg text.fr-label')) if (meet(r(x), r(l))) out.push(`cross ${(x as SVGElement).dataset.tileCross} × «${l.textContent}»`);
          }
          return out;
        });
        expect.soft(hits, `${sizeName(size)}: a label on a cross`).toEqual([]);
      }
      await page.setViewportSize(PHONE);
    });

    test('6. owner\'s eye shots (A10 sizes): the scale screen with both points, and zoomed crops of the cross', async () => {
      test.skip(!SHOTS, 'RULER_E2E_SHOTS not set');
      mkdirSync(SHOTS, { recursive: true });
      for (const size of [...SIZES, ...SHORT_LAND]) {
        await page.setViewportSize(size);
        await toTop();
        await settle();
        await page.waitForFunction(() => [...document.querySelectorAll('svg.scale-svg image')].length > 0);
        await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
        await settle();
        await page.screenshot({ path: join(SHOTS, `scale_${sizeName(size)}_${lang}.png`), scale: 'css' });
        await page.locator('svg.scale-svg').evaluate((e) => e.scrollIntoView({ block: 'center' }));
        await settle();
        await page.screenshot({ path: join(SHOTS, `scale_photo_${sizeName(size)}_${lang}.png`), scale: 'css' });
        for (const i of [0, 1]) {
          const h = await handle(i);
          await page.screenshot({ path: join(SHOTS, `scale_cross${i + 1}_zoom_${sizeName(size)}_${lang}.png`), scale: 'device',
            clip: { x: h.c[0] - 40, y: h.c[1] - 40, width: 80, height: 80 } });
        }
      }
      await page.setViewportSize(PHONE);
    });

    test('7. T-060: with the tile box focused (keyboard up), the first tap on "Mark a tile" lands; HE + EN screen, upright and sideways', async () => {
      // the tile box on this account's quote: inches on the US quote (en: the fraction keys open under it and keep their
      // room), mm on the Israeli one (he). Each account is also checked with the other screen language (the header's
      // language button), so the inch box is under test in Hebrew too.
      const other = lang === 'he' ? 'en' : 'he';
      for (const ui of [lang, other] as const) {
        const tu = (key: string, params?: Record<string, string | number>) => msg(ui, key, params);
        const ub = (key: string, params?: Record<string, string | number>) => page.getByRole('button', { name: exact(tu(key, params)) });
        if (ui !== lang) {
          await page.getByRole('button', { name: exact(msg(lang, 'lang.other')) }).click();
          await expect(page.getByRole('heading', { name: exact(tu('quote.scale.step1')) })).toBeVisible();
        }
        for (const size of [PHONE, LAND]) {
          const where = `${ui} ${sizeName(size)}`;
          await page.setViewportSize(size);
          await settle();
          // a fresh start: no tile marked, not marking
          if (await ub('quote.scale.noTiles').isEnabled()) await ub('quote.scale.noTiles').click();
          await expect(ub('quote.scale.markTile'), `${where}: "Mark a tile" is shown`).toBeVisible();
          // a finger taps the tile box: it takes the focus (the phone's keyboard opens; on an inch quote the fraction keys too)
          const box = page.locator('aside [data-scale-tile] input');
          await box.evaluate((e) => e.scrollIntoView({ block: 'center' }));
          await settle();
          // Chromium's touch pipeline eats the first tap after a fast swipe: that tap only stops the fling the swipe left,
          // even a fling that moves nothing (5b ends with a finger drag on a point, touch-action none). Then the box tap
          // gave no click and no focus (QA: 4 of 7 runs). So first a finger lift on the step's heading (no control
          // there, nothing happens if no fling is left), then the box tap is a plain tap. Probe without the app: after a
          // swipe the next tap missed in 9–24 of 30 tries, with this lift first in 0 of 120.
          const head = page.locator('aside [data-scale-step="2"] h3.step-h');
          await expect(head, `${where}: the step heading is on screen`).toBeInViewport();
          const hb = (await head.boundingBox())!;
          await page.touchscreen.tap(hb.x + Math.min(20, hb.width / 2), hb.y + hb.height / 2);
          await settle();
          const bb = (await box.boundingBox())!;
          await page.touchscreen.tap(bb.x + bb.width / 2, bb.y + bb.height / 2);
          await expect.poll(() => box.evaluate((e) => e === document.activeElement), { message: `${where}: the tile box has the focus` }).toBe(true);
          const inch = await page.locator('aside [data-scale-tile] .inch-field').count() > 0;
          if (inch) await expect(page.getByRole('group', { name: exact(tu('quote.fractions')) }), `${where}: the fraction keys are open`).toBeVisible();
          await settle();
          const shot = async (step: string) => {
            if (!SHOTS) return;
            mkdirSync(SHOTS, { recursive: true });
            await page.screenshot({ path: join(SHOTS, `tile_${step}_${sizeName(size)}_${ui}${ui === lang ? '' : `_on_${lang}_account`}.png`), scale: 'css' });
          };
          await shot('1_focused');
          // ONE tap where "Mark a tile" is on screen now, while the box still has the focus: it must start the marking
          const mb = (await ub('quote.scale.markTile').boundingBox())!;
          const at = [mb.x + mb.width / 2, mb.y + mb.height / 2] as const;
          await page.touchscreen.tap(at[0], at[1]);
          await settle();
          await expect(ub('quote.scale.tilePoints', { n: 0 }), `${where} (${inch ? 'inch' : 'mm'} box): the first tap started the marking`).toHaveAttribute('aria-pressed', 'true');
          await expect.poll(() => box.evaluate((e) => e === document.activeElement), { message: `${where}: the box lost the focus (the keyboard closes)` }).toBe(false);
          const after = (await ub('quote.scale.tilePoints', { n: 0 }).boundingBox())!;
          console.log(`T-060 ${where} (${inch ? 'inch' : 'mm'} box): tapped ${at[0].toFixed(1)}, ${at[1].toFixed(1)}; the button is now at ${after.x.toFixed(1)}, ${after.y.toFixed(1)} (${after.width.toFixed(1)} × ${after.height.toFixed(1)})`);
          await shot('2_after_one_tap');
          // stop marking again (no point placed)
          await ub('quote.scale.tilePoints', { n: 0 }).click();
          await expect(ub('quote.scale.markTile')).toBeVisible();
        }
        if (ui !== lang) {
          await page.getByRole('button', { name: exact(msg(ui, 'lang.other')) }).click();
          await expect(page.getByRole('heading', { name: exact(t('quote.scale.step1')) })).toBeVisible();
        }
      }
      await page.setViewportSize(PHONE);
    });

    test('8. T-067: on an upright phone the photo comes back into view (once) when the tile marking starts; HE + EN screen', async () => {
      const other = lang === 'he' ? 'en' : 'he';
      const vh = PHONE.height;
      const photoTop = async () => (await page.locator('svg.scale-svg').boundingBox())!;
      for (const ui of [lang, other] as const) {
        const tu = (key: string, params?: Record<string, string | number>) => msg(ui, key, params);
        const ub = (key: string, params?: Record<string, string | number>) => page.getByRole('button', { name: exact(tu(key, params)) });
        if (ui !== lang) {
          await page.getByRole('button', { name: exact(msg(lang, 'lang.other')) }).click();
          await expect(page.getByRole('heading', { name: exact(tu('quote.scale.step1')) })).toBeVisible();
        }
        const where = `${ui} ${sizeName(PHONE)}`;
        await page.setViewportSize(PHONE);
        await settle();
        if (await ub('quote.scale.noTiles').isEnabled()) await ub('quote.scale.noTiles').click();
        await expect(ub('quote.scale.markTile')).toBeVisible();
        // as the owner did: the tile box is tapped (focus; on an inch quote its fraction keys open), then "Mark a tile"
        const tileBox = page.locator('aside [data-scale-tile] input');
        await tileBox.evaluate((e) => e.scrollIntoView({ block: 'center' }));
        await settle();
        const bb = (await tileBox.boundingBox())!;
        await page.touchscreen.tap(bb.x + bb.width / 2, bb.y + bb.height / 2);
        await expect.poll(() => tileBox.evaluate((e) => e === document.activeElement)).toBe(true);
        await settle();
        const mb = (await ub('quote.scale.markTile').boundingBox())!;
        const before = await photoTop();
        expect(before.y, `${where}: before the tap the photo is (partly) off the top, so the test means something`).toBeLessThan(0);
        await page.touchscreen.tap(mb.x + mb.width / 2, mb.y + mb.height / 2);
        await expect(ub('quote.scale.tilePoints', { n: 0 }), `${where}: one tap started the marking`).toHaveAttribute('aria-pressed', 'true');
        // the photo comes back: its whole box (and so every point on it) between the screen's top and the action bar
        const barTop = async () => (await page.locator('.actionbar').first().boundingBox())!.y;
        await expect.poll(async () => { const p = await photoTop(); return p.y >= -0.5 && p.y + p.height <= (await barTop()) + 0.5; },
          { message: `${where}: the whole photo is in view once marking has started`, timeout: 5_000 }).toBe(true);
        // wait for the (smooth) scroll to end
        let last = -1;
        await expect.poll(async () => { const s = await scrollTop(); const still = Math.abs(s - last) < 0.5; last = s; return still; }, { intervals: [150] }).toBe(true);
        const p = await photoTop();
        console.log(`T-067 ${where}: photo top ${before.y.toFixed(1)} → ${p.y.toFixed(1)} (height ${p.height.toFixed(1)}, action bar at ${(await barTop()).toFixed(1)}, screen ${vh})`);
        if (SHOTS) {
          mkdirSync(SHOTS, { recursive: true });
          await page.screenshot({ path: join(SHOTS, `tile_3_photo_back_${sizeName(PHONE)}_${ui}${ui === lang ? '' : `_on_${lang}_account`}.png`), scale: 'css' });
        }
        // once: while marking, the page stays where the carpenter scrolls it (no pull back to the photo)
        const moved = await page.evaluate(() => { const s = document.querySelector('.shell')!; s.scrollTop += 150; return s.scrollTop; });
        await page.waitForTimeout(600);
        expect(Math.abs((await scrollTop()) - moved), `${where}: the page is not pulled back to the photo again`).toBeLessThanOrEqual(1);
        // a point placed on the photo (in view again by a swipe) does not scroll the page either
        await page.locator('svg.scale-svg').evaluate((e) => e.scrollIntoView({ block: 'center' }));
        await settle();
        const s0 = await scrollTop();
        const pb = await photoTop();
        await page.touchscreen.tap(pb.x + pb.width * 0.5, pb.y + pb.height * 0.85);
        await expect(ub('quote.scale.tilePoints', { n: 1 }), `${where}: the first point is placed`).toBeVisible();
        await page.waitForTimeout(400);
        expect(Math.abs((await scrollTop()) - s0), `${where}: placing a point does not scroll the page`).toBeLessThanOrEqual(1);
        // stop marking again (one point, not saved)
        await ub('quote.scale.tilePoints', { n: 1 }).click();
        await expect(ub('quote.scale.markTile')).toBeVisible();
        if (ui !== lang) {
          await page.getByRole('button', { name: exact(msg(ui, 'lang.other')) }).click();
          await expect(page.getByRole('heading', { name: exact(t('quote.scale.step1')) })).toBeVisible();
        }
      }
      await page.setViewportSize(PHONE);
    });
  });
}
