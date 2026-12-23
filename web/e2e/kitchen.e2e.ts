// T-042 P1 (D-211, D-212): one kitchen from a job's 3 photos, in a real browser (Chromium, tablet landscape), Hebrew
// and English, on the local engine (fake login, fake map provider, $0, synthetic kitchen only). The capture screen
// tells how to take the photos; the Kitchen step numbers the fronts once across the photos from the first photo on the
// left; the carpenter links a front seen in photos 1 and 2 (one number, confirmed at once, no other number moves); the
// size photo can be picked; an automatic pair (as P2 will write) starts unchecked and warns (kitchen + quote) until
// "Confirm all"; "Renumber" makes the numbers dense; the engine keeps the kitchen (seen after a reload).
import { randomUUID } from 'node:crypto';
import { copyFileSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { expect, test, type BrowserContext, type Locator, type Page } from '@playwright/test';
import {
  API, BASE, cspGuard, DEVICE_TZ, emailLogin, exact, firstLoginSetup, knownUser, LANGS, LOCALE, msg, openLogin, PHOTO, USERS, watchCsp,
} from './helpers';

type KS = { photo: string; front: string };
type KDoc = { order: string[]; fronts: { gid: number; sightings: KS[]; quote_from?: KS | null }[]; pairs: { a: KS; b: KS; status: string; source?: string }[] };
/** T-042 owner's-eye shots (D-143): only when RULER_E2E_SHOTS names a folder; the synthetic kitchen only (rule A9). */
const SHOTS = process.env.RULER_E2E_SHOTS ?? '';

for (const lang of LANGS) {
  test.describe(`one kitchen from 3 photos (${lang})`, () => {
    test.describe.configure({ mode: 'serial' });
    const user = USERS[lang].kitchen;
    const email = `kitchen-${lang}@e2e.invalid`;
    let ctx: BrowserContext;
    let page: Page;
    let job = '';
    const photos: string[] = [];
    let perPhoto = 0;                     // fronts in one photo's map (the same synthetic kitchen in all three)
    let csp: string[] = [];
    const t = (key: string, params?: Record<string, string | number>) => msg(lang, key, params);
    const auth = { Authorization: `Bearer fake:${user}` };
    const steps = () => page.getByRole('navigation', { name: t('shell.steps.title') });
    const chips = (photo: string): Locator => page.locator(`.k-row[data-photo="${photo}"] button.k-front`);
    const gids = async (photo: string) => (await chips(photo).evaluateAll((bs) => bs.map((b) => Number(b.getAttribute('data-gid'))))).sort((a, b) => a - b);
    const kitchen = async () => (await (await page.request.get(`${API}/projects/${job}/kitchen`, { headers: auth })).json()) as { version: number; doc: KDoc | null };
    const range = (a: number, b: number) => Array.from({ length: b - a + 1 }, (_, i) => a + i);
    const shot = async (state: string, focus?: Locator) => {
      if (!SHOTS) return;
      if (focus) await focus.evaluate((e) => e.scrollIntoView({ block: 'center' }));
      await page.evaluate(() => new Promise((r) => requestAnimationFrame(() => r(null))));
      // T-042 P1b shots are named p1b_<state>_<lang>.png (the card's list), the P1 ones kitchen_<state>_<lang>.png,
      // T-044's after what they show (chips_scale, canvas_number, ...)
      const name = state.startsWith('p1b_') ? state : state.startsWith('t044_') ? state.slice(5) : `kitchen_${state}`;
      await page.screenshot({ path: join(SHOTS, `${name}_${lang}.png`) });
    };

    test.beforeAll(async ({ browser }) => {
      ctx = await browser.newContext({ baseURL: BASE, locale: LOCALE[lang], timezoneId: DEVICE_TZ[lang], viewport: { width: 1366, height: 1024 } });
      await watchCsp(ctx);
      page = await ctx.newPage();
      csp = cspGuard(page);
    });
    test.afterEach(() => { expect(csp, 'CSP violations').toEqual([]); });
    test.afterAll(async () => { await ctx?.close(); });

    test('1. login; a job with 3 synthetic photos, each with an automatic map; the photo screen says how to take them', async () => {
      await openLogin(page, lang);
      await knownUser(page, email, user);
      await emailLogin(page, lang, email);
      await firstLoginSetup(page, lang, user);
      const r = page.request;
      const p = await r.post(`${API}/projects`, { headers: auth, data: { title: lang === 'he' ? 'מטבח לדוגמה' : 'Sample kitchen', training_consent: false } });
      expect(p.status()).toBeLessThan(300);
      job = ((await p.json()) as { project_id: string }).project_id;
      const bytes = readFileSync(PHOTO);
      for (let i = 0; i < 3; i++) {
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
      expect((await kitchen()).version).toBe(0);                    // no kitchen saved before the Kitchen step

      await page.evaluate((j) => { location.hash = `#/jobs/${j}/photos`; }, job);
      const how = page.locator('[data-photo-howto]');
      await expect(how).toContainText(t('shell.photoHowTo.title'));
      for (const k of ['order', 'overlap', 'corners']) await expect(how).toContainText(t(`shell.photoHowTo.${k}`));
    });

    test('2. the Kitchen step: one numbering from the first photo on the left, photo after photo; kept on the engine', async () => {
      await steps().getByRole('button', { name: new RegExp(t('shell.steps.kitchen')) }).click();
      await expect(page).toHaveURL(new RegExp(`#/jobs/${job}/kitchen$`));
      await expect(page.getByRole('heading', { level: 2, name: exact(t('shell.kitchen.heading')) })).toBeVisible();
      await expect(page.locator('.k-strip')).toHaveAttribute('data-k-order', photos.join(','));
      perPhoto = await chips(photos[0]!).count();
      expect(perPhoto).toBeGreaterThanOrEqual(2);
      expect(await gids(photos[0]!)).toEqual(range(1, perPhoto));
      expect(await gids(photos[1]!)).toEqual(range(perPhoto + 1, 2 * perPhoto));
      expect(await gids(photos[2]!)).toEqual(range(2 * perPhoto + 1, 3 * perPhoto));
      await expect(page.locator('[data-k-count]')).toHaveText(t('shell.kitchen.count', { n: 3 * perPhoto }));
      for (const c of await chips(photos[0]!).all()) {
        const b = (await c.boundingBox())!;
        expect(Math.min(b.width, b.height)).toBeGreaterThanOrEqual(44);   // touch target
      }
      await expect.poll(async () => (await kitchen()).version).toBe(1);   // the first numbering is saved at once
      const k = (await kitchen()).doc!;
      expect(k.order).toEqual(photos);
      expect(k.fronts.map((f) => f.gid)).toEqual(range(1, 3 * perPhoto));
    });

    test('3. link a front seen in photos 1 and 2: one number, confirmed at once (Q3), no other number moves (Q4)', async () => {
      await shot('a');
      // photo 2's first front (number perPhoto + 1) is photo 1's last one (number perPhoto)
      const second = chips(photos[1]!).and(page.locator(`[data-gid="${perPhoto + 1}"]`));
      const first = chips(photos[0]!).and(page.locator(`[data-gid="${perPhoto}"]`));
      const secondFront = await second.getAttribute('data-front');
      await second.click();
      await expect(second).toHaveAttribute('aria-pressed', 'true');
      await page.locator('[data-k-same-as]').click();
      await expect(page.locator('[data-k-linking]')).toContainText(t('shell.kitchen.linking'));
      // a front of the same photo can't be the same front: the reason, nothing linked
      await page.locator(`.k-row[data-photo="${photos[1]}"] button.k-front:not([data-front="${secondFront}"])`).first().click();
      await expect(page.locator('[data-k-refused="samePhoto"]')).toHaveText(t('shell.kitchen.refuse.samePhoto'));
      await first.click();
      await expect(page.locator('[data-k-linking]')).toHaveCount(0);

      const linked = page.locator(`.k-row[data-photo="${photos[1]}"] button.k-front[data-front="${secondFront}"]`);
      await expect(linked).toHaveAttribute('data-gid', String(perPhoto));
      await expect(linked).toHaveClass(/linked/);
      await expect(linked).not.toHaveClass(/unchecked/);
      await expect(linked).not.toContainText('?');
      // stable numbers: photo 2 keeps perPhoto+2..2·perPhoto, photo 3 keeps its own; perPhoto+1 is free until "Renumber"
      expect(await gids(photos[1]!)).toEqual([perPhoto, ...range(perPhoto + 2, 2 * perPhoto)]);
      expect(await gids(photos[2]!)).toEqual(range(2 * perPhoto + 1, 3 * perPhoto));
      await expect(page.locator('[data-k-count]')).toHaveText(t('shell.kitchen.count', { n: 3 * perPhoto - 1 }));
      await expect(page.locator('section[data-k-unchecked]')).toHaveAttribute('data-k-unchecked', '0');
      await expect(page.locator('[data-k-confirm-all]')).toHaveCount(0);
      await expect(page.locator('.k-pair')).toHaveAttribute('data-status', 'confirmed');
      await expect(page.locator('.k-pair')).toContainText(t('shell.kitchen.pair', { n: perPhoto, a: 1, b: 2 }));
      await expect.poll(async () => (await kitchen()).doc!.pairs.map((p) => p.status)).toEqual(['confirmed']);
      await expect(page.locator('[data-k-inspector]')).toHaveAttribute('data-k-inspector', String(perPhoto));
      await shot('b', page.locator('[data-k-inspector]'));

      // (d) the size override: the best photo by default, the carpenter can pick photo 1 or photo 2
      const size = page.locator('[data-k-size]');
      await expect(size.locator('[data-k-size-best]')).toHaveAttribute('aria-pressed', 'true');
      await size.getByRole('button', { name: exact(t('shell.photo', { n: 1 })) }).click();
      await expect(size.getByRole('button', { name: exact(t('shell.photo', { n: 1 })) })).toHaveAttribute('aria-pressed', 'true');
      await expect.poll(async () => (await kitchen()).doc!.fronts.find((f) => f.gid === perPhoto)!.quote_from?.photo).toBe(photos[0]);
      await shot('d', size);
      await size.locator('[data-k-size-best]').click();
      await expect.poll(async () => (await kitchen()).doc!.fronts.find((f) => f.gid === perPhoto)!.quote_from ?? null).toBe(null);
      // Q6: the edit was saved on the device first and, once synced, nothing is left waiting there
      expect(await page.evaluate(() => Object.keys(localStorage).filter((k) => k.includes('.kitchen.')).length)).toBe(0);
    });

    test('4. an automatic pair (as P2 will make) starts unchecked: kitchen + quote warn; "Confirm all"; "Renumber"; kept after a reload', async () => {
      // the engine gets what P2 will write: photo 2's last numbered front and photo 3's first one as one front, unchecked
      const cur = await kitchen();
      const doc = cur.doc!;
      const a = doc.fronts.find((f) => f.gid === 2 * perPhoto)!, b = doc.fronts.find((f) => f.gid === 2 * perPhoto + 1)!;
      const merged = { gid: a.gid, sightings: [...a.sightings, ...b.sightings] };
      const next = { ...doc, fronts: doc.fronts.filter((f) => f !== a && f !== b).concat(merged).sort((x, y) => x.gid - y.gid),
        pairs: [...doc.pairs, { a: a.sightings[0], b: b.sightings[0], status: 'proposed', source: 'auto' }] };
      const put = await page.request.put(`${API}/projects/${job}/kitchen`, { headers: auth, data: { base_version: cur.version, doc: next } });
      expect(put.status()).toBe(200);
      await page.reload();
      if (lang === 'en') await page.getByRole('button', { name: exact(msg('he', 'lang.other')) }).click();
      await expect(page.locator('section[data-k-unchecked]')).toHaveAttribute('data-k-unchecked', '1');
      await expect(page.getByText(t('shell.kitchen.pairsLeft', { n: 1 }))).toBeVisible();
      await expect(page.locator('button.k-front.unchecked')).toHaveCount(2);
      await shot('c', page.locator('section[data-k-unchecked]'));

      await steps().getByRole('button', { name: new RegExp(t('shell.steps.quote')) }).click();
      const warn = page.locator('[data-kitchen-unchecked]');
      await expect(warn).toHaveAttribute('data-kitchen-unchecked', '1');
      await expect(warn).toContainText(t('shell.kitchen.quoteWarn', { n: 1 }));
      await expect(page.locator('.quote-screen .spin')).toHaveCount(0, { timeout: 15_000 });   // the quote step has drawn
      await shot('c-quote', warn);
      // the scale summary's "scaled / all" reads left to right in Hebrew too (bidi-isolated, not «3 / 0»)
      const sc = page.locator('[data-scale-count]');
      await expect(sc).toHaveText('0 / 3');
      expect(await sc.evaluate((e) => getComputedStyle(e).direction)).toBe('ltr');
      await warn.getByRole('button', { name: exact(t('shell.kitchen.quoteCheck')) }).click();
      await expect(page).toHaveURL(new RegExp(`#/jobs/${job}/kitchen$`));

      await page.locator('[data-k-confirm-all]').click();
      await expect(page.locator('section[data-k-unchecked]')).toHaveAttribute('data-k-unchecked', '0');
      await expect(page.locator('[data-k-all-checked]')).toHaveText(t('shell.kitchen.allChecked'));
      await expect(page.locator('button.k-front.unchecked')).toHaveCount(0);
      await expect.poll(async () => (await kitchen()).doc!.pairs.map((p) => p.status)).toEqual(['confirmed', 'confirmed']);
      await steps().getByRole('button', { name: new RegExp(t('shell.steps.quote')) }).click();
      await expect(page).toHaveURL(new RegExp(`#/jobs/${job}/quote/`));
      await expect(page.locator('[data-kitchen-unchecked]')).toHaveCount(0);

      // "Renumber": dense 1..n from the first photo on the left
      await page.evaluate((j) => { location.hash = `#/jobs/${j}/kitchen`; }, job);
      await page.getByRole('button', { name: exact(t('shell.kitchen.renumber')) }).click();
      const n = 3 * perPhoto - 2;
      await expect.poll(async () => (await kitchen()).doc!.fronts.map((f) => f.gid)).toEqual(range(1, n));
      expect(await gids(photos[0]!)).toEqual(range(1, perPhoto));
      await page.reload();
      if (lang === 'en') await page.getByRole('button', { name: exact(msg('he', 'lang.other')) }).click();
      await expect(page.locator('[data-k-count]')).toHaveText(t('shell.kitchen.count', { n }));
      expect(await gids(photos[1]!)).toEqual([perPhoto, ...range(perPhoto + 1, 2 * perPhoto - 1)]);
    });

    test('5. P1b (D-211): the quote screens and the drawing PDF name each front by its kitchen number, the code small beside it', async () => {
      // photo 1's chips on the Kitchen screen: its kitchen numbers (dense after "Renumber")
      const want = await gids(photos[0]!);
      const quoteStep = async (step: string) => {
        await page.evaluate(([j, s]) => { location.hash = `#/jobs/${j}/quote/${s}`; }, [job, step]);
        await expect(page.locator('.quote-screen .spin')).toHaveCount(0, { timeout: 15_000 });
      };
      const numbered = async (labels: Locator) => {
        await expect(labels.first()).toBeVisible();
        const texts = await labels.evaluateAll((ls) => ls.map((l) => [l.childNodes[0]?.textContent ?? '', l.querySelector('.fcode')?.textContent ?? '']));
        for (const [num, code] of texts) {
          expect(num).toMatch(/^\d+$/);
          expect(code).toMatch(/^ · [WTBPG]\d+$/);                         // the photo's code, small, beside it
        }
        expect(texts.map(([num]) => Number(num)).sort((a, b) => a - b)).toEqual(want);
        expect(await labels.first().evaluate((e) => getComputedStyle(e).direction)).toBe('ltr');   // "7 · B2" in Hebrew too
      };
      // the scale step: the photo's fronts by kitchen number
      await quoteStep('scale');
      await numbered(page.locator('.scale-svg text.fr-label'));
      // owner's eye P1b FIX 2: the small code on the photo is at least 12 px on screen (its size × the photo's zoom)
      const codePx = await page.locator('.scale-svg text.fr-label .fcode').evaluateAll((ts) => ts.map((t) =>
        parseFloat(getComputedStyle(t).fontSize) * ((t as SVGGraphicsElement).ownerSVGElement!.getScreenCTM()!.a)));
      expect(Math.min(...codePx)).toBeGreaterThanOrEqual(12);
      // round 2: the code is dark grey (--c-text-2) on a white halo, ≥ 4.5:1 on the light-blue front (WCAG luminance)
      const codeFill = await page.locator('.scale-svg text.fr-label .fcode').first().evaluate((t) => getComputedStyle(t).fill);
      expect(codeFill).toBe('rgb(79, 76, 70)');
      const lum = (rgb: number[]) => {
        const [r, g, b] = rgb.map((v) => { const c = v / 255; return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4; });
        return 0.2126 * r + 0.7152 * g + 0.0722 * b;
      };
      const front = [203, 217, 224];   // the front's blue (18 % #56B4E9) over the synthetic photo, as on screen
      expect((lum(front) + 0.05) / (lum([79, 76, 70]) + 0.05)).toBeGreaterThanOrEqual(4.5);
      // T-044 (owner's eye P1b round 3): the big number is solid dark (--c-text) on a thin white halo, not a hollow white
      // glyph in a black outline; the halo is ≥ 1 px on screen outside the glyph (half the stroke) and thinner than a stroke
      // of 1/5 of the glyph, so the counters stay open
      const num = await page.locator('.scale-svg text.fr-label').evaluateAll((ts) => ts.map((t) => {
        const cs = getComputedStyle(t);
        const k = (t as SVGGraphicsElement).ownerSVGElement!.getScreenCTM()!.a;
        return { fill: cs.fill, stroke: cs.stroke, order: cs.paintOrder, halo: (parseFloat(cs.strokeWidth) * k) / 2, size: parseFloat(cs.fontSize) * k };
      }));
      for (const x of num) {
        expect(x).toMatchObject({ fill: 'rgb(27, 26, 24)', stroke: 'rgb(255, 255, 255)' });
        expect(x.order).toMatch(/^stroke/);
        expect(x.halo).toBeGreaterThanOrEqual(1);
        expect(x.halo * 2).toBeLessThan(x.size / 5);
      }
      expect((lum([255, 255, 255]) + 0.05) / (lum([27, 26, 24]) + 0.05)).toBeGreaterThanOrEqual(7);   // number on its halo
      await shot('p1b_quote');
      // T-044: every tappable chip (the photo tabs here) is a full touch target on each quote screen that has them
      const tabs = async (where: string) => {
        const ts = page.getByRole('tablist').getByRole('tab');
        await expect(ts).toHaveCount(3);
        for (const tab of await ts.all()) expect((await tab.boundingBox())!.height, where).toBeGreaterThanOrEqual(44);
        // and their numbers are the job's photo list's (all three mapped here: 1, 2, 3)
        expect(await ts.allInnerTexts()).toEqual([1, 2, 3].map((n) => expect.stringContaining(t('shell.photo', { n }))));
      };
      await tabs('scale');
      await shot('t044_chips_scale');
      await page.locator('.scale-svg').evaluate((e) => e.scrollIntoView({ block: 'center' }));
      await shot('t044_canvas_number');
      // (the Openings step has the same tabs, same classes; it opens only for a signed quote in measuring mode, which
      // this kitchen job never reaches – kitchenScreens.test.ts checks its markup uses the shared chip)
      // the drawing (elevation) and its PDF
      await quoteStep('elevation');
      await numbered(page.locator('svg.elev text.lbl'));
      await tabs('elevation');
      await page.evaluate(() => window.scrollTo(0, 0));
      await shot('t044_chips_drawing');
      await page.locator('svg.elev').first().evaluate((e) => e.scrollIntoView({ block: 'center' }));
      await shot('p1b_drawing');
      const dl = page.waitForEvent('download');
      await page.getByRole('button', { name: exact(t('quote.elevation.pdf')) }).click();
      const file = await (await dl).path();
      const bytes = readFileSync(file);
      expect(bytes.subarray(0, 5).toString('latin1')).toBe('%PDF-');
      if (SHOTS) copyFileSync(file, join(SHOTS, `p1b_pdf_${lang}.pdf`));   // made into a picture after the run (owner's eye)
      // the engine's drawing of photo 1 carries the same numbers (gid per front)
      const el = (await (await page.request.post(`${API}/photos/${photos[0]}/elevation`, { headers: auth, data: {} })).json()) as
        { walls: { fronts: { gid: number | null }[] }[] };
      expect(el.walls.flatMap((w) => w.fronts.map((f) => f.gid!)).sort((a, b) => a - b)).toEqual(want);
    });

    test('6. Vera P1 note 3: a kitchen change that did not reach the engine is kept on the device; "Try again" sends it', async () => {
      await page.evaluate((j) => { location.hash = `#/jobs/${j}/kitchen`; }, job);
      await expect(page.locator('.k-strip')).toHaveAttribute('data-k-order', photos.join(','));
      const before = (await kitchen()).version;
      const copies = () => page.evaluate(() => Object.keys(localStorage).filter((k) => k.includes('.kitchen.')).length);
      // the engine can't be reached for the next save
      await page.route('**/cloud/api/v1/projects/*/kitchen', (r) => (r.request().method() === 'PUT'
        ? r.fulfill({ status: 503, json: { reason: 'ENGINE_DOWN', message: 'engine down (test)' } }) : r.fallback()));
      await page.getByRole('button', { name: exact(t('shell.kitchen.moveLeft', { n: 3 })) }).click();
      await expect(page.locator('.k-strip')).toHaveAttribute('data-k-order', [photos[0], photos[2], photos[1]].join(','));
      await expect(page.locator('[data-k-kept]')).toHaveText(t('shell.kitchen.keptHere'));
      const retry = page.locator('[data-k-retry]');
      await expect(retry).toHaveText(t('shell.kitchen.retry'));
      expect(await copies()).toBe(1);                                       // kept on this device
      expect((await kitchen()).version).toBe(before);                       // nothing reached the engine
      // the engine answers again: "Try again" sends the kept change; the banner and the device copy go
      await page.unroute('**/cloud/api/v1/projects/*/kitchen');
      await retry.click();
      await expect(retry).toHaveCount(0);
      await expect(page.locator('[data-k-kept]')).toHaveCount(0);
      await expect.poll(async () => (await kitchen()).doc!.order).toEqual([photos[0], photos[2], photos[1]]);
      expect((await kitchen()).version).toBe(before + 1);
      await expect.poll(copies).toBe(0);
    });
  });
}
