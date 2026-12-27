// T-045: the Quote's Openings step (D-159) in a real browser (Chromium, tablet landscape), Hebrew and English, on the
// local engine (fake login, fake map provider, $0, synthetic kitchen only). The job reaches measuring mode through the
// app's own flow: pricing settings behind the code → the scale → the price behind the code → the customer's estimate,
// signed with a synthetic name and a drawn test signature → "Measuring" (the measurer lock) → Openings. Then its main
// actions, each saved on the engine at once: pick a front, set its opening, hinges + / −, a handle and its place, "Use
// this handle on every front without one" (asks first), "Same for N similar" with Undo, "Confirm · next", the photo
// tabs and "Finish measuring". Every tap target there is ≥ 44 px (T-044), and the size line and the hinge cup values
// read in the language's order (Hebrew: ≈, width, ×, height, unit from the right; English from the left).
import { randomUUID } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { expect, test, type BrowserContext, type Locator, type Page } from '@playwright/test';
import {
  API, BASE, cspGuard, DEVICE_TZ, emailLogin, exact, firstLoginSetup, knownUser, LANGS, LOCALE, msg, openLogin, PHOTO, PIN, typePin, USERS, watchCsp, pinClock,
} from './helpers';

/** Owner's-eye shots (D-143): only when RULER_E2E_SHOTS names a folder; the synthetic kitchen only (rule A9). */
const SHOTS = process.env.RULER_E2E_SHOTS ?? '';
const CUSTOMER = 'Synthetic Customer';                                       // a test name, never a real person
const MATERIAL = 'Synthetic board';
const RATE: Record<'he' | 'en', string> = { he: '500', en: '50' };          // per m² (IL) / per sq ft (US)
const WIDTH: Record<'he' | 'en', string> = { he: '600', en: '24' };         // mm (IL) / inches (US)

type MapFront = { id: string; kind?: string; opening?: string; opening_src?: string; hinges?: number; handle?: { type?: string; place?: string } };

for (const lang of LANGS) {
  test.describe(`the Openings step (${lang})`, () => {
    test.describe.configure({ mode: 'serial' });
    const user = USERS[lang].openings;
    const email = `openings-${lang}@e2e.invalid`;
    let ctx: BrowserContext;
    let page: Page;
    let job = '';
    const photos: string[] = [];
    let csp: string[] = [];
    const t = (key: string, params?: Record<string, string | number>) => msg(lang, key, params);
    const btn = (key: string, params?: Record<string, string | number>) => page.getByRole('button', { name: exact(t(key, params)) });
    const auth = { Authorization: `Bearer fake:${user}` };
    const quoteKey = () => `ruler.quote.${user}.job.${job}`;
    const stored = async () => JSON.parse((await page.evaluate((k) => localStorage.getItem(k), quoteKey())) ?? '{}') as
      { signed?: { name: string; strokes: unknown[] }; measuredAt?: string | null };
    const engineMap = async (photo: string) => ((await (await page.request.get(`${API}/photos/${photo}/map`, { headers: auth })).json()) as
      { version: number; map: { fronts: MapFront[] } });
    const front = async (photo: string, id: string) => (await engineMap(photo)).map.fronts.find((f) => f.id === id)!;
    const panel = () => page.locator('aside.op-side');
    const heading = () => panel().locator('.op-head h2');
    const counts = () => page.locator('.op-counts .chip').first();
    const shot = async (state: string) => {
      if (!SHOTS) return;
      await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
      await page.evaluate(() => new Promise((r) => requestAnimationFrame(() => r(null))));
      await page.screenshot({ path: join(SHOTS, `openings_${state}_${lang}.png`) });
    };
    /** Screen x of each piece of `el`'s text, in the text's logical order: the first «≈», the first character inside
     * each bidi-isolated number (U+2066 … U+2069), and the first letter of the unit word. */
    const xOrder = (el: Locator) => el.evaluate((root) => {
      const nodes: Text[] = [];
      const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
      for (let n = w.nextNode(); n; n = w.nextNode()) nodes.push(n as Text);
      const all = nodes.map((n) => n.data).join('');
      const at = (i: number) => {
        let k = i;
        for (const n of nodes) {
          if (k < n.data.length) { const r = document.createRange(); r.setStart(n, k); r.setEnd(n, k + 1); const b = r.getBoundingClientRect(); return b.left + b.width / 2; }
          k -= n.data.length;
        }
        throw new Error(`no character ${i} in «${all}»`);
      };
      const out: { what: string; x: number }[] = [];
      const ax = all.indexOf('≈');
      if (ax >= 0) out.push({ what: '≈', x: at(ax) });
      for (let i = 0, n = 0; i < all.length; i++) if (all[i] === '⁦') out.push({ what: `n${n++}`, x: at(i + 1) });
      if (!out.some((o) => o.what.startsWith('n'))) {                          // a bare number (the cup value in mm)
        const d = all.search(/\d/);
        if (d >= 0) out.push({ what: 'n0', x: at(d) });
      }
      const u = all.search(/[A-Za-z֐-׿]/);
      if (u >= 0) out.push({ what: 'unit', x: at(u) });
      return { text: all, order: out };
    });
    /** Hebrew reads from the right: each piece is left of the one before it; English the other way. */
    const readsInOrder = (o: { x: number }[]) => o.every((p, i) => i === 0 || (lang === 'he' ? p.x < o[i - 1]!.x : p.x > o[i - 1]!.x));
    type Box = { x: number; y: number; width: number; height: number };
    const meet = (a: Box, b: Box) => Math.min(a.x + a.width, b.x + b.width) > Math.max(a.x, b.x) && Math.min(a.y + a.height, b.y + b.height) > Math.max(a.y, b.y);
    const PRIMARY = 'rgb(31, 79, 191)';                                       // --c-primary, the selection blue
    /** T-045 FIX 3: every front of a scaled photo shows its size on the drawing, ≥ 11 px on screen, inside its front. */
    const sizesShown = async (all = true) => {
      const fronts = await page.locator('svg.op-svg polygon.op-front').count();
      const labels = page.locator('svg.op-svg g.op-size');
      if (all) await expect(labels).toHaveCount(fronts);
      else await expect(labels.first()).toBeVisible();
      return labels.evaluateAll((gs) => gs.map((g) => {
        const id = g.getAttribute('data-size-front')!;
        const poly = document.querySelector(`svg.op-svg polygon.op-front[data-front="${id}"]`) as SVGGraphicsElement | null;
        const texts = [...g.querySelectorAll('text')] as SVGTextElement[];
        const k = (g as SVGGraphicsElement).ownerSVGElement!.getScreenCTM()!.a;
        const gb = g.getBoundingClientRect(), pb = poly?.getBoundingClientRect();
        return { id, lines: texts.map((t) => t.textContent), px: Math.min(...texts.map((t) => Number(t.getAttribute('font-size')) * k)),
          inside: !!pb && gb.left >= pb.left - 0.5 && gb.right <= pb.right + 0.5 && gb.bottom <= pb.bottom + 0.5 };
      }));
    };

    test.beforeAll(async ({ browser }) => {
      ctx = await browser.newContext({ baseURL: BASE, locale: LOCALE[lang], timezoneId: DEVICE_TZ[lang], viewport: { width: 1366, height: 1024 } });
      await watchCsp(ctx);
      await pinClock(ctx);                    // T-062: the run's pinned clock
      page = await ctx.newPage();
      csp = cspGuard(page);
    });
    test.afterEach(() => { expect(csp, 'CSP violations').toEqual([]); });
    test.afterAll(async () => { await ctx?.close(); });

    test('1. a synthetic job reaches measuring mode with a signed quote, through the app\'s own steps', async () => {
      await openLogin(page, lang);
      await knownUser(page, email, user);
      await emailLogin(page, lang, email);
      await firstLoginSetup(page, lang, user);
      // a material in the pricing settings (behind the code)
      await btn('quote.settings.open').click();
      await typePin(page, PIN);
      await expect(page.getByRole('heading', { level: 1, name: exact(t('quote.settings.title')) })).toBeVisible();
      await btn('quote.setup.all').click();      // T-123: new settings open as steps; this test fills the full form
      await page.getByRole('textbox', { name: exact(t('quote.settings.materialName', { n: 1 })) }).fill(MATERIAL);
      const unit = t(`quote.settings.perUnit.${lang === 'he' ? 'm2' : 'ft2'}`);
      await page.getByRole('textbox', { name: exact(t('quote.settings.rate', { unit, n: 1 })) }).fill(RATE[lang]);
      await expect(page.locator('[data-save="saved"]')).toBeVisible();
      // the job: two synthetic photos, each with its automatic map (the fake provider, $0)
      const r = page.request;
      const p = await r.post(`${API}/projects`, { headers: auth, data: { title: lang === 'he' ? 'מטבח פתיחות' : 'Openings kitchen', training_consent: false } });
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
      // the quote: the scale (one front's real width) → the price behind the code → the customer's estimate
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
      // the customer signs: a synthetic test name and a drawn test line on the pad
      const pad = page.getByRole('img', { name: exact(t('quote.estimate.sigArea')) });
      const b = (await pad.boundingBox())!;
      await page.mouse.move(b.x + b.width * 0.2, b.y + b.height * 0.6);
      await page.mouse.down();
      for (let i = 1; i <= 6; i++) await page.mouse.move(b.x + b.width * (0.2 + i * 0.1), b.y + b.height * (0.6 - (i % 2) * 0.2));
      await page.mouse.up();
      await page.getByRole('textbox', { name: t('quote.estimate.fullName') }).fill(CUSTOMER);
      await page.getByRole('checkbox', { name: t('quote.estimate.agree') }).check();
      await btn('quote.estimate.signBtn').click();
      await expect(page.locator('.signer')).toHaveText(CUSTOMER);
      await expect.poll(async () => (await stored()).signed?.name).toBe(CUSTOMER);
      expect((await stored()).signed!.strokes.length).toBeGreaterThan(0);
      // measuring: the measurer lock is on (no price tab, no estimate tab, no pricing gear)
      await page.getByRole('button', { name: exact(t('quote.flow.measure')) }).last().click();
      await expect(page).toHaveURL(new RegExp(`#/jobs/${job}/quote/measure$`));
      const flow = page.getByRole('navigation', { name: t('quote.flow.title') });
      await expect(flow.getByRole('button', { name: new RegExp(t('quote.flow.price')) })).toHaveCount(0);
      await expect(page.getByRole('button', { name: t('quote.settings.title') })).toHaveCount(0);
      await expect.poll(() => page.evaluate(() => localStorage.getItem('ruler.measurer'))).toBe(user);
      await flow.getByRole('button', { name: new RegExp(t('quote.flow.openings')) }).click();
      await expect(page).toHaveURL(new RegExp(`#/jobs/${job}/quote/openings$`));
      await expect(page.locator('section.op-draw')).toBeVisible();
    });

    test('2. Openings: the photo tabs are ≥ 44 px chips; the inspector opens on the first front to check', async () => {
      const tabs = page.getByRole('tablist').getByRole('tab');
      await expect(tabs).toHaveCount(2);
      expect(await tabs.allInnerTexts()).toEqual([1, 2].map((n) => expect.stringContaining(t('shell.photo', { n }))));
      await expect(tabs.first()).toHaveAttribute('aria-selected', 'true');
      for (const tab of await tabs.all()) {
        await expect(tab).toHaveClass(/chip-tap/);
        expect((await tab.boundingBox())!.height, 'photo tab').toBeGreaterThanOrEqual(44);
      }
      // the walk starts at the first front still on its default (the inspector is open on it, "? Default")
      await expect(heading()).toBeVisible();
      await expect(panel().locator('.op-head .chip')).toHaveText(t('openings.default'));
      // T-045 FIX 2: an unconfirmed default is amber (to check), never the selection blue; the handle's «not set» chip
      const guess = panel().locator('.op-btn.on.guess');
      await expect(guess).toHaveCount(1);
      expect(await guess.evaluate((e) => getComputedStyle(e).backgroundColor)).not.toBe(PRIMARY);
      expect(await guess.evaluate((e) => getComputedStyle(e).outlineStyle)).toBe('dashed');
      await expect(panel().locator('.op-handle .chip-unset')).toHaveText(t('openings.handle.notSet'));
      // T-045 FIX 3: every front of photo 1 (it has the scale) shows its size, ≥ 11 px, inside its front; a long inch size
      // goes on two lines (width over height) instead of vanishing
      const sizes = await sizesShown();
      for (const z of sizes) {
        expect(z.px, JSON.stringify(z)).toBeGreaterThanOrEqual(11 - 0.01);
        expect(z.inside, JSON.stringify(z)).toBe(true);
      }
      const sel = await page.locator('svg.op-svg polygon.op-front[data-selected]').getAttribute('data-front');
      expect(sizes.map((z) => z.id)).toContain(sel);                         // the selected front always shows its size
      // same-width fronts: «24″» and «23 3/4″» both show (the longer text is smaller, not gone)
      if (lang === 'en') expect(sizes.filter((z) => /23\s3\/4/.test(z.lines.join(' '))).length, JSON.stringify(sizes)).toBeGreaterThan(0);
      // on a 390 px phone the floor holds (≥ 11 px), the long sizes go on two lines and the selected front keeps its size
      await page.setViewportSize({ width: 390, height: 844 });
      const phone = await sizesShown(false);
      for (const z of phone) expect(z.px, JSON.stringify(z)).toBeGreaterThanOrEqual(11 - 0.01);
      expect(phone.map((z) => z.id)).toContain(sel);
      expect(phone.some((z) => z.lines.length === 2), JSON.stringify(phone)).toBe(true);
      await page.setViewportSize({ width: 1366, height: 1024 });
      await expect(page.locator('svg.op-svg g.op-size')).toHaveCount(sizes.length);
      await expect(counts()).toContainText(/\d/);
      await shot('start');
    });

    let picked = '';
    test('3. pick a door: its opening, hinges, handle and place, each saved on the engine at once', async () => {
      // the first front whose inspector offers hinges on the left (a door)
      const fronts = page.locator('svg.op-svg polygon.op-front');
      const left = panel().getByRole('radio', { name: t('openings.opening.hinge_left') });
      for (let i = 0; i < await fronts.count(); i++) {
        await fronts.nth(i).click({ force: true });
        if (await left.count() && await left.isEnabled()) break;
      }
      await expect(left).toBeEnabled();
      picked = (await heading().innerText()).trim();
      const map0 = await engineMap(photos[0]!);
      // the panel's targets: opening grid, hinge buttons, handle choices, the walk; every one ≥ 44 px
      await left.click();
      await expect(left).toHaveAttribute('aria-checked', 'true');
      // T-045 FIX 2: the chosen (confirmed) opening is the selection blue
      await expect(left).not.toHaveClass(/guess/);
      expect(await left.evaluate((e) => getComputedStyle(e).backgroundColor)).toBe(PRIMARY);
      await expect(panel().locator('.op-head .chip')).toHaveText(t('openings.confirmed'));
      await expect.poll(async () => (await engineMap(photos[0]!)).version).toBeGreaterThan(map0.version);
      const id = await (async () => {
        const m = (await engineMap(photos[0]!)).map;
        const set = m.fronts.filter((f) => f.opening === 'hinge_left' && f.opening_src !== 'guess');
        expect(set.length).toBeGreaterThanOrEqual(1);
        return set[0]!.id;
      })();
      // hinges + / −
      const n = panel().locator('.op-n');
      const before = Number(await n.innerText());
      await panel().getByRole('button', { name: exact(t('openings.hinges.more')) }).click();
      await expect(n).toHaveText(String(before + 1));
      await expect.poll(async () => (await front(photos[0]!, id)).hinges).toBe(before + 1);
      await panel().getByRole('button', { name: exact(t('openings.hinges.fewer')) }).click();
      await expect(n).toHaveText(String(before));
      // a handle: a bar, in the middle
      const handles = panel().getByRole('radiogroup', { name: t('openings.handle.title') });
      await handles.first().getByRole('radio', { name: exact(t('openings.handle.bar')) }).click();
      await expect(handles.first().getByRole('radio', { name: exact(t('openings.handle.bar')) })).toHaveAttribute('aria-checked', 'true');
      await expect(handles).toHaveCount(2);                                   // the place appears for a bar on a hinged door
      await handles.nth(1).getByRole('radio', { name: exact(t('openings.handle.middle')) }).click();
      await expect.poll(async () => (await front(photos[0]!, id)).handle).toMatchObject({ type: 'bar', place: 'middle' });
      const targets = panel().locator('button:visible');
      for (const el of await targets.all()) {
        const box = (await el.boundingBox())!;
        expect(Math.min(box.height, box.width), await el.innerText()).toBeGreaterThanOrEqual(44);
      }
      for (const el of await page.locator('.row-guess button:visible').all()) expect((await el.boundingBox())!.height).toBeGreaterThanOrEqual(44);
      await shot('door');
    });

    test('4. Hebrew number order: the size line and the hinge cups read ≈, width, ×, height, unit in the language\'s direction', async () => {
      const size = panel().locator('.op-wh');
      await expect(size).toBeVisible();                                        // photo 1 has the scale: an estimate size
      const s = await xOrder(size);
      expect(s.order.map((o) => o.what), s.text).toEqual(lang === 'he' ? ['≈', 'n0', 'n1', 'unit'] : ['≈', 'n0', 'n1']);
      expect(readsInOrder(s.order), JSON.stringify(s)).toBe(true);
      expect(await size.getAttribute('dir')).toBe(lang === 'he' ? 'rtl' : 'ltr');
      const cups = panel().locator('.op-cupv .mmv');
      expect(await cups.count()).toBeGreaterThanOrEqual(2);
      for (const c of await cups.all()) {
        const o = await xOrder(c);
        expect(o.order.map((x) => x.what), o.text).toEqual(lang === 'he' ? ['n0', 'unit'] : ['n0']);
        expect(readsInOrder(o.order), JSON.stringify(o)).toBe(true);
      }
    });

    test('5. "Use this handle on every front without one" asks first, then sets it on all of them', async () => {
      const all = panel().locator('.op-handle button.op-wide');
      await expect(all).toBeVisible();
      const n = Number((await all.innerText()).match(/\d+/)![0]);
      expect(n).toBeGreaterThan(0);
      await expect(all).toHaveText(t('openings.handleForAll', { n }));
      await all.click();
      const dialog = page.getByRole('dialog');
      await expect(dialog.locator('#op-ask')).toHaveText(t('openings.handleForAllAsk', { n, handle: t('openings.handle.bar') }));
      for (const b of await dialog.getByRole('button').all()) expect((await b.boundingBox())!.height).toBeGreaterThanOrEqual(44);
      await shot('ask');
      await dialog.getByRole('button', { name: exact(t('openings.handleForAllYes', { n })) }).click();
      await expect(dialog).toHaveCount(0);
      await expect(all).toHaveCount(0);
      await expect(page.locator('.op-counts .chip-unset')).toHaveCount(0);     // no "Handles not set" left on photo 1
      await expect.poll(async () => (await engineMap(photos[0]!)).map.fronts.filter((f) => f.handle?.type === 'bar').length)
        .toBeGreaterThanOrEqual(n + 1);
    });

    test('6. "Same for N similar" sets them in one step, with Undo; "Confirm · next" walks to the next front', async () => {
      const same = panel().locator('.op-walk button').first();
      const toCheck = async () => { const m = (await counts().innerText()).match(/\d+/); return m ? Number(m[0]) : 0; };
      const was = await toCheck();
      await expect(same).toBeEnabled();                                       // the synthetic kitchen has look-alike fronts
      const n = Number((await same.innerText()).match(/\d+/)![0]);
      expect(n).toBeGreaterThan(0);
      await expect(same).toHaveText(t('openings.sameForSimilar', { n }));
      await same.click();
      const toast = page.locator('.toast[role="status"]');
      await expect(toast).toContainText(t('openings.setOn', { list: '\u0000' }).split('\u0000')[0]!.trim());
      await expect.poll(toCheck).toBeLessThan(was);
      // T-045 FIX 6: the toast sits on the drawing card and covers none of the inspector's buttons
      const tb = (await toast.boundingBox())!;
      for (const b of await panel().locator('button:visible').all()) expect(meet(tb, (await b.boundingBox())!), await b.innerText()).toBe(false);
      const db = (await page.locator('section.op-draw').boundingBox())!;
      expect(tb.x >= db.x - 0.5 && tb.x + tb.width <= db.x + db.width + 0.5 && tb.y + tb.height <= db.y + db.height + 0.5, JSON.stringify({ tb, db })).toBe(true);
      await shot('similar');
      await toast.getByRole('button', { name: exact(t('quote.measure.undo')) }).click();
      await expect.poll(toCheck).toBe(was);
      await btn('openings.confirmNext').click();
      await expect(heading()).not.toHaveText(picked);
      await shot('next');
    });

    test('7. photo 2\'s tab opens its own fronts; "Finish measuring" is saved on the quote', async () => {
      const tabs = page.getByRole('tablist').getByRole('tab');
      await tabs.nth(1).click();
      await expect(tabs.nth(1)).toHaveAttribute('aria-selected', 'true');
      await expect(tabs.first()).toHaveAttribute('aria-selected', 'false');
      await expect(heading()).toBeVisible();
      await expect(page.locator('.op-counts .chip-unset')).toContainText(/\d/);   // photo 2: handles still unset
      await shot('photo2');
      await btn('quote.measure.finish').click();
      await expect.poll(async () => (await stored()).measuredAt ?? null).not.toBeNull();
      // the engine kept photo 1's door as set (a reload reads it back)
      await page.reload();
      if (lang === 'en') await page.getByRole('button', { name: exact(msg('he', 'lang.other')) }).click();
      await expect(page.locator('section.op-draw')).toBeVisible();
      await expect(page.locator('svg.op-svg polygon.op-front').first()).toBeVisible();
    });

    test('8. T-048: the Openings step at phone size (upright and sideways) never scrolls the page sideways; sideways the content gets ≥ 65 % at first load; T-050: labels ≥ 11 px, also on the narrow tablet', async () => {
      for (const size of [{ width: 390, height: 844 }, { width: 844, height: 390 }, { width: 780, height: 360 }, { width: 700, height: 1000 }, { width: 768, height: 1024 }, { width: 834, height: 1194 }, { width: 1366, height: 1024 }]) {
        await page.setViewportSize(size);
        await expect(page.locator('section.op-draw')).toBeVisible();
        await page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => r(null)))));
        const over = await page.evaluate(() => {
          const vw = innerWidth;
          const out: string[] = [];
          for (const el of document.body.querySelectorAll('*')) {
            const r = el.getBoundingClientRect();
            if (!r.width || !r.height || (r.right <= vw + 1 && r.left >= -1)) continue;
            let strip = false;
            for (let a = el.parentElement; a; a = a.parentElement) { const o = getComputedStyle(a).overflowX; if (o === 'auto' || o === 'scroll') { strip = true; break; } }
            if (!strip && !(getComputedStyle(el).position === 'absolute' && r.width <= 1)) out.push(`${el.tagName.toLowerCase()}.${String((el as HTMLElement).className).slice(0, 40)}`);
          }
          return { doc: document.documentElement.scrollWidth, vw, out };
        });
        expect(over.doc, `${size.width}×${size.height}`).toBeLessThanOrEqual(over.vw);
        expect(over.out, `${size.width}×${size.height}`).toEqual([]);
        if (size.width > size.height && size.height <= 520) {
          // T-048 r3: the content (drawing + panel) is ≥ 65 % of the height at first load, not the bars around it
          const share = await page.evaluate(() => {
            const c = document.querySelector('.shell .content')!.getBoundingClientRect();
            const bar = document.querySelector('.shell .actionbar');
            const bottom = Math.min(c.bottom, innerHeight, bar ? bar.getBoundingClientRect().top : innerHeight);
            return Math.max(0, bottom - Math.max(c.top, 0)) / innerHeight;
          });
          expect(share, `${size.width}×${size.height} content share`).toBeGreaterThanOrEqual(0.65);
        }
        // T-050: every label of the drawing is readable on the phone, upright and sideways: the front codes and the
        // sizes ≥ 11 px on screen (the drawing is capped by the height sideways; its labels were ~7 px there)
        const px = await page.evaluate(() => {
          const svg = document.querySelector('svg.op-svg') as SVGSVGElement;
          const k = svg.getScreenCTM()!.a;
          const of = (sel: string) => [...svg.querySelectorAll(sel)].map((t) => Number(t.getAttribute('font-size')) * k);
          // Vera: a code never runs past its box (« ? W12» on a narrow front)
          const overflow = [...svg.querySelectorAll('text.op-code')].map((t) => {
            const box = t.previousElementSibling as SVGRectElement;
            return { text: t.textContent, over: (t as SVGTextElement).getBBox().width - Number(box.getAttribute('width')) };
          }).filter((o) => o.over > 0.5 / k);
          // owner's note O1: one size-label font size per row of fronts (rows: overlapping vertical spans, as in core)
          const items = [...svg.querySelectorAll('g.op-size')].map((g) => {
            const p = svg.querySelector(`polygon.op-front[data-front="${g.getAttribute('data-size-front')}"]`)!.getBoundingClientRect();
            return { y0: p.top, y1: p.bottom, fs: Number(g.querySelector('text')!.getAttribute('font-size')) * k };
          }).sort((a, c) => a.y0 - c.y0);
          const rows: { y0: number; y1: number; fs: number[] }[] = [];
          for (const it of items) {
            const r = rows[rows.length - 1];
            if (r && Math.min(r.y1, it.y1) - Math.max(r.y0, it.y0) > 0.5 * Math.min(r.y1 - r.y0, it.y1 - it.y0)) { r.fs.push(it.fs); r.y0 = Math.min(r.y0, it.y0); r.y1 = Math.max(r.y1, it.y1); }
            else rows.push({ y0: it.y0, y1: it.y1, fs: [it.fs] });
          }
          const card = document.querySelector('section.op-draw')!;
          const cs = getComputedStyle(card);
          const inner = card.getBoundingClientRect().width - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
          // T-050 F3b: the first view (scrolled to the top): the top row's fronts, codes and sizes end above the bottom bar
          for (const el of [document.scrollingElement, ...document.querySelectorAll('.shell, .shell .content')]) if (el) el.scrollTop = 0;
          const fronts = [...svg.querySelectorAll('polygon.op-front')].map((p) => ({ id: p.getAttribute('data-front')!, r: p.getBoundingClientRect() }))
            .sort((a, c) => a.r.top - c.r.top);
          const top: typeof fronts = [];
          for (const f of fronts) {
            const y0 = Math.min(...top.map((x) => x.r.top)), y1 = Math.max(...top.map((x) => x.r.bottom));
            if (!top.length || Math.min(y1, f.r.bottom) - Math.max(y0, f.r.top) > 0.5 * Math.min(y1 - y0, f.r.height)) top.push(f);
          }
          const ids = new Set(top.map((f) => f.id));
          const sizesOf = [...svg.querySelectorAll('g.op-size')].filter((g) => ids.has(g.getAttribute('data-size-front')!));
          const rowBottom = Math.max(...top.map((f) => f.r.bottom), ...sizesOf.map((g) => g.getBoundingClientRect().bottom));
          const bar = document.querySelector('.shell .actionbar');
          const box = document.querySelector('.shell .content')!.getBoundingClientRect();
          const barTop = Math.min(innerHeight, box.bottom, bar ? bar.getBoundingClientRect().top : innerHeight);
          return { code: of('text.op-code'), size: of('g.op-size text'), fronts: svg.querySelectorAll('polygon.op-front').length, overflow,
            topRow: { fronts: top.length, sizes: sizesOf.length, bottom: rowBottom, barTop }, width: svg.getBoundingClientRect().width,
            rowSpread: rows.map((r) => Math.max(...r.fs) - Math.min(...r.fs)), drawn: svg.viewBox.baseVal.width * k / inner,
            twoLines: svg.querySelectorAll('g.op-size[data-size-lines="2"]').length };
        });
        expect(px.overflow, `${size.width}×${size.height}: codes past their box`).toEqual([]);
        for (const d of px.rowSpread) expect(d, `${size.width}×${size.height}: one size per row`).toBeLessThan(0.05);
        if (size.height <= 520) {
          // owner's eye F3 → F3b: sideways the drawing takes the card's width only while the top row still fits: the whole
          // top row (fronts, codes and every size) ends above the bottom bar on the first view; it is as wide as that allows
          expect(px.topRow.sizes, `${size.width}×${size.height}: a size on every top-row front`).toBe(px.topRow.fronts);
          expect(px.topRow.bottom, `${size.width}×${size.height}: top row ends above the bottom bar`).toBeLessThanOrEqual(px.topRow.barTop);
          if (px.drawn < 0.95) expect(px.topRow.barTop - px.topRow.bottom, `${size.width}×${size.height}: capped no more than needed`).toBeLessThanOrEqual(16);
          expect(px.twoLines, `${size.width}×${size.height}: sizes on one line`).toBe(0);
        }
        expect(px.code.length, `${size.width}×${size.height}: a code on every front`).toBe(px.fronts);
        expect(Math.min(...px.code), `${size.width}×${size.height}: front codes ${JSON.stringify(px.code)}`).toBeGreaterThanOrEqual(11 - 0.01);
        expect(px.size.length, `${size.width}×${size.height}: sizes shown`).toBeGreaterThan(0);
        expect(Math.min(...px.size), `${size.width}×${size.height}: sizes ${JSON.stringify(px.size)}`).toBeGreaterThanOrEqual(11 - 0.01);
        console.log(`openings labels ${size.width}x${size.height}: codes ≥ ${Math.min(...px.code).toFixed(1)} px, sizes ≥ ${Math.min(...px.size).toFixed(1)} px, ${await page.locator('svg.op-svg g.op-size').count()} of ${px.fronts} fronts with a size, ${px.twoLines} on two lines, drawing ${Math.round(px.drawn * 100)} % of the card (${Math.round(px.width)} px), top row ${px.topRow.fronts} fronts ends ${Math.round(px.topRow.bottom)} / bar ${Math.round(px.topRow.barTop)} px`);
        if (SHOTS) await page.screenshot({ path: join(SHOTS, `openings_${size.width < 600 || size.height <= 520 ? 'phone_' : ''}${size.width}x${size.height}_${lang}.png`) });
      }
      await page.setViewportSize({ width: 1366, height: 1024 });
    });

    test('9. T-050 F3b (owner\'s eye): 7 photos on an upright phone – the photo tabs wrap, ≥ 44 px, and never crowd or cover the counts beside them', async () => {
      // 5 more synthetic photos, each given photo 1\'s map through the editor\'s own save (no automatic map, $0)
      const m = await engineMap(photos[0]!);
      const bytes = readFileSync(PHOTO);
      for (let i = 0; i < 5; i++) {
        const u = await page.request.post(`${API}/projects/${job}/photos?request_id=${randomUUID()}&allow_small=false`,
          { headers: { ...auth, 'Content-Type': 'image/jpeg' }, data: bytes });
        expect(u.status()).toBeLessThan(300);
        const id = ((await u.json()) as { photo_id: string }).photo_id;
        const put = await page.request.put(`${API}/photos/${id}/map`, { headers: auth, data: { map: m.map, base_version: null, openings_signed: true } });
        expect(put.status(), 'map saved').toBeLessThan(300);
      }
      await page.setViewportSize({ width: 390, height: 844 });
      await page.reload();
      if (lang === 'en') await page.getByRole('button', { name: exact(msg('he', 'lang.other')) }).click();
      const tabs = page.getByRole('tablist').getByRole('tab');
      await expect(tabs).toHaveCount(7);
      await expect(page.locator('.tabs .op-counts .chip').first()).toBeVisible();
      await page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => r(null)))));
      const row = await page.getByRole('tablist').evaluate((el) => {
        const box = (e: Element) => { const r = e.getBoundingClientRect(); return { x: r.left, y: r.top, width: r.width, height: r.height, right: r.right }; };
        const items = [...el.querySelectorAll('[role=tab], .op-counts .chip')].map((e) => ({ what: e.textContent ?? '', ...box(e) }));
        return { items, vw: document.documentElement.clientWidth, doc: document.documentElement.scrollWidth };
      });
      for (const it of row.items) {
        expect(it.x, `${it.what}: inside the screen`).toBeGreaterThanOrEqual(0);
        expect(it.right, `${it.what}: inside the screen`).toBeLessThanOrEqual(row.vw);
      }
      const tabBoxes = row.items.slice(0, 7);
      for (const b of tabBoxes) expect(b.height, `${b.what}: tab height`).toBeGreaterThanOrEqual(44);
      // no two items overlap (crowding / covering), with a gap of at least 4 px between neighbours on a line
      for (let i = 0; i < row.items.length; i++) for (let j = i + 1; j < row.items.length; j++) {
        const a = row.items[i]!, b = row.items[j]!;
        const overlapX = Math.min(a.right, b.right) - Math.max(a.x, b.x), overlapY = Math.min(a.y + a.height, b.y + b.height) - Math.max(a.y, b.y);
        expect(overlapX > -4 && overlapY > 0, `${a.what} / ${b.what} crowd or overlap`).toBe(false);
      }
      expect(row.doc, 'no sideways scroll').toBeLessThanOrEqual(row.vw);
      console.log(`openings 7 photos 390x844 ${lang}: ${new Set(row.items.map((x) => Math.round(x.y))).size} line(s) of tabs + counts, tabs ${Math.min(...tabBoxes.map((b) => b.height)).toFixed(0)} px high`);
      if (SHOTS) await page.screenshot({ path: join(SHOTS, `openings_phone_390x844_7photos_${lang}.png`) });
      await page.setViewportSize({ width: 1366, height: 1024 });
    });
  });
}
