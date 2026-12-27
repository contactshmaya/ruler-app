// T-048: the cloud app at PHONE width (Android Chrome portrait, 390 × 844 and 360 × 780), Hebrew and English, on the
// local engine (fake login, fake map + render providers, $0, synthetic kitchen only). The map editor: the photo gets
// most of the height and is seen at once, nothing lies on top of the canvas controls (the "preview" badge vs the chips),
// no label is broken one word per line, every tap target is ≥ 44 px, the page never scrolls sideways, and pinch / zoom
// stays inside the canvas (touch-action). The other screens the carpenter passes through (photos, processing, kitchen,
// preview, the quote's scale / price / estimate) must not scroll sideways at phone width. Tablet sizes (1366 × 1024,
// 1024 × 1366) are shot too, so a change for the phone can be diffed against the tablet layout before it.
import { randomUUID } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { expect, test, type BrowserContext, type Page } from '@playwright/test';
import {
  API, BASE, corners, cspGuard, DEVICE_TZ, emailLogin, exact, firstLoginSetup, fitToScreen, knownUser, LANGS, LOCALE, msg, openLogin,
  PHOTO, PIN, typePin, USERS, watchCsp, pinClock, type MapJson,
} from './helpers';

/** Owner's-eye shots (D-143): only when RULER_E2E_SHOTS names a folder; the synthetic kitchen only (rule A9). */
const SHOTS = process.env.RULER_E2E_SHOTS ?? '';
const MATERIAL: Record<'he' | 'en', string> = { he: 'לוח סינתטי', en: 'Synthetic board' };   // T-044's fixture
const RATE: Record<'he' | 'en', string> = { he: '500', en: '50' };
const WIDTH: Record<'he' | 'en', string> = { he: '600', en: '24' };
type Size = { width: number; height: number };
const PHONE: Size = { width: 390, height: 844 };
const SMALL: Size = { width: 360, height: 780 };
const TABLETS: Size[] = [{ width: 1366, height: 1024 }, { width: 1024, height: 1366 }];
// coordinator 12-23: phone LANDSCAPE too (the canvas is height-limited there)
const LAND: Size = { width: 844, height: 390 };
const LAND_SMALL: Size = { width: 780, height: 360 };
const PHONES = { he: [PHONE, SMALL, LAND, LAND_SMALL], en: [PHONE, LAND] } as const;
const SCREENS = { he: [PHONE, SMALL, LAND, LAND_SMALL], en: [PHONE, LAND] } as const;
const landscape = (s: Size) => s.width > s.height;

type Box = { x: number; y: number; width: number; height: number };
type Found = { what: string; box: Box; full: Box; text: string; lines: number; words: number };
type Layout = {
  vw: number; vh: number; scroll: { doc: number; body: number; root: number };
  sideways: string[];                  // elements past the screen's side, not inside a sideways-scrolling strip
  canvas: Box | null; canvasTouch: string | null; pageTouch: string;
  buttons: Found[]; overlays: Found[];
};

/** Everything the layout checks need, measured in the page: the visible part of each button (clipped by every
 * scrolling / hidden ancestor and the screen), its full box (the tap target), its text lines and words. */
function measure(): Layout {
  const vw = innerWidth, vh = innerHeight;
  const box = (r: { left: number; top: number; right: number; bottom: number }): Box => ({ x: r.left, y: r.top, width: Math.max(0, r.right - r.left), height: Math.max(0, r.bottom - r.top) });
  const clipped = (el: Element) => {
    let r = el.getBoundingClientRect();
    let c = { left: Math.max(r.left, 0), top: Math.max(r.top, 0), right: Math.min(r.right, vw), bottom: Math.min(r.bottom, vh) };
    for (let a = el.parentElement; a; a = a.parentElement) {
      const st = getComputedStyle(a);
      if (st.overflowX !== 'visible' || st.overflowY !== 'visible') {
        r = a.getBoundingClientRect();
        c = { left: Math.max(c.left, r.left), top: Math.max(c.top, r.top), right: Math.min(c.right, r.right), bottom: Math.min(c.bottom, r.bottom) };
      }
    }
    return box(c);
  };
  const shown = (el: Element) => {
    const st = getComputedStyle(el);
    if (st.visibility === 'hidden' || st.display === 'none') return false;
    const c = clipped(el);
    return c.width > 1 && c.height > 1;
  };
  const lines = (el: Element) => {
    const tops = new Set<number>();
    const w = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    for (let n = w.nextNode(); n; n = w.nextNode()) {
      if (!(n as Text).data.trim()) continue;
      const rg = document.createRange();
      rg.selectNodeContents(n);
      for (const q of rg.getClientRects()) if (q.width > 1 && q.height > 1) tops.add(Math.round(q.top / 4));
    }
    return tops.size;
  };
  const found = (el: Element, what: string): Found => {
    const text = ((el as HTMLElement).innerText || '').replace(/\s+/g, ' ').trim();
    return { what, box: clipped(el), full: box(el.getBoundingClientRect()), text, lines: lines(el), words: text ? text.split(' ').length : 0 };
  };
  const sideways: string[] = [];
  for (const el of document.body.querySelectorAll('*')) {
    const r = el.getBoundingClientRect();
    if (r.width === 0 || r.height === 0) continue;
    if (r.right <= vw + 1 && r.left >= -1) continue;
    let strip = false;
    for (let a = el.parentElement; a; a = a.parentElement) {
      const ox = getComputedStyle(a).overflowX;
      if (ox === 'auto' || ox === 'scroll') { strip = true; break; }
      // an sr-only label (1 px, clipped) and the canvas's own hidden helpers are no layout
    }
    const st = getComputedStyle(el);
    if (strip || (st.position === 'absolute' && r.width <= 1 && r.height <= 1)) continue;
    sideways.push(`${el.tagName.toLowerCase()}.${String((el as HTMLElement).className).slice(0, 60)} [${Math.round(r.left)}, ${Math.round(r.right)}]`);
  }
  const root = document.getElementById('root')!;
  const canvas = document.querySelector('canvas.editor-canvas');
  const btns = [...document.querySelectorAll('button, select, input:not([type=hidden]), [role=button]')].filter(shown);
  const overlays = [...document.querySelectorAll('[data-ed-overlay]')].filter(shown);
  return {
    vw, vh, scroll: { doc: document.documentElement.scrollWidth, body: document.body.scrollWidth, root: root.scrollWidth }, sideways,
    canvas: canvas ? box(canvas.getBoundingClientRect()) : null,
    canvasTouch: canvas ? getComputedStyle(canvas).touchAction : null, pageTouch: getComputedStyle(document.documentElement).touchAction,
    buttons: btns.map((b) => found(b, (b as HTMLElement).getAttribute('aria-label') || (b as HTMLElement).title || 'button')),
    overlays: overlays.map((o) => found(o, (o as HTMLElement).dataset.edOverlay ?? 'overlay')),
  };
}

const meet = (a: Box, b: Box) => Math.min(a.x + a.width, b.x + b.width) - Math.max(a.x, b.x) > 1 && Math.min(a.y + a.height, b.y + b.height) - Math.max(a.y, b.y) > 1;
const inside = (a: Box, b: Box) => a.x >= b.x - 1 && a.y >= b.y - 1 && a.x + a.width <= b.x + b.width + 1 && a.y + a.height <= b.y + b.height + 1;
const sizeName = (s: Size) => `${s.width}x${s.height}`;

for (const lang of LANGS) {
  test.describe(`phone width (${lang})`, () => {
    test.describe.configure({ mode: 'serial' });
    const user = USERS[lang].phone;
    const email = `phone-${lang}@e2e.invalid`;
    let ctx: BrowserContext;
    let page: Page;
    let job = '';
    let photo = '';
    let csp: string[] = [];
    const t = (key: string, params?: Record<string, string | number>) => msg(lang, key, params);
    const btn = (key: string, params?: Record<string, string | number>) => page.getByRole('button', { name: exact(t(key, params)) });
    const auth = { Authorization: `Bearer fake:${user}` };
    const settle = () => page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => r(null)))));
    const shot = async (name: string, size: Size) => {
      if (!SHOTS) return;
      await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
      // every image loaded first (thumbnails), so the before / after pairs compare layout, not load timing
      await page.waitForFunction(() => [...document.images].every((i) => i.complete && i.naturalWidth > 0));
      await settle();
      await page.screenshot({ path: join(SHOTS, `${name}_${sizeName(size)}_${lang}.png`) });
    };
    const noSidewaysOn = async (where: string) => {
      const l = await page.evaluate(measure);
      expect.soft(Math.max(l.scroll.doc, l.scroll.body, l.scroll.root), `${where}: the page is wider than the screen`).toBeLessThanOrEqual(l.vw);
      expect.soft(l.sideways, `${where}: past the screen's side`).toEqual([]);
      return l;
    };
    /** T-048 r2 / r3 (coordinator): on the shell screens the content (photo / preview / price …) gets ≥ 65 % of the
     * height: the visible part of the screen's body (`.content`), not the top bar, the step bar, the quote's tabs or its
     * action bar. Sideways (≤ 520 px high) already at FIRST LOAD (r3); upright once the bars have scrolled away (r2). */
    const contentShareOn = async (where: string, sideways: boolean) => {
      // on a phone the bars scroll away with the page: scroll the content to the top first (as the carpenter does)
      const share = await page.evaluate(async () => {
        const vh = innerHeight;
        const c = document.querySelector('.shell .content');
        if (!c) return { atLoad: 0, scrolled: 0 };
        const seen = () => {
          const r = c.getBoundingClientRect();
          const bar = document.querySelector('.shell .actionbar');
          const bottom = Math.min(r.bottom, vh, bar ? bar.getBoundingClientRect().top : vh);
          return Math.max(0, bottom - Math.max(r.top, 0)) / vh;
        };
        const atLoad = seen();
        c.scrollIntoView({ block: 'start' });
        await new Promise((r) => requestAnimationFrame(() => r(null)));
        const scrolled = seen();
        document.querySelector('.shell')!.scrollTop = 0;
        return { atLoad, scrolled };
      });
      if (sideways) expect.soft(share.atLoad, `${where}: content height share at first load`).toBeGreaterThanOrEqual(0.65);
      else expect.soft(share.scrolled, `${where}: content height share (at load ${share.atLoad.toFixed(2)})`).toBeGreaterThanOrEqual(0.65);
      console.log(`content share ${where}: at load ${share.atLoad.toFixed(2)}, bars scrolled away ${share.scrolled.toFixed(2)}`);
    };
    const openEditor = async () => {
      await page.evaluate(([j, p]) => { location.hash = `#/jobs/${j}/photo/${p}/map`; }, [job, photo] as const);
      await expect(page.locator('canvas.editor-canvas')).toBeAttached();   // its size is checked below
      await expect(page.getByRole('button', { name: t('tool.undo') })).toBeVisible();
      await settle();
    };
    /** The editor's phone checks (T-048 goal), each one soft so every failing check is listed. */
    const editorChecks = async (where: string, minCanvas: number, minWidth: number) => {
      const l = await noSidewaysOn(where);
      expect(l.canvas, `${where}: no canvas`).not.toBeNull();
      const c = l.canvas!;
      expect.soft(c.height / l.vh, `${where}: canvas height share (${Math.round(c.height)} of ${l.vh})`).toBeGreaterThanOrEqual(minCanvas);
      expect.soft(c.width / l.vw, `${where}: canvas width share (${Math.round(c.width)} of ${l.vw})`).toBeGreaterThanOrEqual(minWidth);
      expect.soft(c.y >= -1 && c.y + c.height <= l.vh + 1, `${where}: the canvas is seen whole`).toBe(true);
      expect.soft(l.canvasTouch, `${where}: pinch / zoom stays in the canvas`).toBe('none');
      // the top bar, the tool strip / column and the view bar are on the screen too (nothing pushed off its edge)
      for (const name of [t('rail.title')]) {
        const r = (await page.getByRole('navigation', { name }).boundingBox())!;
        expect.soft(r.y >= -1 && r.y + r.height <= l.vh + 1 && r.x >= -1 && r.x + r.width <= l.vw + 1, `${where}: the tools are on the screen`).toBe(true);
      }
      for (const sel of ['header', 'footer']) {
        const r = (await page.locator(sel).first().boundingBox())!;
        expect.soft(r.y >= -1 && r.y + r.height <= l.vh + 1, `${where}: the ${sel} is on the screen`).toBe(true);
      }
      expect.soft(l.pageTouch, `${where}: the page itself never zooms`).toBe('pan-x pan-y');
      const small = l.buttons.filter((b) => Math.min(b.full.width, b.full.height) < 44).map((b) => `${b.what} ${Math.round(b.full.width)}×${Math.round(b.full.height)}`);
      expect.soft(small, `${where}: targets under 44 px`).toEqual([]);
      const broken = [...l.buttons, ...l.overlays].filter((b) => b.words >= 2 && b.lines >= b.words).map((b) => `${b.text} (${b.lines} lines)`);
      expect.soft(broken, `${where}: one word per line`).toEqual([]);
      const all = [...l.overlays, ...l.buttons];
      const hits: string[] = [];
      for (let i = 0; i < all.length; i++) {
        for (let k = i + 1; k < all.length; k++) {
          const a = all[i]!, b = all[k]!;
          if (inside(a.box, b.box) || inside(b.box, a.box)) continue;      // nested (a swatch's own ring)
          if (meet(a.box, b.box)) hits.push(`«${a.text || a.what}» × «${b.text || b.what}»`);
        }
      }
      expect.soft(hits, `${where}: overlapping controls`).toEqual([]);
      // the "preview, not measured" badge: on the canvas, clear of every button
      const badge = l.overlays.find((o) => o.what === 'badge');
      expect.soft(badge, `${where}: the preview badge is shown`).toBeTruthy();
      if (badge) {
        expect.soft(inside(badge.box, c), `${where}: the badge sits on the canvas`).toBe(true);
        expect.soft(l.buttons.filter((b) => meet(badge.box, b.box)).map((b) => b.text || b.what), `${where}: the badge covers`).toEqual([]);
      }
      return l;
    };

    test.beforeAll(async ({ browser }) => {
      ctx = await browser.newContext({ baseURL: BASE, locale: LOCALE[lang], timezoneId: DEVICE_TZ[lang], viewport: PHONE, hasTouch: true, isMobile: true });
      await watchCsp(ctx);
      await pinClock(ctx);                    // T-062: the run's pinned clock
      page = await ctx.newPage();
      csp = cspGuard(page);
    });
    test.afterEach(() => { expect(csp, 'CSP violations').toEqual([]); });
    test.afterAll(async () => { await ctx?.close(); });

    test('1. login at phone width; a material; a job with one synthetic photo and its automatic map', async () => {
      await openLogin(page, lang);
      await knownUser(page, email, user);
      await emailLogin(page, lang, email);
      await firstLoginSetup(page, lang, user);
      await noSidewaysOn('jobs');
      await shot('jobs', PHONE);
      // the pricing settings at tablet size (their "saved" chip is hidden on a phone, by design)
      await page.setViewportSize(TABLETS[0]!);
      await btn('quote.settings.open').click();
      await typePin(page, PIN);
      await expect(page.getByRole('heading', { level: 1, name: exact(t('quote.settings.title')) })).toBeVisible();
      await btn('quote.setup.all').click();      // T-123: new settings open as steps; this test fills the full form
      await page.getByRole('textbox', { name: exact(t('quote.settings.materialName', { n: 1 })) }).fill(MATERIAL[lang]);
      const unit = t(`quote.settings.perUnit.${lang === 'he' ? 'm2' : 'ft2'}`);
      await page.getByRole('textbox', { name: exact(t('quote.settings.rate', { unit, n: 1 })) }).fill(RATE[lang]);
      await expect(page.locator('[data-save="saved"]')).toBeVisible();
      await page.setViewportSize(PHONE);
      const r = page.request;
      const p = await r.post(`${API}/projects`, { headers: auth, data: { title: lang === 'he' ? 'מטבח טלפון' : 'Phone kitchen', training_consent: false } });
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
    });

    test('2. the other screens at phone width (upright and sideways): photos, processing, kitchen, preview, scale, price, estimate', async () => {
      const go = async (hash: string) => { await page.evaluate((h) => { location.hash = h; }, hash); };
      // the tablet sizes only for the before / after shots (T-048 r2: tablet unchanged)
      for (const size of [...SCREENS[lang], ...TABLETS]) {
        await page.setViewportSize(size);
        const n = sizeName(size);
        const phone = !TABLETS.includes(size);
        const noSideways = async (w: string) => { if (phone) await noSidewaysOn(w); };
        const contentShare = async (w: string) => { if (phone) await contentShareOn(w, landscape(size)); };
        await go(`#/jobs/${job}/photos`);
        await expect(page.locator('[data-photo-howto]')).toBeVisible();
        await noSideways(`photos ${n}`); await contentShare(`photos ${n}`); await shot('photos', size);
        await go(`#/jobs/${job}/processing`);
        await expect(page.getByRole('navigation', { name: t('shell.steps.title') })).toBeVisible();
        await settle(); await noSideways(`processing ${n}`); await contentShare(`processing ${n}`); await shot('processing', size);
        await go(`#/jobs/${job}/kitchen`);
        await expect(page.getByRole('heading', { level: 2, name: exact(t('shell.kitchen.heading')) })).toBeVisible();
        await settle(); await noSideways(`kitchen ${n}`); await contentShare(`kitchen ${n}`); await shot('kitchen', size);
        await go(`#/jobs/${job}/photo/${photo}/preview`);
        const make = btn('shell.preview.make');
        await expect(make).toBeVisible();
        if (size === SCREENS[lang][0]) await make.click();
        await expect(page.locator('[data-label="preview"]')).toBeVisible({ timeout: 30_000 });
        await settle(); await noSideways(`preview ${n}`); await contentShare(`preview ${n}`); await shot('preview', size);
        await go(`#/jobs/${job}/quote/scale`);
        await expect(page.getByRole('heading', { name: exact(t('quote.scale.step1')) })).toBeVisible();
        await settle(); await noSideways(`scale ${n}`); await contentShare(`scale ${n}`); await shot('scale', size);
        if (size === SCREENS[lang][0]) {
          await page.locator('svg.scale-svg polygon[data-front]').first().click({ force: true });
          const width = page.locator('aside [data-scale-step="1"] .field input').first();
          await width.fill(WIDTH[lang]);
          await width.press('Tab');
          await btn('quote.scale.next').click();
          await expect(page).toHaveURL(new RegExp(`#/jobs/${job}/quote/price$`));
          await typePin(page, PIN);
        } else {
          await go(`#/jobs/${job}/quote/price`);
          const pad = page.getByRole('group', { name: t('quote.gate.pad') });
          await expect(pad.or(btn('quote.price.showCustomer'))).toBeVisible();
          if (await pad.isVisible()) await typePin(page, PIN);
        }
        await expect(btn('quote.price.showCustomer')).toBeVisible();
        await settle(); await noSideways(`price ${n}`); await contentShare(`price ${n}`); await shot('price', size);
        await btn('quote.price.showCustomer').click();
        await expect(page).toHaveURL(new RegExp(`#/jobs/${job}/quote/estimate$`));
        await settle(); await noSideways(`estimate ${n}`); await contentShare(`estimate ${n}`); await shot('estimate', size);
      }
    });

    test('3. tablet sizes: the editor as before (shots for the before / after diff)', async () => {
      for (const size of TABLETS) {
        await page.setViewportSize(size);
        await openEditor();
        await expect(page.getByRole('button', { name: exact(t('rail.more')) })).toBeHidden();
        await expect(btn('help.button')).toBeVisible();
        await shot('editor', size);
        const l = await page.evaluate(measure);
        expect.soft(Math.max(l.scroll.doc, l.scroll.body, l.scroll.root)).toBeLessThanOrEqual(l.vw);
      }
      await page.setViewportSize(PHONE);
    });
    test('4. the map editor at phone width: photo first and whole, nothing on top of the controls, ≥ 44 px, no sideways scroll', async () => {
      // every size's plain shot first (the before / after pair), then the checks
      for (const size of PHONES[lang]) {
        await page.setViewportSize(size);
        await openEditor();
        await shot('editor', size);
      }
      for (const size of PHONES[lang]) {
        await page.setViewportSize(size);
        await openEditor();
        const where = `editor ${sizeName(size)}`;
        // Vera r3: the title is never hidden on a phone, a long one ends in …
        await expect(page.locator('header > span.font-semibold').first(), `${where}: the title`).toBeVisible();
        // portrait: the photo spans the width (tools under it); landscape: the tools in a side column
        await editorChecks(where, 0.5, landscape(size) ? 0.75 : 0.9);
        // the "more" menu (language, help, feedback) on the phone: opens over the photo, closes on a tap outside
        const more = page.getByRole('button', { name: exact(t('rail.more')) });
        await expect(more).toBeVisible();
        await more.click();
        await expect(btn('help.button')).toBeVisible();
        await expect(btn('feedback.button')).toBeVisible();
        await shot('editor_more', size);
        await page.keyboard.press('Escape');
        await expect(btn('help.button')).toBeHidden();
        // the feedback box (from the menu) fits the screen with a margin, also at 360 px (it was 384 px wide, squeezed edge to edge)
        await more.click();
        await btn('feedback.button').click();
        const fb = (await page.locator('textarea').locator('..').boundingBox())!;
        expect.soft(fb.x >= 4 && fb.x + fb.width <= size.width - 4, `${where}: the feedback box fits with a margin (${Math.round(fb.x)}…${Math.round(fb.x + fb.width)})`).toBe(true);
        await shot('editor_feedback', size);
        await btn('feedback.cancel').click();
        // a tap on a front: its details open under the photo; the photo stays seen whole
        const m = ((await (await page.request.get(`${API}/photos/${photo}/map`, { headers: auth })).json()) as { map: MapJson }).map;
        const f = m.fronts[0]!;
        const cs = corners(m, f.id);
        const mid: [number, number] = [cs.reduce((s, q) => s + q[0], 0) / cs.length, cs.reduce((s, q) => s + q[1], 0) / cs.length];
        const box = (await page.locator('canvas.editor-canvas').boundingBox())!;
        const at = fitToScreen(box, mid);
        await page.mouse.click(at[0], at[1]);
        await expect(page.getByRole('button', { name: t('front.deselect') })).toBeVisible();
        await settle();
        await shot('editor_front', size);
        await editorChecks(`${where} + front`, landscape(size) ? 0.5 : 0.4, landscape(size) ? 0.45 : 0.9);
        await page.getByRole('button', { name: t('front.deselect') }).click();
        // the details sheet stays where the carpenter left it; close it from the tool strip
        const details = page.getByRole('button', { name: exact(t('rail.details')) });
        if ((await details.getAttribute('aria-pressed')) === 'true') await details.click();
      }
    });


    // Vera (T-048 r3): only real phones get the phone layouts. iPad mini upright, a 7" tablet upright, a 7" tablet
    // sideways in Chrome and a 700 × 600 window (sideways, < 768 wide, > 520 high: no gap between the rules) keep the
    // tablet layout of the editor and of the shell screens, cleanly (no sideways scroll).
    // T-050: every upright tablet under 1024 px (a 7" tablet, iPad mini, 700 × 1000, iPad 768 × 1024, 834 × 1194) keeps
    // the tablet's tool column, with the details panel under the photo instead of beside it, so the photo gets the width
    // (it was ~220–400 px next to the panel); the top bar stays two rows (owner's eye F1). Old layout at 768 × 1024: canvas
    // 400 px wide (52 %) and the panel beside it from the top – both checks below fail there.
    test('5. tablet-like sizes keep the tablet layout: 744×1133, 600×960, 700×1000, 768×1024, 834×1194, 1024×500, 700×600', async () => {
      const go = async (hash: string) => { await page.evaluate((h) => { location.hash = h; }, hash); };
      for (const size of [{ width: 744, height: 1133 }, { width: 600, height: 960 }, { width: 700, height: 1000 }, { width: 768, height: 1024 },
        { width: 834, height: 1194 }, { width: 1024, height: 500 }, { width: 700, height: 600 }]) {
        const where = sizeName(size);
        await page.setViewportSize(size);
        await openEditor();
        await expect(page.getByRole('button', { name: exact(t('rail.more')) }), where).toBeHidden();
        await expect(btn('help.button'), where).toBeVisible();
        await expect(page.getByRole('button', { name: exact(t('rail.details')) }), where).toBeHidden();
        const rail = (await page.getByRole('navigation', { name: t('rail.title') }).boundingBox())!;
        expect(rail.height, `${where}: the tool rail is the tablet's side column`).toBeGreaterThan(rail.width);
        await shot('editor', size);
        const l = await page.evaluate(measure);
        expect.soft(Math.max(l.scroll.doc, l.scroll.body, l.scroll.root), `${where}: editor wider than the screen`).toBeLessThanOrEqual(l.vw);
        expect.soft(l.canvas!.width, `${where}: the canvas is seen`).toBeGreaterThan(100);
        console.log(`tablet layout ${where}: canvas ${Math.round(l.canvas!.width)}×${Math.round(l.canvas!.height)}`);
        const aside = (await page.locator('aside').first().boundingBox())!;
        if (size.width < 1024 && size.height > size.width) {
          // upright tablet under 1024 px: the photo spans the width beside the tool column, the details sit under it
          expect.soft(l.canvas!.width / l.vw, `${where}: canvas width share`).toBeGreaterThanOrEqual(0.8);
          expect.soft(l.canvas!.height / l.vh, `${where}: canvas height share`).toBeGreaterThanOrEqual(0.4);
          expect.soft(aside.y, `${where}: the details are under the photo`).toBeGreaterThanOrEqual(l.canvas!.y + l.canvas!.height - 1);
          expect.soft(aside.y + aside.height, `${where}: the details end on the screen`).toBeLessThanOrEqual(l.vh + 1);
          expect.soft(aside.width / l.vw, `${where}: the details panel width share`).toBeGreaterThanOrEqual(0.8);
          // F1: the top bar's buttons sit on at most two rows (a third row held only "Preview" at 600 / 700)
          const rows = await page.locator('header').first().evaluate((h) => new Set([...h.querySelectorAll('button, select')]
            .filter((b) => (b as HTMLElement).offsetParent !== null && getComputedStyle(b).display !== 'none' && b.getBoundingClientRect().height > 1)
            .map((b) => Math.round(b.getBoundingClientRect().top / 8))).size);
          expect.soft(rows, `${where}: top bar rows`).toBeLessThanOrEqual(2);
        } else {
          expect.soft(aside.height, `${where}: the details are the side panel`).toBeGreaterThan(aside.width);
        }
        await go(`#/jobs/${job}/quote/price`);
        const pad = page.getByRole('group', { name: t('quote.gate.pad') });
        await expect(pad.or(btn('quote.price.showCustomer'))).toBeVisible();
        if (await pad.isVisible()) await typePin(page, PIN);
        await expect(btn('quote.price.showCustomer')).toBeVisible();
        await expect(page.getByRole('navigation', { name: t('shell.steps.title') }), `${where}: the 5-step bar is shown`).toBeVisible();
        await settle();
        await shot('price', size);
        const p = await page.evaluate(measure);
        expect.soft(Math.max(p.scroll.doc, p.scroll.body, p.scroll.root), `${where}: price wider than the screen`).toBeLessThanOrEqual(p.vw);
        expect.soft(p.sideways, `${where}: price past the screen's side`).toEqual([]);
      }
      await page.setViewportSize(PHONE);
    });

    // T-135 (owner's eye on T-132 B): on a 375 / 390 phone the view bar under the photo (whole photo, the zoom row,
    // "Snap to photo", "Move whole row", …) ran off the screen's edge: the last chips were cut in half under the fade.
    // Every control of the view bar and the top bar (and, on a phone, of its open menu, where the bar's switches went) is
    // now seen WHOLE (its box is not cut by the screen, a scrolling strip or the fade), ≥ 44 px, and no two overlap –
    // phone 375 / 390 and the tablets. The tool strip keeps its sideways scroll (ten tools cannot sit in one row at 390 px,
    // and a second row would take the photo's height, test 4).
    // r2 (owner's eye FIX): on a phone the two drag modes stay in the view bar, icon only, 44 px+, yellow when on, the name
    // on a long press; the bar is one row; the tool strip shows a clear part of its 5th tile and a chevron that scrolls it.
    test('6. T-135: every editor control seen whole, ≥ 44 px, none overlapping (375, 390, tablets), with and without a front', async () => {
      const m = ((await (await page.request.get(`${API}/photos/${photo}/map`, { headers: auth })).json()) as { map: MapJson }).map;
      const cs = corners(m, m.fronts[0]!.id);
      const mid: [number, number] = [cs.reduce((s, q) => s + q[0], 0) / cs.length, cs.reduce((s, q) => s + q[1], 0) / cs.length];
      for (const size of [{ width: 375, height: 812 }, PHONE, ...TABLETS]) {
        await page.setViewportSize(size);
        await openEditor();
        const phone = size.width < 600;
        for (const [picked, menu] of [[false, false], [true, false], ...(phone ? [[false, true]] : [])] as [boolean, boolean][]) {
          const where = `editor ${sizeName(size)}${picked ? ' + front' : ''}${menu ? ' + menu' : ''}`;
          if (picked) {
            const box = (await page.locator('canvas.editor-canvas').boundingBox())!;
            const at = fitToScreen(box, mid);
            await page.mouse.click(at[0], at[1]);
            await expect(page.getByRole('button', { name: t('front.deselect') })).toBeVisible();
            await settle();
          }
          const more = page.getByRole('button', { name: exact(t('rail.more')) });
          const head = page.locator('header').first();
          const inHead = (key: string) => head.getByRole('button', { name: exact(t(key)) });
          if (menu) { await more.click(); for (const k of ['opt.snap', 'opt.rowMode', 'opt.precise', 'opt.preview']) await expect(inHead(k)).toBeVisible(); await settle(); }
          await shot(`editor_bar${picked ? '_front' : ''}${menu ? '_menu' : ''}`, size);
          const bars = await page.evaluate(() => {
            const vw = innerWidth, vh = innerHeight;
            const out: { what: string; full: { x: number; y: number; w: number; h: number }; cut: string }[] = [];
            const zones = ['header', 'footer'].map((s) => document.querySelector(s)).filter((z): z is Element => !!z);
            for (const z of zones) {
              for (const el of z.querySelectorAll('button, select, input:not([type=hidden]), [role=button]')) {
                const st = getComputedStyle(el);
                if (st.display === 'none' || st.visibility === 'hidden' || (el as HTMLElement).offsetParent === null) continue;
                const r = el.getBoundingClientRect();
                if (r.width < 1 || r.height < 1) continue;
                const cut: string[] = [];
                if (r.left < -1 || r.top < -1 || r.right > vw + 1 || r.bottom > vh + 1) cut.push('screen');
                for (let a = el.parentElement; a; a = a.parentElement) {
                  const as = getComputedStyle(a);
                  if (as.overflowX !== 'visible' || as.overflowY !== 'visible') {
                    const q = a.getBoundingClientRect();
                    if (r.left < q.left - 1 || r.top < q.top - 1 || r.right > q.right + 1 || r.bottom > q.bottom + 1) cut.push(`strip ${a.tagName.toLowerCase()}`);
                  }
                  // a fade mask over the strip's last 24 px: the control must end before it
                  if (as.maskImage && as.maskImage !== 'none') {
                    const q = a.getBoundingClientRect();
                    const rtl = getComputedStyle(a).direction === 'rtl';
                    const vertical = as.maskImage.includes('to bottom');
                    const under = vertical ? r.bottom > q.bottom - 24 + 1 : rtl ? r.left < q.left + 24 - 1 : r.right > q.right - 24 + 1;
                    if (under) cut.push(`fade ${a.tagName.toLowerCase()}`);
                  }
                }
                const text = ((el as HTMLElement).innerText || '').replace(/\s+/g, ' ').trim();
                out.push({ what: text || el.getAttribute('aria-label') || el.tagName, full: { x: r.left, y: r.top, w: r.width, h: r.height }, cut: cut.join(', ') });
              }
            }
            return out;
          });
          expect.soft(bars.length, `${where}: controls found`).toBeGreaterThan(5);
          expect.soft(bars.filter((b) => b.cut).map((b) => `«${b.what}» cut by ${b.cut}`), `${where}: controls not seen whole`).toEqual([]);
          expect.soft(bars.filter((b) => Math.min(b.full.w, b.full.h) < 44).map((b) => `«${b.what}» ${Math.round(b.full.w)}×${Math.round(b.full.h)}`),
            `${where}: targets under 44 px`).toEqual([]);
          const hits: string[] = [];
          for (let i = 0; i < bars.length; i++) {
            for (let k = i + 1; k < bars.length; k++) {
              const a = bars[i]!.full, b = bars[k]!.full;
              const box = (q: typeof a) => ({ x: q.x, y: q.y, width: q.w, height: q.h });
              if (meet(box(a), box(b))) hits.push(`«${bars[i]!.what}» × «${bars[k]!.what}»`);
            }
          }
          expect.soft(hits, `${where}: overlapping controls`).toEqual([]);
          if (phone && !menu) {
            const bar = page.locator('footer').first();
            const tops = await bar.evaluate((b) => [...b.querySelectorAll('button')].filter((x) => x.getBoundingClientRect().height > 1)
              .map((x) => Math.round(x.getBoundingClientRect().top)));
            expect.soft(Math.max(...tops) - Math.min(...tops), `${where}: the view bar is one row`).toBeLessThanOrEqual(4);
            for (const key of ['opt.snap', 'opt.rowMode']) {
              const b = bar.getByRole('button', { name: exact(t(key)) });
              await expect.soft(b, `${where}: ${key} in the view bar`).toBeVisible();
              const r = (await b.boundingBox())!;
              expect.soft(Math.min(r.width, r.height), `${where}: ${key} size`).toBeGreaterThanOrEqual(44);
              expect.soft(r.width, `${where}: ${key} icon only`).toBeLessThanOrEqual(48);
              // on = the app's yellow; a tap flips it and the colour follows; a second tap puts it back
              const look = async () => ({ on: (await b.getAttribute('aria-pressed')) === 'true', bg: await b.evaluate((x) => getComputedStyle(x).backgroundColor) });
              const a0 = await look();
              await b.click();
              const a1 = await look();
              expect.soft(a1.on, `${where}: ${key} toggles`).toBe(!a0.on);
              expect.soft(a1.bg, `${where}: ${key} on / off look differ`).not.toBe(a0.bg);
              const yellow = a0.on ? a0.bg : a1.bg;
              const [rr, gg, bb] = (yellow.match(/[\d.]+/g) ?? []).map(Number);
              if (yellow.startsWith('rgb')) expect.soft(rr! > 200 && gg! > 150 && bb! < 100, `${where}: ${key} on is yellow (${yellow})`).toBe(true);
              else expect.soft(yellow, `${where}: ${key} on colour`).toMatch(/oklch|rgb|color/);
              await b.click();
              expect.soft((await look()).on, `${where}: ${key} back as it was`).toBe(a0.on);
              // a long press shows the name and does not flip the mode
              const before = (await look()).on;
              await page.mouse.move(r.x + r.width / 2, r.y + r.height / 2);
              await page.mouse.down();
              await expect.soft(bar.getByRole('tooltip').filter({ hasText: t(key) }), `${where}: ${key} name on a long press`).toBeVisible();
              await page.mouse.up();
              expect.soft((await look()).on, `${where}: ${key} a long press does not toggle`).toBe(before);
              await expect(bar.getByRole('tooltip')).toBeHidden({ timeout: 5_000 });
            }
            // r3 (owner's eye): a shot with both modes OFF (grey, not yellow), then both back as they were
            if (!picked) {
              const modes = ['opt.snap', 'opt.rowMode'].map((k) => bar.getByRole('button', { name: exact(t(k)) }));
              const was = await Promise.all(modes.map(async (b) => (await b.getAttribute('aria-pressed')) === 'true'));
              for (const [i, b] of modes.entries()) if (was[i]) await b.click();
              for (const b of modes) await expect(b).toHaveAttribute('aria-pressed', 'false');
              await settle();
              await shot('editor_bar_off', size);
              for (const [i, b] of modes.entries()) if (was[i]) await b.click();
            }
            // the tool strip: it overflows, its first cut tile shows a clear part (30–80 %), the chevron is seen and scrolls it
            const strip = page.locator('[data-rail-strip]');
            // from the strip's start, the scroll at rest (a smooth scroll of an earlier pass may still run)
            const still = async () => { let a = -1; for (;;) { const b = await strip.evaluate((el) => el.scrollLeft); if (b === a) return; a = b; await page.waitForTimeout(150); } };
            await still();
            await strip.evaluate((el) => { el.scrollLeft = 0; });
            await settle();
            const s0 = await strip.evaluate((el) => {
              const q = el.getBoundingClientRect();
              const part = [...el.querySelectorAll('button')].map((b) => b.getBoundingClientRect())
                .map((r) => (Math.min(r.right, q.right) - Math.max(r.left, q.left)) / r.width).find((v) => v < 0.99);
              return { over: el.scrollWidth > el.clientWidth + 1, x: el.scrollLeft, part: part ?? 1 };
            });
            expect.soft(s0.over, `${where}: the tool strip overflows here`).toBe(true);
            expect.soft(s0.part, `${where}: the cut tile's seen part`).toBeGreaterThanOrEqual(0.3);
            expect.soft(s0.part, `${where}: the cut tile's seen part`).toBeLessThanOrEqual(0.8);
            const chev = page.locator('[data-rail-more]');
            await expect.soft(chev, `${where}: the strip's chevron`).toBeVisible();
            const cr = (await chev.boundingBox())!;
            expect.soft(Math.min(cr.width, cr.height), `${where}: chevron size`).toBeGreaterThanOrEqual(44);
            await chev.click();
            await expect.poll(() => strip.evaluate((el) => Math.abs(el.scrollLeft)), { message: `${where}: the chevron scrolls the strip` }).toBeGreaterThan(Math.abs(s0.x) + 20);
            await still();
            await strip.evaluate((el) => { el.scrollLeft = 0; });
          }
          if (menu) { await page.keyboard.press('Escape'); await expect(inHead('opt.snap')).toBeHidden(); }
          if (picked) {
            await page.getByRole('button', { name: t('front.deselect') }).click();
            const details = page.getByRole('button', { name: exact(t('rail.details')) });
            if (await details.isVisible() && (await details.getAttribute('aria-pressed')) === 'true') await details.click();
          }
        }
      }
      await page.setViewportSize(PHONE);
    });
  });
}
