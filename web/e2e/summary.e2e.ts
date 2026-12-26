// T-122 (D-276 b, D-277): the carpenter's summary bar and the turn-sideways hint, and the sim's model / colour chips,
// in a real browser on the local engine (fake login, fake map + render providers, $0, synthetic kitchen only).
//   Carpenter: the bar is on the map, preview and quote screens with the same count (the quote's own text), not on the
//   job list or the customer's estimate; a tap opens the quote's list; it never covers the preview picture and the
//   picture keeps its size rule (62dvh or the full width); hidden on a sideways phone. The hint shows on an upright
//   phone only, closes with one tap and stays closed for the visit (reload, other screens); never on a tablet.
//   Sim: two chips under the picture name the chosen model and colour and follow a change; the hint on an upright phone
//   above the picture and in the full-screen view, closed once = closed everywhere; never on a tablet.
// Screenshots for the owner's eye go to RULER_E2E_SHOTS/T-122 when set.
import { randomUUID } from 'node:crypto';
import { mkdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { expect, test, type BrowserContext, type Page } from '@playwright/test';
import {
  API, BASE, cspGuard, DEVICE_TZ, emailLogin, exact, firstLoginSetup, knownUser, LANGS, LOCALE, msg, openLogin, PHOTO, PIN, pinClock,
  typePin, USERS, watchCsp, type Lang,
} from './helpers';

const SHOTS = process.env.RULER_E2E_SHOTS ?? '';
const CODE = process.env.RULER_E2E_SIM_CODE!;
const WIDTH: Record<Lang, string> = { he: '600', en: '24' };   // the scale front's real width (mm / inches)
/** r2 (owner's eye): scrolled to the end, nothing of `what` lies under the bar. */
/** r3 (owner's eye): the first view, not scrolled: no button of `what` overlaps the bar, and `whole` is fully on screen. */
async function firstViewClear(page: Page, what: string, whole: string) {
  await page.evaluate(() => { for (const s of ['.shell', '.shell .content']) { const e = document.querySelector(s); if (e) e.scrollTop = 0; } });
  await page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => r(null)))));
  const vh = page.viewportSize()!.height;
  const bar = await page.locator('[data-summary-bar]').evaluate((e) => { const r = e.getBoundingClientRect(); return { top: r.top, bottom: r.bottom }; });
  const boxes = await page.locator(what).evaluateAll((els) => els.map((e) => { const r = e.getBoundingClientRect(); return { top: r.top, bottom: r.bottom }; }));
  expect(boxes.length, what).toBeGreaterThan(0);
  for (const b of boxes) expect(b.bottom <= bar.top + 0.5 || b.top >= bar.bottom - 0.5, `${what} not under the bar in the first view`).toBe(true);
  const w = (await page.locator(whole).boundingBox())!;
  expect(w.y, `${whole} on screen`).toBeGreaterThanOrEqual(0);
  expect(w.y + w.height, `${whole} whole in the first view`).toBeLessThanOrEqual(Math.min(vh, bar.top) + 0.5);
}
async function clearOfBar(page: Page, what: string) {
  await page.evaluate(() => { for (const s of ['.shell', '.shell .content']) { const e = document.querySelector(s); if (e) e.scrollTop = e.scrollHeight; } });
  await page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => r(null)))));
  const bar = (await page.locator('[data-summary-bar]').boundingBox())!;
  const boxes = await page.locator(what).evaluateAll((els) => els.map((e) => e.getBoundingClientRect().bottom));
  expect(boxes.length, what).toBeGreaterThan(0);
  for (const bottom of boxes) expect(bottom, `${what} ends above the bar`).toBeLessThanOrEqual(bar.y + 0.5);
}
async function shot(page: Page, name: string) {
  if (!SHOTS) return;
  const dir = join(SHOTS, 'T-122');
  mkdirSync(dir, { recursive: true });
  await page.screenshot({ path: join(dir, `${name}.png`), fullPage: false });
}

for (const lang of LANGS) {
  test.describe(`T-122 carpenter summary bar (${lang})`, () => {
    test.describe.configure({ mode: 'serial' });
    const user = USERS[lang].summary;
    const email = `summary-${lang}@e2e.invalid`;
    const auth = { Authorization: `Bearer fake:${user}` };
    let ctx: BrowserContext;
    let page: Page;
    let job = '';
    let photo = '';
    let count = '';
    let csp: string[] = [];
    const t = (key: string, params?: Record<string, string | number>) => msg(lang, key, params);
    const bar = () => page.locator('[data-summary-bar]');
    const hint = () => page.getByTestId('turn-hint');
    const at = (hash: string) => page.evaluate((h) => { location.hash = h; }, hash);

    test.beforeAll(async ({ browser }) => {
      ctx = await browser.newContext({ baseURL: BASE, locale: LOCALE[lang], timezoneId: DEVICE_TZ[lang], viewport: { width: 1366, height: 1024 } });
      await watchCsp(ctx);
      await pinClock(ctx);
      page = await ctx.newPage();
      csp = cspGuard(page);
    });
    test.afterEach(() => { expect(csp, 'CSP violations').toEqual([]); });
    test.afterAll(async () => { await ctx?.close(); });

    test('1. a job with one synthetic photo and its automatic map; the job list has no bar', async () => {
      await openLogin(page, lang);
      await knownUser(page, email, user);
      await emailLogin(page, lang, email);
      await firstLoginSetup(page, lang, user);
      const r = page.request;
      const p = await r.post(`${API}/projects`, { headers: auth, data: { title: lang === 'he' ? 'מטבח סיכום' : 'Summary kitchen', training_consent: false } });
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
      await at(`#/jobs/${job}/photos`);                      // the list was read at login, before this job existed:
      await expect(page.locator('.topbar')).toBeVisible();   // open it again (a reload would fall back to Hebrew)
      await at('#/jobs');
      await expect(page.getByText(lang === 'he' ? 'מטבח סיכום' : 'Summary kitchen')).toBeVisible();
      await expect(bar()).toHaveCount(0);
    });

    test('2. tablet preview: the bar at the bottom with the quote count; the picture keeps its room; no hint', async () => {
      await at(`#/jobs/${job}/photo/${photo}/preview`);
      await expect(bar()).toBeVisible();
      await expect(bar()).toHaveAttribute('data-count', /^[1-9]\d*$/, { timeout: 30_000 });
      count = (await bar().getAttribute('data-count'))!;
      await expect(page.getByTestId('summary-count')).toHaveText(t('quote.price.inQuote', { n: Number(count) }));
      // no scale yet: the map's count, said to be before the scale (the price screen cannot count it yet)
      await expect(bar()).toHaveAttribute('data-before-scale', 'true');
      await expect(page.getByTestId('summary-note')).toHaveText(`· ${t('shell.summary.beforeScale')}`);
      await expect(page.getByTestId('summary-open')).toContainText(t('shell.summary.list'));
      await expect(bar()).toHaveAttribute('aria-label', t('shell.summary.label'));
      await page.getByRole('button', { name: exact(t('shell.preview.make')) }).click();
      await expect(page.locator('.stage [data-label="preview"]')).toBeVisible({ timeout: 30_000 });
      await expect(page.getByRole('button', { name: exact(t('shell.preview.make')) })).toBeEnabled({ timeout: 30_000 });
      const vp = page.viewportSize()!;
      const b = (await bar().boundingBox())!;
      const img = (await page.locator('.stage img').boundingBox())!;
      const stage = (await page.locator('.stage').boundingBox())!;
      expect(Math.round(b.y + b.height)).toBe(vp.height);                       // at the bottom edge
      expect(b.height).toBeLessThanOrEqual(50);                                  // slim
      expect(img.y + img.height).toBeLessThanOrEqual(b.y + 0.5);                 // never over the picture
      // the picture's own size rule is unchanged: 62dvh high, or the stage's full width when that is less
      expect(Math.min(Math.abs(img.height - 0.62 * vp.height), Math.abs(img.width - stage.width))).toBeLessThan(2);
      await expect(hint()).toHaveCount(0);
      await shot(page, `carpenter-preview-bar-${lang}-1366x1024`);
      // r2: scrolled to the end, the swatch card (its buttons and the line under "Align fronts") ends above the bar
      await clearOfBar(page, '.content .card, .content .card button, .content .card .muted');
    });

    test('3. the map screen shows the same bar (dark); a tap opens the quote with the bar; the estimate has none', async () => {
      await at(`#/jobs/${job}/photo/${photo}/map`);
      await expect(bar()).toBeVisible({ timeout: 30_000 });
      await expect(bar()).toHaveAttribute('data-count', count);
      await shot(page, `carpenter-map-bar-${lang}-1366x1024`);
      await page.getByTestId('summary-open').click();
      // r2 (owner's eye): the shots wait for the loaded screen. A calculated quote opens on the scale step while the
      // photo has no scale (the price screen is not reachable before one): the bar says "before scale"
      await expect(page).toHaveURL(new RegExp(`#/jobs/${job}/quote/scale$`));
      await expect(page.getByRole('heading', { name: exact(t('quote.scale.step1')) })).toBeVisible();
      await expect(page.locator('svg.scale-svg polygon[data-front]').first()).toBeAttached();
      await expect(page.locator('.spin')).toHaveCount(0);
      await expect(bar()).toHaveAttribute('data-count', count);
      await expect(bar()).toHaveAttribute('data-before-scale', 'true');
      await expect(page.getByTestId('summary-note')).toBeVisible();
      await shot(page, `carpenter-quote-scale-bar-${lang}-1366x1024`);
      // the scale set: the loaded price screen and the bar show the same number, with no note
      await expect(page.getByText(t('quote.scale.none'))).toBeVisible();
      await expect(page.locator('svg.scale-svg image')).toBeAttached();
      // the photo may still be laying out: tap the front again until it is chosen
      await expect(async () => {
        await page.locator('svg.scale-svg polygon[data-front]').first().click({ force: true });
        await expect(page.getByText(t('quote.scale.none'))).toHaveCount(0, { timeout: 2_000 });
      }).toPass({ timeout: 20_000 });
      const width = page.locator('aside [data-scale-step="1"] .field input').first();
      await width.fill(WIDTH[lang]);
      await width.press('Tab');
      await page.getByRole('button', { name: exact(t('quote.scale.next')) }).click();
      await expect(page).toHaveURL(new RegExp(`#/jobs/${job}/quote/price$`));
      await typePin(page, PIN);
      // loaded = the price band and the action bar are drawn (the button itself waits for a material price, not set
      // on this fresh account)
      await expect(page.locator('.private-band')).toBeVisible();
      await expect(page.getByRole('button', { name: exact(t('quote.price.showCustomer')) })).toBeVisible();
      const row = page.locator('[data-quote-list] .li.static .t').first();
      await expect(row).toBeVisible();
      await expect(page.locator('.spin')).toHaveCount(0);
      await expect(bar()).not.toHaveAttribute('data-before-scale', 'true');
      await expect(page.getByTestId('summary-note')).toHaveCount(0);
      const shown = await row.innerText();
      await expect(page.getByTestId('summary-count')).toHaveText(shown);
      expect(shown).toBe(t('quote.price.inQuote', { n: Number(await bar().getAttribute('data-count')) }));
      await shot(page, `carpenter-quote-bar-${lang}-1366x1024`);
      await clearOfBar(page, '.quote-screen > .content button, .quote-screen > .actionbar button');
      await at(`#/jobs/${job}/quote/estimate`);
      await expect(page).toHaveURL(/quote\/estimate/);
      await expect(page.locator('.quote-screen')).toBeVisible();
      await expect(bar()).toHaveCount(0);
    });

    test('4. tablet upright: no hint; upright phone: the hint above the picture, closed for the visit', async () => {
      await page.setViewportSize({ width: 1024, height: 1366 });
      await at(`#/jobs/${job}/photo/${photo}/preview`);
      await expect(bar()).toBeVisible();
      await expect(hint()).toHaveCount(0);
      await page.setViewportSize({ width: 390, height: 844 });
      await expect(hint()).toBeVisible();
      await expect(hint()).toContainText(t('turnHint.text'));
      const h = (await hint().boundingBox())!;
      const stage = (await page.locator('.stage').boundingBox())!;
      expect(h.y + h.height).toBeLessThanOrEqual(stage.y + 0.5);                 // above the picture, not over it
      const close = page.getByRole('button', { name: exact(t('turnHint.close')) });
      const cb = (await close.boundingBox())!;
      expect(Math.min(cb.width, cb.height)).toBeGreaterThanOrEqual(44);
      // r3: the first view as the owner sees it: "Show the preview" whole and nothing under the bar (it is in the page flow)
      await expect(page.locator('.content .card .btn-primary')).toBeVisible();
      await firstViewClear(page, '.content button', '.content .card .btn-primary');
      await shot(page, `carpenter-preview-hint-${lang}-390x844`);
      await close.click();
      await expect(hint()).toHaveCount(0);
      await page.reload();
      await expect(page.locator('.stage')).toBeVisible({ timeout: 30_000 });
      await expect(hint()).toHaveCount(0);
      await expect(bar()).toBeVisible();
      // r2 (owner's eye): scrolled to the end, "Show the preview" and every other button of the card are clear of the bar
      await expect(page.locator('.content .card .btn-primary')).toBeVisible();
      await clearOfBar(page, '.content .card button');
      // sideways phone: no hint and no bar (the picture gets the room; the quote keeps two slim bars)
      await page.setViewportSize({ width: 844, height: 390 });
      await expect(bar()).toBeHidden();
      await page.setViewportSize({ width: 1366, height: 1024 });
    });
  });

  test(`T-122 sim chips and the hint (${lang})`, async ({ browser }) => {
    const context = await browser.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true, acceptDownloads: true });
    const page = await context.newPage();
    await pinClock(page);
    const csp: string[] = [];
    page.on('console', (m) => { if (/Content Security Policy/i.test(m.text())) csp.push(m.text()); });
    const cfg = (await (await page.request.get(`${API}/sim/demo`, { headers: { 'X-Sim-Code': CODE } })).json()) as
      { models: { code: string; name: Record<Lang, string> }[]; colours: { code: string; name: Record<Lang, string> }[] };
    await page.goto('/s/demo');
    await page.getByTestId('sim-code').fill(CODE);
    await page.getByTestId('sim-code-go').click();
    await expect(page.getByTestId('sim-headline')).toBeVisible();
    if (lang === 'en') await page.getByTestId('sim-lang').click();
    await page.getByTestId('sim-start').click();
    await page.getByTestId('sim-file').setInputFiles(PHOTO);
    await page.getByTestId('sim-agree').click();
    await expect(page.getByTestId('sim-after')).toBeVisible({ timeout: 60_000 });

    // chips under the picture, named after the pressed model and colour
    const chips = page.getByTestId('sim-chips');
    await expect(chips).toBeVisible();
    await expect(chips).toHaveAttribute('aria-label', msg(lang, 'sim.result.chosen'));
    const pressed = async (id: string) => page.getByTestId(id).locator('[aria-pressed="true"]').locator('.font-mono').innerText();
    const name = (list: { code: string; name: Record<Lang, string> }[], code: string) => list.find((x) => x.code === code)!.name[lang];
    const check = async () => {
      const m = await pressed('sim-models'), c = await pressed('sim-colours');
      await expect(page.getByTestId('sim-chip-model')).toHaveAttribute('data-code', m);
      await expect(page.getByTestId('sim-chip-model')).toContainText(name(cfg.models, m));
      await expect(page.getByTestId('sim-chip-colour')).toHaveAttribute('data-code', c);
      await expect(page.getByTestId('sim-chip-colour')).toContainText(name(cfg.colours, c));
    };
    await check();
    const pic = (await page.getByTestId('sim-picture').boundingBox())!;
    const cb = (await chips.boundingBox())!;
    expect(cb.y).toBeGreaterThanOrEqual(pic.y + pic.height - 0.5);              // under the picture, not over it
    expect(Math.round(pic.width)).toBe(390);                                     // picture first: edge to edge upright
    const over = await page.getByTestId('sim-root').evaluate((el) => el.scrollWidth - el.clientWidth);
    expect(over).toBeLessThanOrEqual(1);

    // the hint: above the picture on an upright phone
    const hint = page.getByTestId('turn-hint');
    await expect(hint).toBeVisible();
    await expect(hint).toContainText(msg(lang, 'turnHint.text'));
    expect((await hint.boundingBox())!.y + (await hint.boundingBox())!.height).toBeLessThanOrEqual(pic.y + 0.5);
    await shot(page, `sim-result-chips-hint-${lang}-390x844`);
    // a tablet never shows it (nothing closed yet); upright phone again: back
    await page.setViewportSize({ width: 1366, height: 1024 });
    await expect(page.getByTestId('sim-chips')).toBeVisible();
    await expect(hint).toHaveCount(0);
    await shot(page, `sim-result-chips-${lang}-1366x1024`);
    await page.setViewportSize({ width: 1024, height: 1366 });
    await expect(hint).toHaveCount(0);
    await page.setViewportSize({ width: 390, height: 844 });
    await expect(hint).toBeVisible();
    // the full-screen view has it too, in a row of its own above the picture
    await page.getByTestId('sim-full-open').click();
    await expect(page.getByTestId('sim-full')).toBeVisible();
    const fullHint = page.getByTestId('sim-full').getByTestId('turn-hint');
    await expect(fullHint).toBeVisible();
    expect((await fullHint.boundingBox())!.y + (await fullHint.boundingBox())!.height)
      .toBeLessThanOrEqual((await page.getByTestId('sim-full-stage').boundingBox())!.y + 0.5);
    await shot(page, `sim-full-hint-${lang}-390x844`);
    // closed there = closed everywhere for the visit
    await page.getByTestId('sim-full').getByRole('button', { name: exact(msg(lang, 'turnHint.close')) }).click();
    await expect(page.getByTestId('turn-hint')).toHaveCount(0);
    await page.getByTestId('sim-full-close').click();
    await expect(page.getByTestId('turn-hint')).toHaveCount(0);

    // a change of colour and model: the chips follow
    await page.getByTestId('sim-colours').getByRole('button').nth(2).click();
    await page.getByTestId('sim-models').getByRole('button').nth(1).click();
    await check();
    await expect(page.getByTestId('turn-hint')).toHaveCount(0);                   // still closed after the changes
    expect(csp).toEqual([]);
    await context.close();
  });
}
