// T-073: the maker-site simulator (/s/demo) in a real browser: access code, landing, photo upload (synthetic kitchen),
// automatic map, colour switch with before / after, save with watermark, the lead form, the fallback gallery.
// Hebrew and English, phone 390 × 844 and 844 × 390, tablet 1366 × 1024. The access code is this run's fake value
// (scripts/e2e.mjs). Owner's-eye screenshots go to RULER_E2E_SHOTS when set (synthetic kitchen only).
import { mkdirSync } from 'node:fs';
import { join } from 'node:path';
import { expect, test, type Page } from '@playwright/test';
import { API, exact, LANGS, msg, PHOTO, pinClock, type Lang } from './helpers';

const CODE = process.env.RULER_E2E_SIM_CODE!;
const SHOTS = process.env.RULER_E2E_SHOTS;
const SIZES = [{ w: 390, h: 844 }, { w: 844, h: 390 }, { w: 1366, h: 1024 }] as const;

async function shot(page: Page, lang: Lang, w: number, h: number, name: string) {
  if (!SHOTS) return;
  const dir = join(SHOTS, 'T-073');
  mkdirSync(dir, { recursive: true });
  await page.screenshot({ path: join(dir, `sim-${lang}-${w}x${h}-${name}.png`), fullPage: false });
}

async function makerName(page: Page, lang: Lang): Promise<string> {
  const r = await page.request.get(`${API}/sim/demo`, { headers: { 'X-Sim-Code': CODE } });
  expect(r.status()).toBe(200);
  expect(r.headers()['x-robots-tag']).toBe('noindex, nofollow');
  return ((await r.json()) as { name: Record<Lang, string> }).name[lang];
}

/** Owner's eye F5: "before" sits at the reading start (right in Hebrew, left in English), the range fills from there,
 * and at value v the divider is v % in from that side. */
async function sliderReadsFromTheStart(page: Page, lang: Lang, v: number) {
  const box = (await page.getByTestId('sim-before-after').locator('div').first().boundingBox())!;
  const before = (await page.getByTestId('sim-before-label').boundingBox())!;
  const after = (await page.getByTestId('sim-after-label').boundingBox())!;
  const divider = (await page.getByTestId('sim-divider').boundingBox())!;
  await expect(page.getByTestId('sim-before-label')).toHaveText(msg(lang, 'sim.result.before'));
  if (lang === 'he') expect(before.x).toBeGreaterThan(after.x); else expect(before.x).toBeLessThan(after.x);
  const fromStart = lang === 'he' ? box.x + box.width - divider.x - divider.width / 2 : divider.x + divider.width / 2 - box.x;
  expect(Math.abs(fromStart / box.width * 100 - v)).toBeLessThan(2);
  const dir = await page.getByTestId('sim-slider').evaluate((el) => getComputedStyle(el).direction);
  expect(dir).toBe(lang === 'he' ? 'rtl' : 'ltr');
}

/** Nothing wider than the screen: no sideways page scroll (owner's eye A10). */
async function noSideScroll(page: Page) {
  const over = await page.getByTestId('sim-root').evaluate((el) => el.scrollWidth - el.clientWidth);
  expect(over).toBeLessThanOrEqual(1);
}

/** `tryWrong`: one wrong code first (once per run: wrong codes from one address lock it out after 10). */
async function enter(page: Page, lang: Lang, tryWrong = false, maker = 'demo') {
  await page.goto(`/s/${maker}`);
  await expect(page.locator('meta[name="robots"]')).toHaveAttribute('content', 'noindex, nofollow');
  await expect(page.getByRole('heading', { name: exact(msg('he', 'sim.code.title')) })).toBeVisible();
  if (tryWrong) {
    await page.getByTestId('sim-code').fill('wrong-code-e2e');
    await page.getByTestId('sim-code-go').click();
    await expect(page.getByTestId('sim-code-error')).toHaveText(msg('he', 'reason.SIM_CODE'));
  }
  await page.getByTestId('sim-code').fill(CODE);
  await page.getByTestId('sim-code-go').click();
  await expect(page.getByTestId('sim-headline')).toBeVisible();
  if (lang === 'en') await page.getByTestId('sim-lang').click();
  await expect(page.locator('html')).toHaveAttribute('dir', lang === 'he' ? 'rtl' : 'ltr');
}

for (const lang of LANGS) {
  for (const { w, h } of SIZES) {
    test(`simulator flow ${lang} ${w}x${h}`, async ({ browser }) => {
      const context = await browser.newContext({ viewport: { width: w, height: h }, hasTouch: w < 1000, acceptDownloads: true });
      const page = await context.newPage();
      await pinClock(page);
      const csp: string[] = [];
      page.on('console', (m) => { if (/Content Security Policy/i.test(m.text())) csp.push(m.text()); });
      const name = await makerName(page, lang);
      await enter(page, lang, lang === 'he' && w === 390);
      await expect(page.getByTestId('sim-headline')).toHaveText(msg(lang, 'sim.landing.headline', { maker: name }));
      await noSideScroll(page);
      await shot(page, lang, w, h, '1-landing');

      await page.getByTestId('sim-start').click();
      await expect(page.getByRole('heading', { name: exact(msg(lang, 'sim.upload.title')) })).toBeVisible();
      await expect(page.getByTestId('sim-notice')).toHaveText(msg(lang, 'sim.upload.notice'));
      await expect(page.locator('[data-privacy-tip]')).toHaveText(msg(lang, 'sim.upload.tip4'));   // T-117 (D-270)
      await expect(page.getByTestId('sim-agree')).toBeDisabled();
      await page.getByTestId('sim-file').setInputFiles(PHOTO);
      await expect(page.getByRole('button', { name: msg(lang, 'sim.upload.remove', { n: 1 }) })).toBeVisible();
      await noSideScroll(page);
      await shot(page, lang, w, h, '2-upload');
      await page.getByTestId('sim-agree').click();

      // the result: before / after, the strips; no numbers, no prices
      await expect(page.getByTestId('sim-after')).toBeVisible({ timeout: 60_000 });
      await expect(page.getByTestId('sim-models').getByRole('button')).toHaveCount(4);
      await expect(page.getByTestId('sim-colours').getByRole('button')).toHaveCount(6);
      const text = await page.getByTestId('sim-root').innerText();
      expect(text).not.toMatch(/\u20aa|\$|price|מחיר/i);
      await noSideScroll(page);
      await shot(page, lang, w, h, '3-result');

      // a colour switch paints again; a model switch only changes the codes
      const firstAfter = await page.getByTestId('sim-after').getAttribute('src');
      const firstColour = page.getByTestId('sim-colours').locator('[aria-pressed="true"]');
      const firstCode = (await firstColour.locator('span[dir="ltr"]').innerText()).trim();
      const renderAsks: string[] = [];
      page.on('request', (q) => { if (q.method() === 'POST' && /\/sim\/[^/]+\/renders$/.test(q.url())) renderAsks.push(q.url()); });
      await page.getByTestId('sim-colours').getByRole('button').nth(4).click();
      await expect(page.getByTestId('sim-after')).not.toHaveAttribute('src', firstAfter ?? '', { timeout: 30_000 });
      await expect(page.getByTestId('sim-busy')).toHaveCount(0);
      expect(renderAsks).toHaveLength(1);
      // T-134: back to the first colour is instant: the same picture, no band, nothing asked of the engine
      await page.getByTestId('sim-colours').getByRole('button', { name: new RegExp(firstCode) }).click();
      await expect(page.getByTestId('sim-after')).toHaveAttribute('src', firstAfter ?? '', { timeout: 2_000 });
      await expect(page.getByTestId('sim-busy')).toHaveCount(0);
      await shot(page, lang, w, h, '4a-back');
      await page.getByTestId('sim-colours').getByRole('button').nth(4).click();
      await expect(page.getByTestId('sim-after')).not.toHaveAttribute('src', firstAfter ?? '', { timeout: 2_000 });
      expect(renderAsks).toHaveLength(1);
      await page.getByTestId('sim-models').getByRole('button').nth(1).click();
      await expect(page.getByTestId('sim-models').getByRole('button').nth(1)).toHaveAttribute('aria-pressed', 'true');
      await page.getByTestId('sim-slider').fill('20');
      await sliderReadsFromTheStart(page, lang, 20);
      await shot(page, lang, w, h, '4-switched');

      // save: no share sheet in the test browser → a download with the codes in its name
      const dl = page.waitForEvent('download');
      await page.getByTestId('sim-save').click();
      expect((await dl).suggestedFilename()).toBe('demo-Q205-P402.jpg');

      // the lead form: nothing sent until every field is right; marketing stays unticked
      await page.getByTestId('sim-send').click();
      await expect(page.getByRole('heading', { name: exact(msg(lang, 'sim.lead.title')) })).toBeVisible();
      await expect(page.getByTestId('sim-marketing')).not.toBeChecked();
      await expect(page.getByTestId('sim-privacy')).not.toBeChecked();
      await page.getByTestId('sim-lead-send').click();
      for (const f of ['firstName', 'contact', 'region', 'privacy']) await expect(page.getByText(msg(lang, `sim.lead.fix.${f}`))).toBeVisible();
      await noSideScroll(page);
      await shot(page, lang, w, h, '5-lead');
      await page.getByTestId('sim-first-name').fill('Synth');
      await page.getByTestId('sim-contact').fill('synthetic@example.test');
      await page.getByTestId('sim-region-north').click();
      await page.getByTestId('sim-privacy').check();
      await page.getByTestId('sim-lead-send').click();
      await expect(page.getByTestId('sim-sent')).toBeVisible();
      await shot(page, lang, w, h, '6-sent');
      expect(csp).toEqual([]);
      await context.close();
    });
  }

  test(`simulator gallery ${lang}`, async ({ browser }) => {
    const context = await browser.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true });
    const page = await context.newPage();
    await pinClock(page);
    await enter(page, lang);
    await page.getByTestId('sim-examples').click();
    await expect(page.getByTestId('sim-gallery')).toBeVisible();
    await expect(page.getByTestId('sim-after')).toBeVisible();
    await expect(page.getByTestId('sim-gallery-colours').getByRole('button')).toHaveCount(2);
    await page.getByTestId('sim-gallery-colours').getByRole('button').nth(1).click();
    await expect(page.getByTestId('sim-gallery-colours').getByRole('button').nth(1)).toHaveAttribute('aria-pressed', 'true');
    await noSideScroll(page);
    await shot(page, lang, 390, 844, '7-gallery');
    await context.close();
  });
}

// D-236 / CTO 2026-12-24: the Formex demo maker: its own page, opens on AC09, never a price; noindex. T-141 (D-301): 14
// colours (AC07, AC11 hidden; AC15 / AC16 / AC17 / AC18 have no picture: hex chips) and three designs (flat, Shaker,
// Handleless).
// Its logo and swatch pictures are local demo files (git-ignored): without them the page shows the name and hex chips.
for (const lang of LANGS) {
  for (const { w, h } of [SIZES[0], SIZES[2]]) {
    test(`simulator formex ${lang} ${w}x${h}`, async ({ browser }) => {
      const context = await browser.newContext({ viewport: { width: w, height: h }, hasTouch: w < 1000 });
      const page = await context.newPage();
      await pinClock(page);
      const r = await page.request.get(`${API}/sim/formex`, { headers: { 'X-Sim-Code': CODE } });
      expect(r.status()).toBe(200);
      expect(r.headers()['x-robots-tag']).toBe('noindex, nofollow');
      const cfg = (await r.json()) as { colours: { code: string; image: string | null }[]; models: { profile: string }[] };
      for (const hidden of ['AC07', 'AC11']) expect(cfg.colours.map((c) => c.code)).not.toContain(hidden);
      expect(cfg.colours).toHaveLength(14);
      expect(cfg.colours.filter((c) => ['AC15', 'AC16', 'AC17', 'AC18'].includes(c.code)).map((c) => c.image)).toEqual([null, null, null, null]);
      expect(cfg.models.map((m) => m.profile)).toEqual(['flat', 'frame', 'handleless']);
      await enter(page, lang, false, 'formex');
      await noSideScroll(page);
      await formexShot(page, lang, w, h, '1-landing');
      await page.getByTestId('sim-start').click();
      await page.getByTestId('sim-file').setInputFiles(PHOTO);
      await page.getByTestId('sim-agree').click();
      await expect(page.getByTestId('sim-after')).toBeVisible({ timeout: 60_000 });
      await expect(page.getByTestId('sim-colours').getByRole('button')).toHaveCount(14);
      await expect(page.getByTestId('sim-models').getByRole('button')).toHaveCount(3);
      await everyChipWhole(page);
      await expect(page.getByTestId('sim-colours').getByRole('button', { name: /AC09/ })).toHaveAttribute('aria-pressed', 'true');
      await expect(page.getByTestId('sim-save')).toBeEnabled({ timeout: 30_000 });          // AC09's render is in
      await formexShot(page, lang, w, h, '2-result-AC09');
      if (w > h) {                    // T-141 owner's eye r2: on the landscape tablet both buttons are whole without scrolling
        for (const id of ['sim-save', 'sim-send']) {
          const b = await page.getByTestId(id).boundingBox();
          expect(b, id).not.toBeNull();
          expect(b!.y + b!.height, `${id} bottom edge`).toBeLessThanOrEqual(h);
        }
      }
      const text = await page.getByTestId('sim-root').innerText();
      for (const hidden of ['AC07', 'AC11']) expect(text).not.toContain(hidden);
      expect(text).not.toMatch(/\u20aa|\$|price|מחיר/i);
      await page.getByTestId('sim-colours').getByRole('button', { name: /AC02/ }).click();
      await expect(page.getByTestId('sim-colours').getByRole('button', { name: /AC02/ })).toHaveAttribute('aria-pressed', 'true');
      await expect(page.getByTestId('sim-save')).toBeEnabled({ timeout: 30_000 });
      await page.getByTestId('sim-slider').fill('30');
      await sliderReadsFromTheStart(page, lang, 30);
      await noSideScroll(page);
      await formexShot(page, lang, w, h, '3-result-AC02');
      // T-141: the new designs and the drawn chips (AC15 / AC17 / AC18 at the strip's end)
      await page.getByTestId('sim-models').getByRole('button').nth(1).click();
      await expect(page.getByTestId('sim-models').getByRole('button').nth(1)).toHaveAttribute('aria-pressed', 'true');
      await expect(page.getByTestId('sim-save')).toBeEnabled({ timeout: 30_000 });
      await page.getByTestId('sim-colours').getByRole('button', { name: /AC17/ }).click();
      await expect(page.getByTestId('sim-colours').getByRole('button', { name: /AC17/ })).toHaveAttribute('aria-pressed', 'true');
      await expect(page.getByTestId('sim-save')).toBeEnabled({ timeout: 30_000 });
      await page.getByTestId('sim-models').scrollIntoViewIfNeeded();
      await noSideScroll(page);
      await formexShot(page, lang, w, h, '4-shaker-AC17');
      await context.close();
    });
  }
}

// Owner's eye Q1: Hebrew at 1366 × 1024 (tablet layout). The text in the page is the messages' text, letter for letter,
// and nothing on the page mirrors or overrides the text direction (transform with a negative scale, bidi-override).
for (const maker of ['demo', 'formex']) {
  test(`simulator Hebrew at 1366x1024 reads as written (${maker})`, async ({ browser }) => {
    const context = await browser.newContext({ viewport: { width: 1366, height: 1024 } });
    const page = await context.newPage();
    await pinClock(page);
    await enter(page, 'he', false, maker);
    const r = await page.request.get(`${API}/sim/${maker}`, { headers: { 'X-Sim-Code': CODE } });
    const name = ((await r.json()) as { name: Record<Lang, string> }).name.he;
    await expect(page.getByTestId('sim-headline')).toHaveText(msg('he', 'sim.landing.headline', { maker: name }));
    await page.getByTestId('sim-start').click();
    await page.getByTestId('sim-file').setInputFiles(PHOTO);
    await page.getByTestId('sim-agree').click();
    await expect(page.getByTestId('sim-save')).toBeEnabled({ timeout: 60_000 });
    for (const key of ['sim.result.models', 'sim.result.colours']) {
      await expect(page.getByText(msg('he', key), { exact: true })).toBeVisible();
    }
    await expect(page.getByTestId('sim-save')).toHaveText(msg('he', 'sim.result.save'));
    await expect(page.getByTestId('sim-send')).toHaveText(msg('he', 'sim.result.send'));
    await expect(page.getByTestId('sim-before-label')).toHaveText(msg('he', 'sim.result.before'));
    const mirrored = await page.evaluate(() => [...document.querySelectorAll('*')].filter((el) => {
      const cs = getComputedStyle(el);
      const m = cs.transform.match(/^matrix\(([^,]+),/);
      return (m && Number(m[1]) < 0) || /override|isolate-override/.test(cs.unicodeBidi) || cs.scale.startsWith('-');
    }).map((el) => el.tagName + (el.getAttribute('data-testid') ? '#' + el.getAttribute('data-testid') : '')));
    expect(mirrored).toEqual([]);
    expect(await page.locator('html').getAttribute('dir')).toBe('rtl');
    if (SHOTS) {
      const dir = join(SHOTS, 'T-073');
      mkdirSync(dir, { recursive: true });
      await page.screenshot({ path: join(dir, `rtl-check-he-1366x1024-${maker}.png`) });
    }
    await context.close();
  });
}

// T-109 (T-073 phone note): at 390 the colour strip scrolls sideways; the selected chip is brought fully into view on
// open (Formex opens on AC09, near the strip's end) and after a change (a tap on a chip cut at the strip's edge).
// Hebrew (RTL) and English. Owner's-eye shots in RULER_E2E_SHOTS/T-109 (synthetic kitchen only).
async function chipShot(page: Page, lang: Lang, name: string) {
  if (!SHOTS) return;
  const dir = join(SHOTS, 'T-109');
  mkdirSync(dir, { recursive: true });
  await page.screenshot({ path: join(dir, `chip-${lang}-390-${name}.png`), fullPage: false });
}

/** How far the chip sticks out of its strip's visible box (0 = fully in view), and the middle of its visible part. */
/** T-141: every model and colour chip of the Formex result is whole in view (its strip and the window). */
async function everyChipWhole(page: Page) {
  for (const [id, n] of [['sim-models', 3], ['sim-colours', 14]] as const) {
    const outs = await page.getByTestId(id).evaluate((box) => [...box.querySelectorAll<HTMLElement>('button')].map((el) => {
      const r = el.getBoundingClientRect(), s = box.getBoundingClientRect();
      return Math.max(0, s.left - r.left) + Math.max(0, r.right - s.right) + Math.max(0, -r.left) + Math.max(0, r.right - window.innerWidth);
    }));
    expect(outs, id).toHaveLength(n);
    expect(Math.max(...outs), `${id}: a chip cut at an edge`).toBeLessThanOrEqual(1);
  }
  await noSideScroll(page);
}

async function chipOut(page: Page, strip: string, name: RegExp) {
  const chip = page.getByTestId(strip).getByRole('button', { name });
  return chip.evaluate((el) => {
    const r = el.getBoundingClientRect(), s = el.parentElement!.getBoundingClientRect();
    const l = Math.max(r.left, s.left), rt = Math.min(r.right, s.right);
    return { out: Math.max(0, s.left - r.left) + Math.max(0, r.right - s.right), x: (l + rt) / 2, y: r.top + r.height / 2 };
  });
}

for (const lang of LANGS) {
  // T-109, T-141 (owner's eye, all info visible): the rows wrap, so at 390 every model and colour chip is whole in
  // view (nothing cut at an edge, no sideways scroll), and the last colour is tapped where it sits.
  test(`simulator formex every chip in view at 390 ${lang}`, async ({ browser }) => {
    const context = await browser.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true });
    const page = await context.newPage();
    await pinClock(page);
    await enter(page, lang, false, 'formex');
    await page.getByTestId('sim-start').click();
    await page.getByTestId('sim-file').setInputFiles(PHOTO);
    await page.getByTestId('sim-agree').click();
    await expect(page.getByTestId('sim-save')).toBeEnabled({ timeout: 60_000 });
    const strip = page.getByTestId('sim-colours');
    await expect(strip.getByRole('button', { name: /AC09/ })).toHaveAttribute('aria-pressed', 'true');
    await page.getByTestId('sim-colours').scrollIntoViewIfNeeded();     // the page scrolls down to the strip only
    await page.waitForTimeout(400);
    await chipShot(page, lang, '1-open');
    expect((await chipOut(page, 'sim-colours', /AC09/)).out).toBeLessThanOrEqual(1);
    await everyChipWhole(page);
    const last = await chipOut(page, 'sim-colours', /AC18/);
    await page.mouse.click(last.x, last.y);
    await expect(strip.getByRole('button', { name: /AC18/ })).toHaveAttribute('aria-pressed', 'true');
    await page.waitForTimeout(400);
    await chipShot(page, lang, '2-after-tap-AC18');
    await context.close();
  });
}

async function formexShot(page: Page, lang: Lang, w: number, h: number, name: string) {
  if (!SHOTS) return;
  const dir = join(SHOTS, 'T-073', 'formex');
  mkdirSync(dir, { recursive: true });
  await page.screenshot({ path: join(dir, `formex-${lang}-${w}x${h}-${name}.png`), fullPage: false });
}

test('simulator engine routes refuse without the code, with noindex', async ({ request }) => {
  const r = await request.get(`${API}/sim/demo`, { failOnStatusCode: false });
  expect(r.status()).toBe(403);
  expect(r.headers()['x-robots-tag']).toBe('noindex, nofollow');
  expect(((await r.json()) as { reason: string }).reason).toBe('SIM_CODE');
});
