// T-160 (D-245, D-69 I23): an open bay the toe kick runs on under asks the carpenter "missing front?" in the map
// editor's to-check list, in a real browser (Chromium), Hebrew and English, tablet (1366 × 1024) and phone (390 × 844),
// on the local engine (fake login, fake map provider, $0, synthetic kitchen only). The synthetic map gets the hint the
// auto-map job's plinth step writes (`open_bay_hints`), through the engine's own map save. Checks: the item shows the
// approved wording and the preview note, both buttons ≥ 44 pt; "Open on purpose: leave it" removes it, is saved on the
// map (answer "open", no line or front changed) and stays gone after a reload; "Missing front" opens the add tool.
// Shots (before / after, phone + tablet) go to RULER_E2E_SHOTS/T-160 when set.
import { randomUUID } from 'node:crypto';
import { mkdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { expect, test, type BrowserContext, type Page } from '@playwright/test';
import { API, BASE, cspGuard, DEVICE_TZ, emailLogin, exact, firstLoginSetup, knownUser, LANGS, LOCALE, msg, openLogin, PHOTO, pinClock, USERS, watchCsp } from './helpers';

const SHOTS = process.env.RULER_E2E_SHOTS ?? '';
const TABLET = { width: 1366, height: 1024 };
const PHONE = { width: 390, height: 844 };
type Hint = { id: string; quad: [number, number][]; answer?: string; plinth?: string; kind?: string };
type EngineMap = { lines: Record<string, unknown>; fronts: unknown[]; open_bay_hints?: Hint[] } & Record<string, unknown>;
// two bays on the synthetic kitchen's base row (a preview outline, as the plinth step writes it)
const HINTS: Hint[] = [
  { id: 'OB1', plinth: 'PL1', kind: 'end', quad: [[230, 700], [420, 700], [420, 1000], [230, 1000]] },
  { id: 'OB2', plinth: 'PL1', kind: 'line', quad: [[1300, 700], [1480, 700], [1480, 1000], [1300, 1000]] },
];

for (const lang of LANGS) {
  test.describe(`T-160 open bay to confirm (${lang})`, () => {
    test.describe.configure({ mode: 'serial' });
    const user = USERS[lang].t160;
    const email = `t160-${lang}@e2e.invalid`;
    const auth = { Authorization: `Bearer fake:${user}` };
    const t = (key: string) => msg(lang, key);
    let ctx: BrowserContext;
    let page: Page;
    let csp: string[] = [];
    let job = '';
    let photo = '';
    let base: EngineMap | null = null;
    const items = () => page.locator('[data-open-bay]');
    const btn = (key: string) => items().first().getByRole('button', { name: exact(t(key)) });
    const engineMap = async () => ((await (await page.request.get(`${API}/photos/${photo}/map`, { headers: auth })).json()) as { version: number; map: EngineMap });
    const openEditor = async () => {
      await page.evaluate((h) => { location.hash = h; }, '#/jobs');
      await page.evaluate((h) => { location.hash = h; }, `#/jobs/${job}/photo/${photo}/map`);
      await expect(page.locator('canvas').first()).toBeVisible({ timeout: 20_000 });
    };
    const details = async () => {               // phone: the details sheet holds the to-check list
      if ((page.viewportSize()?.width ?? 0) > 600) return;
      const d = page.getByRole('button', { name: exact(t('rail.details')) });
      if ((await d.getAttribute('aria-pressed')) !== 'true') await d.click();
    };
    const shot = async (name: string, size: { width: number; height: number }) => {
      if (!SHOTS) return;
      const dir = join(SHOTS, 'T-160');
      mkdirSync(dir, { recursive: true });
      await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
      if (await items().count()) await items().first().scrollIntoViewIfNeeded();
      await page.waitForTimeout(400);
      await page.screenshot({ path: join(dir, `t160_${name}_${size === PHONE ? 'phone' : 'tablet'}_${lang}.png`) });
    };
    const noSideways = async (where: string) => {
      const w = await page.evaluate(() => ({ vw: innerWidth, doc: document.documentElement.scrollWidth, body: document.body.scrollWidth }));
      expect(Math.max(w.doc, w.body), `${where}: wider than the screen`).toBeLessThanOrEqual(w.vw);
    };

    test.beforeAll(async ({ browser }) => {
      ctx = await browser.newContext({ baseURL: BASE, locale: LOCALE[lang], timezoneId: DEVICE_TZ[lang], viewport: TABLET, hasTouch: true });
      await watchCsp(ctx);
      await pinClock(ctx);
      page = await ctx.newPage();
      csp = cspGuard(page);
    });
    test.afterEach(() => { expect(csp, 'CSP violations').toEqual([]); });
    test.afterAll(async () => { await ctx?.close(); });

    test('1. a synthetic job, its automatic map, and the plinth step\'s two open-bay hints', async () => {
      await openLogin(page, lang);
      await knownUser(page, email, user);
      await emailLogin(page, lang, email);
      await firstLoginSetup(page, lang, user);
      const r = page.request;
      const p = await r.post(`${API}/projects`, { headers: auth, data: { title: lang === 'he' ? 'מטבח פתוח' : 'Open bay kitchen', training_consent: false } });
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
      const m = (await engineMap()).map;
      m.open_bay_hints = HINTS;
      expect((await r.put(`${API}/photos/${photo}/map`, { headers: auth, data: { map: m } })).status()).toBe(200);
      base = (await engineMap()).map;
    });

    test('2. tablet and phone: the question, the preview note, two buttons ≥ 44 pt (before)', async () => {
      await openEditor();
      await expect(items()).toHaveCount(2, { timeout: 15_000 });
      await expect(items().first()).toContainText(t('check.openBay'));
      await expect(items().first()).toContainText(t('openBay.note'));
      for (const k of ['openBay.front', 'openBay.open']) expect((await btn(k).boundingBox())!.height).toBeGreaterThanOrEqual(44);
      await shot('before', TABLET);
      await page.setViewportSize(PHONE);
      await page.waitForTimeout(300);
      await details();
      await expect(items().first()).toBeVisible();
      for (const k of ['openBay.front', 'openBay.open']) expect((await btn(k).boundingBox())!.height).toBeGreaterThanOrEqual(44);
      await noSideways('editor phone');
      await shot('before', PHONE);
      await page.setViewportSize(TABLET);
    });

    test('3. "Open on purpose: leave it": gone, saved on the map with no geometry change, still gone after a reload (after)', async () => {
      await btn('openBay.open').click();
      await expect(items()).toHaveCount(1);
      await expect.poll(async () => (await engineMap()).map.open_bay_hints?.[0]?.answer, { timeout: 15_000 }).toBe('open');
      const now = (await engineMap()).map;
      expect(now.lines).toEqual(base!.lines);
      expect(now.fronts).toEqual(base!.fronts);
      expect(now.open_bay_hints![1]!.answer).toBeUndefined();
      await page.reload();
      if (lang === 'en') await page.getByRole('button', { name: exact(msg('he', 'lang.other')) }).click();   // as kitchen.e2e.ts
      await openEditor();
      await expect(items()).toHaveCount(1, { timeout: 15_000 });
      await expect(items().first()).toHaveAttribute('data-open-bay', 'OB2');
      await shot('after', TABLET);
      await page.setViewportSize(PHONE);
      await page.waitForTimeout(300);
      await details();
      await shot('after', PHONE);
      await page.setViewportSize(TABLET);
    });

    test('4. "Missing front: I\'ll draw it" opens the add tool; no front is added for him', async () => {
      await btn('openBay.front').click();
      await expect(items()).toHaveCount(0);
      await expect(page.getByRole('button', { name: exact(t('tool.add')) })).toHaveAttribute('aria-pressed', 'true');
      await expect.poll(async () => (await engineMap()).map.open_bay_hints?.[1]?.answer, { timeout: 15_000 }).toBe('front');
      expect((await engineMap()).map.fronts).toEqual(base!.fronts);
    });
  });
}
