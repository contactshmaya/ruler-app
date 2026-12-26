// T-058 (D-43): the straight-on line on the photos screen, in a real browser (Chromium), Hebrew and English, on the local
// engine (fake login, $0, the synthetic kitchen only). One quiet line above the photo grid: not there with 0 photos (the
// first photo is the whole wall), there from 1 photo on (the close-ups), gone again when the job is full (8) or closed.
// It never blocks: a photo is still taken after it shows. The icon is the text's grey, not the primary blue (owner's eye).
// Shots at 390×844, 844×390, 768×1024, 1366×1024 only when RULER_E2E_SHOTS names a folder (D-143, rule A9).
import { randomUUID } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { expect, test, type BrowserContext, type Page } from '@playwright/test';
import {
  API, BASE, cspGuard, DEVICE_TZ, emailLogin, firstLoginSetup, knownUser, LANGS, LOCALE, msg, openLogin, PHOTO, USERS, watchCsp, pinClock,
} from './helpers';

const SHOTS = process.env.RULER_E2E_SHOTS ?? '';
const SIZES = [{ width: 390, height: 844 }, { width: 844, height: 390 }, { width: 768, height: 1024 }, { width: 1366, height: 1024 }];

for (const lang of LANGS) {
  test.describe(`straight-on photo hint (${lang})`, () => {
    test.describe.configure({ mode: 'serial' });
    const user = USERS[lang].hint;
    const email = `hint-${lang}@e2e.invalid`;
    let ctx: BrowserContext;
    let page: Page;
    let job = '';
    let csp: string[] = [];
    const t = (key: string, params?: Record<string, string | number>) => msg(lang, key, params);
    const auth = { Authorization: `Bearer fake:${user}` };
    const hint = () => page.locator('[data-shot-hint]');
    const privacy = () => page.locator('[data-privacy-hint]');           // T-117 (D-270): put personal items away
    const tiles = () => page.locator('.photos .ph img');
    const open = async (n: number) => {
      await page.evaluate(() => { location.hash = '#/jobs'; });
      await page.evaluate((j) => { location.hash = `#/jobs/${j}/photos`; }, job);
      await expect(tiles()).toHaveCount(n);
    };
    const upload = async (n: number) => {
      const bytes = readFileSync(PHOTO);
      for (let i = 0; i < n; i++) {
        const u = await page.request.post(`${API}/projects/${job}/photos?request_id=${randomUUID()}&allow_small=false`,
          { headers: { ...auth, 'Content-Type': 'image/jpeg' }, data: bytes });
        expect(u.status()).toBeLessThan(300);
      }
    };
    const shot = async (name: string, size: { width: number; height: number }) => {
      if (!SHOTS) return;
      await page.waitForFunction(() => [...document.images].every((i) => i.complete && i.naturalWidth > 0));
      await page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => r(null)))));
      await page.screenshot({ path: join(SHOTS, `${name}_${size.width}x${size.height}_${lang}.png`) });
    };
    /** The line as laid out: its box, the grid's box, its text lines, its icon's and text's colours. */
    const layout = () => hint().evaluate((el) => {
      const r = el.getBoundingClientRect();
      const grid = document.querySelector('.photos')!.getBoundingClientRect();
      const text = [...el.childNodes].find((n) => n.nodeType === Node.TEXT_NODE)!;
      const range = document.createRange();
      range.selectNodeContents(text);
      const tops = new Set([...range.getClientRects()].map((x) => Math.round(x.top)));
      const svg = el.querySelector('svg')!;
      return { top: r.top, bottom: r.bottom, left: r.left, right: r.right, gridTop: grid.top, vw: document.documentElement.clientWidth,
        lines: tops.size, icon: getComputedStyle(svg).color, color: getComputedStyle(el).color, size: getComputedStyle(el).fontSize,
        iconW: svg.getBoundingClientRect().width, next: el.nextElementSibling?.className ?? '' };
    });

    test.beforeAll(async ({ browser }) => {
      ctx = await browser.newContext({ baseURL: BASE, locale: LOCALE[lang], timezoneId: DEVICE_TZ[lang], viewport: { width: 1366, height: 1024 } });
      await watchCsp(ctx);
      await pinClock(ctx);                    // T-062: the run's pinned clock
      page = await ctx.newPage();
      csp = cspGuard(page);
    });
    test.afterEach(() => { expect(csp, 'CSP violations').toEqual([]); });
    test.afterAll(async () => { await ctx?.close(); });

    test('1. a new job with 0 photos: no hint (the first photo is the whole wall)', async () => {
      await openLogin(page, lang);
      await knownUser(page, email, user);
      await emailLogin(page, lang, email);
      await firstLoginSetup(page, lang, user);
      const p = await page.request.post(`${API}/projects`, { headers: auth, data: { title: lang === 'he' ? 'מטבח סינתטי' : 'Synthetic kitchen', training_consent: false } });
      expect(p.status()).toBeLessThan(300);
      job = ((await p.json()) as { project_id: string }).project_id;
      await open(0);
      await expect(page.locator('.photos .ph.add')).toBeVisible();
      await expect(hint()).toHaveCount(0);
      // T-117 (D-270): the personal-items line is there from the start (before the first photo), a note, no button
      await expect(privacy()).toBeVisible();
      await expect(privacy()).toHaveText(t('shell.photos.privacyHint'));
      await expect(privacy()).toHaveAttribute('role', 'note');
      await expect(privacy().getByRole('button')).toHaveCount(0);
      await shot('photos_privacy', { width: 1366, height: 1024 });
      await page.setViewportSize(SIZES[0]!);
      await expect(hint()).toHaveCount(0);
      await expect(privacy()).toBeVisible();
      const r = await privacy().evaluate((el) => { const b = el.getBoundingClientRect(); return { left: b.left, right: b.right, vw: document.documentElement.clientWidth }; });
      expect(r.left).toBeGreaterThanOrEqual(0);
      expect(r.right).toBeLessThanOrEqual(r.vw);
      await shot('photos_0', SIZES[0]!);
      await shot('photos_privacy', SIZES[0]!);
      await page.setViewportSize({ width: 1366, height: 1024 });
    });

    test('2. 1 photo: the hint shows, one quiet line right above the grid; a photo is still taken (never blocks)', async () => {
      await upload(1);
      await open(1);
      await expect(hint()).toBeVisible();
      await expect(hint()).toHaveText(t('shell.photos.straightHint'));
      await expect(hint()).toHaveAttribute('role', 'note');
      await expect(hint().getByRole('button')).toHaveCount(0);          // no close button: a line, not a message
      const l = await layout();
      expect(l.next).toBe('photos');                                    // directly above the grid
      expect(l.icon, 'icon in the text grey, not the primary blue').toBe(l.color);
      expect(l.size).toBe('14px');
      expect(Math.round(l.iconW)).toBe(20);
      // never blocks: a photo picked through the app's own file input is still uploaded with the line on screen
      await page.locator('input[type=file]').setInputFiles(PHOTO);
      await expect(tiles()).toHaveCount(2);
      await expect(hint()).toBeVisible();
    });

    test('3. the 4 sizes: one line (≤ 2 in English on an upright phone), full width, above the grid, never over a photo', async () => {
      for (const size of SIZES) {
        await page.setViewportSize(size);
        await expect(hint()).toBeVisible();
        const l = await layout();
        const where = `${size.width}x${size.height}`;
        expect.soft(l.bottom, `${where}: the line ends above the grid`).toBeLessThanOrEqual(l.gridTop + 0.5);
        expect.soft(l.left, `${where}: inside the screen`).toBeGreaterThanOrEqual(0);
        expect.soft(l.right, `${where}: inside the screen`).toBeLessThanOrEqual(l.vw);
        expect.soft(l.lines, `${where}: text lines`).toBeLessThanOrEqual(size.width < 600 && lang === 'en' ? 2 : 1);
        // owner's eye N2: what the first view shows (scrolled to the top); the shot is for the reviewer, the numbers for the log
        await page.evaluate(() => { for (const el of [document.scrollingElement, ...document.querySelectorAll('.shell, .content')]) if (el) el.scrollTop = 0; });
        const first = await layout();
        console.log(`photo hint ${where} ${lang}: ${l.lines} line(s), first view: hint top ${Math.round(first.top)} px, grid top ${Math.round(first.gridTop)} px of ${size.height}`);
        await shot('photos_hint_firstview', size);
        await hint().scrollIntoViewIfNeeded();
        await shot('photos_hint', size);
      }
      await page.setViewportSize({ width: 1366, height: 1024 });
    });

    test('4. a closed job: no hint; reopened: the hint is back', async () => {
      const c = await page.request.patch(`${API}/projects/${job}`, { headers: auth, data: { closed: true } });
      expect(c.status()).toBeLessThan(300);
      await open(2);
      await expect(page.locator('.banner-info')).toBeVisible();          // the closed-job line is there
      await expect(hint()).toHaveCount(0);
      await expect(privacy()).toHaveCount(0);
      const o = await page.request.patch(`${API}/projects/${job}`, { headers: auth, data: { closed: false } });
      expect(o.status()).toBeLessThan(300);
      await open(2);
      await expect(hint()).toBeVisible();
    });

    test('5. a full job (8 photos): no hint and no add tile', async () => {
      await upload(6);
      await open(8);
      await expect(page.locator('.photos .ph.add')).toHaveCount(0);
      await expect(hint()).toHaveCount(0);
      await expect(privacy()).toHaveCount(0);
    });
  });
}
