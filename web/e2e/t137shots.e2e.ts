// T-137 owner's-eye shots (CTO go 12-27, D-143): one front name everywhere (b), the plinth wording (c) and the picture's
// colour (d), phone + tablet, Hebrew + English, on the local engine (fake login, fake map + render providers, $0,
// synthetic kitchen only, rule A9). Runs only when RULER_E2E_SHOTS names a folder; the PDFs (customer copy and
// ordering sheet) are written there too. Checks what each shot is for, so a shot of a wrong screen fails the run.
import { randomUUID } from 'node:crypto';
import { readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { expect, test, type BrowserContext, type Page } from '@playwright/test';
import { API, BASE, cspGuard, DEVICE_TZ, emailLogin, firstLoginSetup, knownUser, LANGS, LOCALE, msg, openLogin, PHOTO, USERS, watchCsp, pinClock } from './helpers';

const SHOTS = process.env.RULER_E2E_SHOTS ?? '';
const SIZES = { tablet: { width: 1366, height: 1024 }, phone: { width: 390, height: 844 } } as const;
type MapLike = { lines: Record<string, [number, number][]>; fronts: { id: string; type?: string; kind?: string; group?: string; sides: string[] }[] };

for (const lang of LANGS) {
  test.describe(`T-137 shots (${lang})`, () => {
    test.describe.configure({ mode: 'serial' });
    test.skip(!SHOTS, 'owner\'s-eye shots only (RULER_E2E_SHOTS)');
    const user = USERS[lang]?.t137 ?? '';
    const email = `t137-${lang}@e2e.invalid`;
    const auth = { Authorization: `Bearer fake:${user}` };
    const t = (key: string, params?: Record<string, string | number>) => msg(lang, key, params);
    let ctx: BrowserContext;
    let page: Page;
    let csp: string[] = [];
    let job = '';
    const photos: string[] = [];
    const go = async (hash: string) => { await page.evaluate((h) => { location.hash = h; }, hash); };
    const shot = async (name: string) => {
      for (const [size, vp] of Object.entries(SIZES)) {
        await page.setViewportSize(vp);
        await page.waitForTimeout(400);                                   // layout + canvas redraw after the resize
        await page.screenshot({ path: join(SHOTS, `t137_${name}_${size}_${lang}.png`) });
      }
      await page.setViewportSize(SIZES.tablet);
    };

    test.beforeAll(async ({ browser }) => {
      ctx = await browser.newContext({ baseURL: BASE, locale: LOCALE[lang], timezoneId: DEVICE_TZ[lang], viewport: SIZES.tablet, hasTouch: true });
      await watchCsp(ctx);
      await pinClock(ctx);
      page = await ctx.newPage();
      csp = cspGuard(page);
    });
    test.afterEach(() => { expect(csp, 'CSP violations').toEqual([]); });
    test.afterAll(async () => { await ctx?.close(); });

    test('1. a demo job: 2 synthetic photos, automatic maps, a toe kick under the base row of photo 1', async () => {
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
      // a toe kick (plinth) under photo 1's lowest row, as the carpenter would draw it
      const m = ((await (await r.get(`${API}/photos/${photos[0]}/map`, { headers: auth })).json()) as { map: MapLike }).map;
      const box = (f: MapLike['fronts'][number]) => {
        const [tl, rl, bl, ll] = f.sides.map((n) => m.lines[n]!);
        return { y0: tl![0]![1], x1: rl![0]![0], y1: bl![0]![1], x0: ll![0]![0] };
      };
      const boxes = m.fronts.filter((f) => f.type !== 'appliance').map(box);
      const yb = Math.max(...boxes.map((b) => b.y1));
      const low = boxes.filter((b) => Math.abs(b.y1 - yb) < 30);
      const x0 = Math.min(...low.map((b) => b.x0)), x1 = Math.max(...low.map((b) => b.x1)), y1 = Math.min(yb + 60, 1195);
      m.lines.PLt = [[x0, yb], [x1, yb]]; m.lines.PLb = [[x0, y1], [x1, y1]];
      m.lines.PLl = [[x0, yb], [x0, y1]]; m.lines.PLr = [[x1, yb], [x1, y1]];
      m.fronts.push({ id: 'PL1', type: 'plinth', kind: 'plinth', sides: ['PLt', 'PLr', 'PLb', 'PLl'] });
      expect((await r.put(`${API}/photos/${photos[0]}/map`, { headers: auth, data: { map: m } })).status()).toBe(200);
    });

    test('2. (b) the kitchen view, the editor and the review numbers: one name per front', async () => {
      await go(`#/jobs/${job}/kitchen`);
      const chips = page.locator(`.k-row[data-photo="${photos[0]}"] button.k-front`);
      await expect(chips.first()).toBeVisible({ timeout: 15_000 });
      // the job opened: its first kitchen is saved (T-137 ensureKitchen), numbers from 1
      await expect.poll(async () => ((await (await page.request.get(`${API}/projects/${job}/kitchen`, { headers: auth })).json()) as { version: number }).version,
        { timeout: 15_000 }).toBeGreaterThan(0);
      await shot('kitchen');
      await go(`#/jobs/${job}/photo/${photos[0]}/map`);
      await expect(page.locator('canvas').first()).toBeVisible({ timeout: 20_000 });
      await expect(page.getByTestId('summary-count')).toContainText(t('kind.plinth').toLowerCase().slice(0, 3), { ignoreCase: true, timeout: 15_000 });
      await shot('editor');
      await go(`#/jobs/${job}/photo/${photos[1]}/map`);
      await expect(page.locator('canvas').first()).toBeVisible({ timeout: 20_000 });
      await shot('editor_photo2');
    });

    test('3. (b) + (c) the quote screens: scale photo and price by kitchen number, "N fronts + P toe kicks"', async () => {
      for (const step of ['scale', 'price']) {
        await go(`#/jobs/${job}/quote/${step}`);
        await expect(page.locator('.quote-screen .spin')).toHaveCount(0, { timeout: 15_000 });
        await expect(page.locator('.fcode')).toHaveCount(0);                    // no W/B code beside a number
        await shot(`quote_${step}`);
      }
    });

    test('4. (b) the drawing and both PDFs (customer copy, ordering sheet) by kitchen number', async () => {
      await go(`#/jobs/${job}/quote/elevation`);
      await expect(page.locator('svg.elev text.lbl').first()).toBeVisible({ timeout: 20_000 });
      const labels = await page.locator('svg.elev text.lbl').allTextContents();
      for (const l of labels) expect(l).toMatch(/^\d+$/);
      await shot('drawing');
      for (const [i, ph] of photos.entries()) {
        const c = await page.request.post(`${API}/photos/${ph}/elevation/pdf`, { headers: auth, data: { lang } });
        expect(c.status()).toBe(200);
        writeFileSync(join(SHOTS, `t137_pdf_customer_photo${i + 1}_${lang}.pdf`), await c.body());
        const gid = ((await (await page.request.post(`${API}/photos/${ph}/elevation`, { headers: auth, data: {} })).json()) as
          { walls: { fronts: { id: string; gid: number | null }[] }[] }).walls.flatMap((w) => w.fronts).find((f) => f.gid !== null);
        const mm = await page.request.post(`${API}/photos/${ph}/elevation/pdf-mm`, { headers: auth,
          data: { lang, final_quote_signed: true, scale: { front_id: gid!.id, width_mm: 600 } } });
        // the ordering sheet only where this engine has it switched on (ELEVATION_MM); the customer copy always
        if (mm.status() === 200) writeFileSync(join(SHOTS, `t137_pdf_order_photo${i + 1}_${lang}.pdf`), await mm.body());
        else test.info().annotations.push({ type: 'note', description: `ordering sheet not on this engine (${mm.status()})` });
      }
    });

    test('5. (d) the colour preview: locked while painting, the tick and the named colour follow the picture', async () => {
      // each size taps its own colour, so each "painting" shot is taken while that render runs (owner's eye: the phone
      // shot was taken after the tablet's render had finished and showed nothing locked)
      for (const [size, colour] of [['tablet', 'navy'], ['phone', 'brick']] as const) {
        await page.setViewportSize(SIZES[size]);
        await go(`#/jobs/${job}/photo/${photos[0]}/preview`);
        await expect(page.locator('button.btn-primary.btn-lg')).toBeEnabled({ timeout: 20_000 });
        await page.locator(`[data-swatch="${colour}"]`).click();               // one tap: that colour's render starts
        await expect(page.locator('.swatches[data-locked="true"]')).toBeVisible();
        await page.screenshot({ path: join(SHOTS, `t137_preview_painting_${size}_${lang}.png`) });
        await expect(page.locator('[data-picture-colour]:not([data-making])')).toBeVisible({ timeout: 60_000 });
        await expect(page.locator(`[data-swatch="${colour}"]`)).toHaveAttribute('aria-pressed', 'true');
        await expect(page.locator('[data-picture-colour]')).toHaveText(t('shell.preview.pictureColour', { colour: t(`swatch.${colour}`) }));
        await expect(page.locator('[data-picture-colour]')).toBeInViewport();     // the name is on screen, phone too
        await page.waitForTimeout(400);
        await page.screenshot({ path: join(SHOTS, `t137_preview_done_${size}_${lang}.png`) });
      }
      await page.setViewportSize(SIZES.tablet);
    });
  });
}
