// T-121 (D-276 a): "this is what a tap will paint". The first tap on a colour / model swatch flashes exactly the fronts
// that choice changes, in the selection amber, then the choice applies; a reduced-motion device gets a still outline.
// Sim result (/s/demo) and the carpenter's editor colour preview, Hebrew and English, tablet 1366 × 1024, on the local
// engine (fake login, fake map + render, $0, synthetic kitchen only). Owner's-eye screenshots (mid-flash) go to
// RULER_E2E_SHOTS/T-121 when set.
import { randomUUID } from 'node:crypto';
import { mkdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { expect, test, type Page } from '@playwright/test';
import {
  API, BASE, cspGuard, DEVICE_TZ, emailLogin, exact, firstLoginSetup, knownUser, LANGS, LOCALE, msg, openLogin, PHOTO,
  pinClock, USERS, watchCsp, type Lang,
} from './helpers';
import { parseMap } from '../src/core/schema';
import { migrateMap } from '../src/core/classes';
import { paintTargetIds } from '../src/core/tapFlash';

const CODE = process.env.RULER_E2E_SIM_CODE!;
const SHOTS = process.env.RULER_E2E_SHOTS;
const TABLET = { width: 1366, height: 1024 };

async function shot(page: Page, name: string) {
  if (!SHOTS) return;
  const dir = join(SHOTS, 'T-121');
  mkdirSync(dir, { recursive: true });
  await page.screenshot({ path: join(dir, `${name}.png`), fullPage: false });
}

/** Hold the page clock (so the flash's apply timer waits) before a tap. */
async function holdClock(page: Page) {
  const now = await page.evaluate(() => Date.now());
  await page.clock.pauseAt(new Date(now + 1000));
}

/** The review shot at the flash's brightest point: the CSS animation is frozen at 250 ms of its 500 ms for the shot,
 * then runs on; the page clock goes on after it (the choice then applies). */
async function midFlash(page: Page, name: string) {
  const set = (run: boolean) => page.evaluate((r) => {
    for (const a of document.getAnimations()) {
      if (!(a as CSSAnimation).animationName.startsWith('tap-flash')) continue;
      if (r) a.play(); else { a.pause(); a.currentTime = 250; }
    }
  }, run);
  await set(false);
  await shot(page, name);
  await set(true);
  await page.clock.resume();
}

async function enterSim(page: Page, lang: Lang) {
  await page.goto('/s/demo');
  await page.getByTestId('sim-code').fill(CODE);
  await page.getByTestId('sim-code-go').click();
  await expect(page.getByTestId('sim-headline')).toBeVisible();
  if (lang === 'en') await page.getByTestId('sim-lang').click();
  await expect(page.locator('html')).toHaveAttribute('dir', lang === 'he' ? 'rtl' : 'ltr');
}

/** Upload the synthetic kitchen; returns the outlines the done automatic map carried (what the render paints). */
async function simResult(page: Page): Promise<number> {
  let outlines = -1;
  page.on('response', async (r) => {
    if (!/\/sim\/demo\/jobs\/[^/]+$/.test(r.url())) return;
    const j = (await r.json().catch(() => null)) as { kind?: string; status?: string; outlines?: unknown[] } | null;
    if (j?.kind === 'auto_map' && j.status === 'done' && Array.isArray(j.outlines)) outlines = j.outlines.length;
  });
  await page.getByTestId('sim-start').click();
  await page.getByTestId('sim-file').setInputFiles(PHOTO);
  await page.getByTestId('sim-agree').click();
  await expect(page.getByTestId('sim-after')).toBeVisible({ timeout: 60_000 });
  await expect.poll(() => outlines).toBeGreaterThan(0);
  return outlines;
}

for (const lang of LANGS) {
  test(`T-121 sim result: a swatch tap flashes the painted fronts, then applies (${lang})`, async ({ browser }) => {
    const ctx = await browser.newContext({ viewport: TABLET });
    const page = await ctx.newPage();
    await pinClock(page);
    const csp = cspGuard(page);
    await enterSim(page, lang);
    const n = await simResult(page);
    // the first colour not chosen yet (the maker's opening colour is chosen on arrival)
    const pressed = await page.getByTestId('sim-colours').getByRole('button').evaluateAll((bs) => bs.map((x) => x.getAttribute('aria-pressed')));
    const colour = page.getByTestId('sim-colours').getByRole('button').nth(pressed.indexOf('false'));
    await expect(colour).toHaveAttribute('aria-pressed', 'false');
    await holdClock(page);
    await colour.click();
    const flash = page.getByTestId('sim-picture').getByTestId('tap-flash');
    await expect(flash).toBeVisible();
    await expect(flash.locator('polygon.mark')).toHaveCount(n);              // exactly the fronts the render paints
    await expect(flash).not.toHaveAttribute('data-still', 'true');
    await expect(colour).toHaveAttribute('aria-pressed', 'false');       // not applied yet: the flash first
    await midFlash(page, `sim-${lang}-1366x1024-mid-flash`);
    await expect(colour).toHaveAttribute('aria-pressed', 'true');
    await expect(flash).toHaveCount(0);
    // the model strip flashes the same fronts; a second tap during the flash applies at once
    const model = page.getByTestId('sim-models').getByRole('button').nth(2);
    await model.click();
    await expect(page.getByTestId('tap-flash').locator('polygon.mark')).toHaveCount(n);
    await model.click();
    await expect(model).toHaveAttribute('aria-pressed', 'true');
    await expect(page.getByTestId('tap-flash')).toHaveCount(0);
    // the selected swatch: nothing
    await model.click();
    await expect(page.getByTestId('tap-flash')).toHaveCount(0);
    expect(csp).toEqual([]);
    await ctx.close();
  });
}

test('T-121 sim result, reduced motion: a still outline instead of the flash', async ({ browser }) => {
  const ctx = await browser.newContext({ viewport: TABLET, reducedMotion: 'reduce' });
  const page = await ctx.newPage();
  await pinClock(page);
  await enterSim(page, 'he');
  const n = await simResult(page);
  await page.getByTestId('sim-colours').getByRole('button').nth(2).click();
  const flash = page.getByTestId('tap-flash');
  await expect(flash).toHaveAttribute('data-still', 'true');
  await expect(flash.locator('polygon.mark')).toHaveCount(n);
  expect(await flash.locator('polygon.mark').first().evaluate((el) => getComputedStyle(el).animationName)).toBe('none');
  await ctx.close();
});

for (const lang of LANGS) {
  test(`T-121 editor colour preview: a swatch tap flashes the painted fronts, "client keeps it" not (${lang})`, async ({ browser }) => {
    const user = USERS[lang].tapflash;
    const email = `tapflash-${lang}@e2e.invalid`;
    const auth = { Authorization: `Bearer fake:${user}` };
    const t = (key: string) => msg(lang, key);
    const ctx = await browser.newContext({ baseURL: BASE, locale: LOCALE[lang], timezoneId: DEVICE_TZ[lang], viewport: TABLET });
    await watchCsp(ctx);
    await pinClock(ctx);
    const page = await ctx.newPage();
    const csp = cspGuard(page);
    await openLogin(page, lang);
    await knownUser(page, email, user);
    await emailLogin(page, lang, email);
    await firstLoginSetup(page, lang, user);
    const r = page.request;
    const p = await r.post(`${API}/projects`, { headers: auth, data: { title: lang === 'he' ? 'מטבח הבהוב' : 'Flash kitchen', training_consent: false } });
    expect(p.status()).toBeLessThan(300);
    const job = ((await p.json()) as { project_id: string }).project_id;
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
    // one front: "client keeps it" (not painted, so not flashed)
    const mv = (await (await r.get(`${API}/photos/${photo}/map`, { headers: auth })).json()) as { version: number; map: { fronts: Record<string, unknown>[] } };
    const keep = mv.map.fronts.find((f) => f.type === 'front' && f.kind === 'door')!;
    keep.quote = false;
    keep.not_quoted = 'not_replaced';
    expect((await r.put(`${API}/photos/${photo}/map`, { headers: auth, data: { map: mv.map, base_version: mv.version } })).status()).toBe(200);
    const parsed = parseMap(mv.map);
    expect(parsed.ok).toBe(true);
    const want = paintTargetIds(migrateMap((parsed as { map: Parameters<typeof migrateMap>[0] }).map).map);
    expect(want).not.toContain(keep.id);
    expect(want.length).toBeGreaterThan(0);

    await page.evaluate(([j, ph]) => { location.hash = `#/jobs/${j}/photo/${ph}/map`; }, [job, photo]);
    await expect(page.locator('canvas.editor-canvas')).toHaveAttribute('data-view', 'fit', { timeout: 30_000 });
    await page.getByRole('button', { name: exact(t('opt.preview')) }).click();
    const navy = page.getByRole('button', { name: exact(t('swatch.navy')) });
    await expect(navy).toHaveAttribute('aria-pressed', 'false');
    await holdClock(page);
    await navy.click();
    const flash = page.getByTestId('tap-flash');
    await expect(flash).toBeVisible();
    await expect(flash.locator('polygon.mark')).toHaveCount(want.length);
    await expect(navy).toHaveAttribute('aria-pressed', 'false');
    await midFlash(page, `editor-${lang}-1366x1024-mid-flash`);
    await expect(navy).toHaveAttribute('aria-pressed', 'true');
    await expect(flash).toHaveCount(0);
    expect(csp).toEqual([]);
    await ctx.close();
  });
}
