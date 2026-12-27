// T-115: the maker simulator (/s/demo) in a real browser: the "still working" clock and lines while the photo uploads,
// maps and paints (same thresholds as the carpenter app, T-095), and the result in full screen with pinch-zoom on a
// phone, the slider still working. Local engine, fake map + render providers, synthetic kitchen only, $0.
// Waits are made by holding the browser's own request (page.route) until the test lets it go; "2 minutes" is a jump of
// Playwright's clock, not a real wait. Owner's-eye screenshots go to RULER_E2E_SHOTS/T-115 when set.
// T-124 (D-276 c): the model / colour strips on the wait screen; the choice made while mapping is the one painted, by
// exactly one /renders POST, and the stages still change only on the server's word (shots in RULER_E2E_SHOTS/T-124).
import { mkdirSync } from 'node:fs';
import { join } from 'node:path';
import { expect, test, type CDPSession, type Locator, type Page } from '@playwright/test';
import { exact, LANGS, msg, PHOTO, pinClock, type Lang } from './helpers';

const CODE = process.env.RULER_E2E_SIM_CODE!;
const SHOTS = process.env.RULER_E2E_SHOTS;
type Pt = [number, number];

async function shot(page: Page, lang: Lang, w: number, h: number, name: string, card = 'T-115') {
  if (!SHOTS) return;
  const dir = join(SHOTS, card);
  mkdirSync(dir, { recursive: true });
  await page.screenshot({ path: join(dir, `${name}_${w}x${h}_${lang}.png`), fullPage: false });
}

/** Hold the app's POST requests that match `re` while armed; `release` lets the held one (and later ones) through. */
async function holder(page: Page, re: RegExp) {
  let armed = false;
  let open: () => void = () => {};
  let gate = Promise.resolve();
  let seen = 0;
  await page.route(re, async (route) => {
    if (route.request().method() !== 'POST' || !armed) { await route.continue(); return; }
    seen += 1;
    await gate;
    await route.continue();
  });
  return {
    arm() { armed = true; gate = new Promise<void>((r) => { open = r; }); },
    release() { armed = false; open(); },
    seen: () => seen,
  };
}

async function enter(page: Page, lang: Lang) {
  await page.goto('/s/demo');
  await expect(page.getByRole('heading', { name: exact(msg('he', 'sim.code.title')) })).toBeVisible();
  await page.getByTestId('sim-code').fill(CODE);
  await page.getByTestId('sim-code-go').click();
  await expect(page.getByTestId('sim-headline')).toBeVisible();
  if (lang === 'en') await page.getByTestId('sim-lang').click();
  await expect(page.locator('html')).toHaveAttribute('dir', lang === 'he' ? 'rtl' : 'ltr');
}

const clockRe = (lang: Lang) => new RegExp(msg(lang, 'shell.processing.wait.elapsed', { time: '@@' }).replace(/[.*+?^${}()|[\]\\]/g, '\\$&').replace('@@', '(\\d+):(\\d\\d)'));
/** Whole real seconds since `t0` (the stage's clock may not run ahead of the real time since its stage began). */
const realSince = (t0: number) => Math.ceil((Date.now() - t0) / 1000) + 1;
async function seconds(page: Page, testId: string, lang: Lang): Promise<number> {
  const m = clockRe(lang).exec(await page.getByTestId(testId).innerText());
  expect(m, `${testId} shows the time`).not.toBeNull();
  return Number(m![1]) * 60 + Number(m![2]);
}

for (const lang of LANGS) {
  for (const { w, h } of [{ w: 390, h: 844 }, { w: 1366, h: 1024 }]) {
    test(`simulator waits show the clock ${lang} ${w}x${h}`, async ({ browser }) => {
      const context = await browser.newContext({ viewport: { width: w, height: h }, hasTouch: w < 1000 });
      const page = await context.newPage();
      await pinClock(page);
      const up = await holder(page, /\/sim\/demo\/photos\?/);
      const map = await holder(page, /\/sim\/demo\/maps$/);
      const paint = await holder(page, /\/sim\/demo\/renders$/);
      await enter(page, lang);
      await page.getByTestId('sim-start').click();
      await page.getByTestId('sim-file').setInputFiles(PHOTO);
      up.arm(); map.arm(); paint.arm();
      const tStart = Date.now();
      await page.getByTestId('sim-agree').click();

      // upload: the clock moves, the honest start line; from 2 min the calmer line; no percentage anywhere
      const wait = page.getByTestId('sim-wait');
      await expect(wait).toHaveAttribute('data-stage', 'upload');
      // one photo: the step and the line under it are singular (owner's eye r1, fix 3)
      await expect(page.getByTestId('sim-working').getByText(msg(lang, 'sim.working.upload'), { exact: true })).toBeVisible();
      await expect(page.getByTestId('sim-wait-line')).toHaveText(msg(lang, 'sim.wait.upload1.start'));
      await expect(page.getByTestId('sim-step-detail')).toHaveText(msg(lang, 'sim.working.detail.upload'));   // D-276 d
      await expect(page.getByTestId('sim-slow')).toHaveCount(0);
      await expect.poll(() => up.seen()).toBe(1);
      // the clock starts with the stage (the upload stage includes the photo's resize on the device)
      const s0 = await seconds(page, 'sim-elapsed', lang);
      expect(s0).toBeLessThanOrEqual(realSince(tStart));
      await shot(page, lang, w, h, '1_upload');
      await page.clock.fastForward(125_000);
      await expect(wait).toHaveAttribute('data-phase', 'long');
      await expect(page.getByTestId('sim-wait-line')).toHaveText(msg(lang, 'sim.wait.upload1.long'));
      await expect(page.getByTestId('sim-slow')).toBeVisible();                  // after this stage's own 2 minutes
      await expect(page.getByTestId('sim-step-detail')).toHaveCount(0);          // the long line takes over
      expect(await seconds(page, 'sim-elapsed', lang)).toBeGreaterThanOrEqual(s0 + 125);
      expect(await page.getByTestId('sim-working').innerText()).not.toMatch(/%/);
      await shot(page, lang, w, h, '2_upload_long');

      // map: a fresh clock for the stage, the carpenter app's lines (T-095)
      const tMap = Date.now();
      up.release();
      await expect(wait).toHaveAttribute('data-stage', 'map');
      await expect.poll(() => map.seen()).toBe(1);
      await expect(page.getByTestId('sim-wait-line')).toHaveText(msg(lang, 'sim.wait.map.start', { minutes: 4 }));
      expect(await seconds(page, 'sim-elapsed', lang)).toBeLessThanOrEqual(realSince(tMap));
      await expect(page.getByTestId('sim-slow')).toHaveCount(0);                 // owner's eye r1 fix 1: not carried over
      await expect(page.getByTestId('sim-step-detail')).toHaveText(msg(lang, 'sim.working.detail.map'));
      await shot(page, lang, w, h, '3_map');
      await page.clock.fastForward(125_000);
      await expect(page.getByTestId('sim-wait-line')).toHaveText(msg(lang, 'sim.wait.map.long', { minutes: 4 }));
      await expect(page.getByTestId('sim-wait-line')).not.toHaveText(msg(lang, 'shell.processing.wait.leave'));
      await shot(page, lang, w, h, '4_map_long');

      // paint
      const tPaint = Date.now();
      map.release();
      await expect(wait).toHaveAttribute('data-stage', 'paint');
      await expect.poll(() => paint.seen()).toBe(1);
      await expect(page.getByTestId('sim-wait-line')).toHaveText(msg(lang, 'sim.wait.paint.start'));
      expect(await seconds(page, 'sim-elapsed', lang)).toBeLessThanOrEqual(realSince(tPaint));
      await expect(page.getByTestId('sim-slow')).toHaveCount(0);
      await expect(page.getByTestId('sim-step-detail')).toHaveText(msg(lang, 'sim.working.detail.paint'));
      await shot(page, lang, w, h, '5_paint');
      await page.clock.fastForward(125_000);                                     // a slow paint (owner's eye r1)
      await expect(page.getByTestId('sim-wait-line')).toHaveText(msg(lang, 'sim.wait.paint.long'));
      await expect(page.getByTestId('sim-slow')).toBeVisible();
      await shot(page, lang, w, h, '5b_paint_long');
      paint.release();
      await expect(page.getByTestId('sim-after')).toBeVisible({ timeout: 60_000 });
      await expect(page.getByTestId('sim-wait')).toHaveCount(0);
      await context.close();
    });
  }

  for (const { w, h } of [{ w: 390, h: 844 }, { w: 1366, h: 1024 }]) {
    test(`simulator upload of 3 photos reads plural ${lang} ${w}x${h}`, async ({ browser }) => {
      const context = await browser.newContext({ viewport: { width: w, height: h }, hasTouch: w < 1000 });
      const page = await context.newPage();
      await pinClock(page);
      const up = await holder(page, /\/sim\/demo\/photos\?/);
      await enter(page, lang);
      await page.getByTestId('sim-start').click();
      await page.getByTestId('sim-file').setInputFiles([PHOTO, PHOTO, PHOTO]);
      await expect(page.getByRole('button', { name: msg(lang, 'sim.upload.remove', { n: 3 }) })).toBeVisible();
      up.arm();
      await page.getByTestId('sim-agree').click();
      await expect(page.getByTestId('sim-wait')).toHaveAttribute('data-stage', 'upload');
      await expect.poll(() => up.seen()).toBe(1);
      await expect(page.getByTestId('sim-working').getByText(msg(lang, 'sim.working.uploadMany'), { exact: true })).toBeVisible();
      await expect(page.getByTestId('sim-wait-line')).toHaveText(msg(lang, 'sim.wait.upload.start'));
      await expect(page.getByTestId('sim-step-detail')).toHaveText(msg(lang, 'sim.working.detail.uploadMany'));
      await shot(page, lang, w, h, '0_upload_3photos');
      up.release();
      await context.close();
    });
  }

  for (const { w, h } of [{ w: 390, h: 844 }, { w: 1366, h: 1024 }]) {
    test(`simulator: the choice made while mapping is painted by exactly one render ${lang} ${w}x${h}`, async ({ browser }) => {
      const context = await browser.newContext({ viewport: { width: w, height: h }, hasTouch: w < 1000 });
      const page = await context.newPage();
      await pinClock(page);
      const bodies: Record<string, unknown>[] = [];
      page.on('request', (r) => { if (r.method() === 'POST' && /\/sim\/demo\/renders$/.test(r.url())) bodies.push(r.postDataJSON() as Record<string, unknown>); });
      const up = await holder(page, /\/sim\/demo\/photos\?/);
      const map = await holder(page, /\/sim\/demo\/maps$/);
      const paint = await holder(page, /\/sim\/demo\/renders$/);
      await enter(page, lang);
      // every stage the wait box shows, in order (a MutationObserver in the page, so no stage can be missed)
      await page.evaluate(() => {
        const w = window as unknown as { __stages: string[] };
        w.__stages = [];
        new MutationObserver(() => {
          const s = document.querySelector('[data-testid="sim-wait"]')?.getAttribute('data-stage');
          if (s && w.__stages[w.__stages.length - 1] !== s) w.__stages.push(s);
        }).observe(document.body, { subtree: true, childList: true, attributes: true, attributeFilter: ['data-stage'] });
      });
      await page.getByTestId('sim-start').click();
      await page.getByTestId('sim-file').setInputFiles(PHOTO);
      up.arm(); map.arm(); paint.arm();
      await page.getByTestId('sim-agree').click();

      const wait = page.getByTestId('sim-wait');
      const choice = page.getByTestId('sim-wait-choice');
      const models = page.getByTestId('sim-wait-models').getByRole('button');
      const colours = page.getByTestId('sim-wait-colours').getByRole('button');
      const codeOf = async (b: Locator) => (await b.locator('span[dir="ltr"]').innerText()).trim();
      /** T-124 r2 (owner's eye): on the tablet every option of both strips is whole, inside the strip and the window. */
      async function allOptionsInView() {
        if (w < 1000) return;
        for (const id of ['sim-wait-models', 'sim-wait-colours']) {
          const strip = page.getByTestId(id);
          expect(await strip.evaluate((el) => el.scrollWidth - el.clientWidth), `${id} does not scroll`).toBeLessThanOrEqual(1);
          const sb = (await strip.boundingBox())!;
          const btns = strip.getByRole('button');
          for (let i = 0; i < await btns.count(); i++) {
            const b = (await btns.nth(i).boundingBox())!;
            expect(b.x, `${id} #${i} start`).toBeGreaterThanOrEqual(Math.max(0, sb.x) - 0.5);
            expect(b.x + b.width, `${id} #${i} end`).toBeLessThanOrEqual(Math.min(w, sb.x + sb.width) + 0.5);
            expect(b.y + b.height, `${id} #${i} bottom`).toBeLessThanOrEqual(h);
          }
        }
      }

      // upload: the strips are there and open, with the "choose while you wait" line; a first pick
      await expect(wait).toHaveAttribute('data-stage', 'upload');
      await expect(choice).toHaveAttribute('data-open', 'true');
      await expect(page.getByTestId('sim-wait-choice-line')).toHaveText(msg(lang, 'sim.working.choose'));
      await expect(models).toHaveCount(4);
      await expect(colours).toHaveCount(6);
      await expect(page.getByTestId('sim-wait-models-locked')).toHaveCount(0);
      await allOptionsInView();
      await expect(models.first()).toHaveAttribute('aria-pressed', 'true');
      await models.nth(2).click();
      await colours.nth(3).click();
      await expect(models.nth(2)).toHaveAttribute('aria-pressed', 'true');
      await expect(colours.nth(3)).toHaveAttribute('aria-pressed', 'true');
      await expect(wait).toHaveAttribute('data-stage', 'upload');           // a pick never moves the stage
      expect(bodies).toHaveLength(0);                                       // nor paints anything

      // map: still open; the visitor changes her mind (the latest choice is the one painted)
      up.release();
      await expect(wait).toHaveAttribute('data-stage', 'map');
      await expect.poll(() => map.seen()).toBe(1);
      await expect(choice).toHaveAttribute('data-open', 'true');
      await colours.nth(5).click();
      await expect(colours.nth(5)).toHaveAttribute('aria-pressed', 'true');
      await expect(wait).toHaveAttribute('data-stage', 'map');
      expect(bodies).toHaveLength(0);
      const wantModel = await codeOf(models.nth(2));
      const wantColour = await codeOf(colours.nth(5));
      await shot(page, lang, w, h, '1_choose_while_mapping', 'T-124');

      // paint: the strips lock; a tap on a locked chip changes nothing; one /renders POST with the choice
      map.release();
      await expect(wait).toHaveAttribute('data-stage', 'paint');
      await expect.poll(() => paint.seen()).toBe(1);
      await expect(choice).toHaveAttribute('data-open', 'false');
      await expect(page.getByTestId('sim-wait-choice-line')).toHaveText(msg(lang, 'sim.working.chosen'));
      for (const b of [models.nth(0), colours.nth(0)]) await expect(b).toBeDisabled();
      for (const id of ['sim-wait-models-locked', 'sim-wait-colours-locked']) await expect(page.getByTestId(id)).toHaveText(msg(lang, 'sim.working.locked'));
      await allOptionsInView();
      await shot(page, lang, w, h, '2_choice_locked_painting', 'T-124');   // before the forced tap scrolls the strip
      await colours.nth(0).click({ force: true });
      await expect(colours.nth(5)).toHaveAttribute('aria-pressed', 'true');
      await expect(colours.nth(0)).toHaveAttribute('aria-pressed', 'false');
      expect(bodies).toHaveLength(1);
      expect(bodies[0]).toMatchObject({ colour_code: wantColour, model_code: wantModel });

      // the result shows the painted choice; still exactly one render for this request
      paint.release();
      await expect(page.getByTestId('sim-after')).toBeVisible({ timeout: 60_000 });
      await expect(page.getByTestId('sim-chip-colour')).toHaveAttribute('data-code', wantColour);
      await expect(page.getByTestId('sim-chip-model')).toHaveAttribute('data-code', wantModel);
      await expect(page.getByTestId('sim-colours').getByRole('button', { name: new RegExp(wantColour) })).toHaveAttribute('aria-pressed', 'true');
      await page.waitForTimeout(1500);                                      // room for a stray second render to show
      expect(bodies).toHaveLength(1);
      expect(await page.evaluate(() => (window as unknown as { __stages: string[] }).__stages)).toEqual(['upload', 'map', 'paint']);
      await shot(page, lang, w, h, '3_result_with_choice', 'T-124');
      await context.close();
    });
  }

  test(`simulator result in full screen: pinch-zoom on a phone, the slider keeps working ${lang}`, async ({ browser }) => {
    const context = await browser.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true });
    const page = await context.newPage();
    await pinClock(page);
    const cdp: CDPSession = await context.newCDPSession(page);
    const settle = () => page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => r(null)))));
    const touch = (type: string, pts: Pt[]) => cdp.send('Input.dispatchTouchEvent', { type, touchPoints: pts.map(([x, y], id) => ({ x, y, id })) });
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
    async function swipe(from: Pt, to: Pt, steps = 10) {
      await touch('touchStart', [from]);
      for (let i = 1; i <= steps; i++) {
        const k = i / steps;
        await touch('touchMove', [[from[0] + (to[0] - from[0]) * k, from[1] + (to[1] - from[1]) * k]]);
        await new Promise((r) => setTimeout(r, 16));
      }
      await touch('touchEnd', []);
      await settle();
    }
    const box = async (id: string) => (await page.getByTestId(id).boundingBox())!;
    /** The divider stands `v` % from the reading start of the picture (Hebrew: from its right edge). */
    async function dividerAt(v: number) {
      const pic = await box('sim-full-picture');
      const d = await box('sim-full-divider');
      const x = d.x + d.width / 2;
      const fromStart = lang === 'he' ? pic.x + pic.width - x : x - pic.x;
      expect(Math.abs(fromStart / pic.width * 100 - v), `divider at ${v} %`).toBeLessThan(2);
    }

    const paint = await holder(page, /\/sim\/demo\/renders$/);
    await enter(page, lang);
    await page.getByTestId('sim-start').click();
    await page.getByTestId('sim-file').setInputFiles(PHOTO);
    await page.getByTestId('sim-agree').click();
    await expect(page.getByTestId('sim-after')).toBeVisible({ timeout: 60_000 });

    // a colour switch on the result: the picture's busy band carries the clock and the paint line (T-115 item 1)
    paint.arm();
    const tBusy = Date.now();
    await page.getByTestId('sim-colours').getByRole('button').nth(4).click();
    await expect(page.getByTestId('sim-busy-line')).toHaveText(msg(lang, 'sim.wait.paint.start'));
    await expect.poll(() => paint.seen()).toBe(1);
    expect(await seconds(page, 'sim-busy-elapsed', lang)).toBeLessThanOrEqual(realSince(tBusy));
    await shot(page, lang, 390, 844, '6_result_painting');
    paint.release();
    await expect(page.getByTestId('sim-busy')).toHaveCount(0, { timeout: 30_000 });

    await page.getByTestId('sim-slider').fill('30');
    const small = await box('sim-before-after');

    // owner's eye r1 fix 2: the button shows its word on the phone, and a tap on the picture itself opens full screen
    await expect(page.getByTestId('sim-full-open')).toContainText(msg(lang, 'sim.result.full'));
    await page.getByTestId('sim-picture').tap();
    const full = page.getByTestId('sim-full');
    await expect(full).toBeVisible();
    await expect(full).toHaveAttribute('aria-label', msg(lang, 'sim.result.fullTitle'));
    await expect(page.getByTestId('sim-full-stage')).toHaveAttribute('data-zoom', '1.00');
    await expect(page.getByTestId('sim-full-slider')).toHaveValue('30');     // the same position as the small view
    await settle();
    await dividerAt(30);
    const stage = await box('sim-full-stage');
    const pic0 = await box('sim-full-picture');
    expect(pic0.width).toBeGreaterThanOrEqual(small.width - 2);                // whole width at fit (390 phone upright)

    // two fingers pinch about 3 × around the middle; the page itself does not zoom or scroll
    const c: Pt = [stage.x + stage.width / 2, stage.y + stage.height / 2];
    await pinch([c[0] - 30, c[1]], [c[0] + 30, c[1]], [c[0] - 90, c[1]], [c[0] + 90, c[1]]);
    const z = Number(await page.getByTestId('sim-full-stage').getAttribute('data-zoom'));
    console.log(`T-115 ${lang}: pinch 60 → 180 px gave zoom ${z.toFixed(2)} × fit`);
    expect(z).toBeGreaterThan(2.5);
    const pic1 = await box('sim-full-picture');
    expect(pic1.width).toBeGreaterThan(pic0.width * 2.5);
    expect(await page.evaluate(() => window.visualViewport?.scale ?? 1)).toBe(1);
    // zoomed, one finger pans the picture
    await swipe([c[0], c[1]], [c[0] + 60, c[1]]);
    const pic2 = await box('sim-full-picture');
    expect(Math.abs(pic2.x - pic1.x - 60)).toBeLessThan(8);

    // the slider still works while zoomed: the divider follows on the enlarged picture
    await page.getByTestId('sim-full-slider').fill('45');
    await settle();
    const pic = await box('sim-full-picture');
    const d = await box('sim-full-divider');
    const x = d.x + d.width / 2;
    const fromStart = lang === 'he' ? pic.x + pic.width - x : x - pic.x;
    expect(Math.abs(fromStart / pic.width * 100 - 45)).toBeLessThan(2);
    await shot(page, lang, 390, 844, '7_zoom');

    // − / whole picture back; close: the small view keeps the slider's new place
    await page.getByTestId('sim-full-fit').click();
    await expect(page.getByTestId('sim-full-stage')).toHaveAttribute('data-zoom', '1.00');
    await shot(page, lang, 390, 844, '8_full_fit');
    await page.getByTestId('sim-full-close').click();
    await expect(full).toHaveCount(0);
    await expect(page.getByTestId('sim-slider')).toHaveValue('45');
    const over = await page.getByTestId('sim-root').evaluate((el) => el.scrollWidth - el.clientWidth);
    expect(over).toBeLessThanOrEqual(1);
    await context.close();
  });
}

test('simulator full screen at 1366: + / − buttons zoom, Escape closes', async ({ browser }) => {
  const context = await browser.newContext({ viewport: { width: 1366, height: 1024 } });
  const page = await context.newPage();
  await pinClock(page);
  await enter(page, 'he');
  await page.getByTestId('sim-start').click();
  await page.getByTestId('sim-file').setInputFiles(PHOTO);
  await page.getByTestId('sim-agree').click();
  await expect(page.getByTestId('sim-after')).toBeVisible({ timeout: 60_000 });
  await page.getByTestId('sim-full-open').click();
  await page.getByTestId('sim-full-in').click();
  await expect(page.getByTestId('sim-full-stage')).toHaveAttribute('data-zoom', '2.00');
  await page.getByTestId('sim-full-out').click();
  await expect(page.getByTestId('sim-full-stage')).toHaveAttribute('data-zoom', '1.00');
  await page.keyboard.press('Escape');
  await expect(page.getByTestId('sim-full')).toHaveCount(0);
  await context.close();
});
