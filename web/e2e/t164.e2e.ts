// T-164 (rulebook mismatch a6; D-71, D-72, D-73): the map editor's pair marks on the front labels, in a real browser
// (Chromium), Hebrew and English, tablet (1366 × 1024) and phone (390 × 844), on the local engine (fake login, fake map
// provider, $0, synthetic kitchen only). The synthetic map's left base cabinet is drawn as a top drawer over two doors
// side by side (through the engine's own map save), so it holds a door pair. Checks: the two doors read «|» + each
// other's name (before T-164: «=»), no other front has a mark; the map is not changed by opening the editor (drawing only).
// The canvas labels are read from the 2D context's fillText calls (a test-only init script).
// Shots go to RULER_E2E_SHOTS/T-164 when set.
import { randomUUID } from 'node:crypto';
import { mkdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { expect, test, type BrowserContext, type Page } from '@playwright/test';
import { API, BASE, cspGuard, DEVICE_TZ, emailLogin, firstLoginSetup, knownUser, LANGS, LOCALE, msg, openLogin, PHOTO, pinClock, USERS, watchCsp } from './helpers';

const SHOTS = process.env.RULER_E2E_SHOTS ?? '';
const TABLET = { width: 1366, height: 1024 };
const PHONE = { width: 390, height: 844 };
type EngineMap = { lines: Record<string, unknown>; fronts: unknown[] } & Record<string, unknown>;
type MapFront = { id: string; type?: string; kind?: string; sides: string[] };
declare global { interface Window { __t164?: string[] } }

for (const lang of LANGS) {
  test.describe(`T-164 pair marks (${lang})`, () => {
    test.describe.configure({ mode: 'serial' });
    const user = USERS[lang].t164;
    const email = `t164-${lang}@e2e.invalid`;
    const auth = { Authorization: `Bearer fake:${user}` };
    const t = (key: string, params?: Record<string, string | number>) => msg(lang, key, params);
    let ctx: BrowserContext;
    let page: Page;
    let csp: string[] = [];
    let job = '';
    let photo = '';
    let base: EngineMap | null = null;
    let phone: string[] = [];
    const engineMap = async () => ((await (await page.request.get(`${API}/photos/${photo}/map`, { headers: auth })).json()) as { version: number; map: EngineMap });
    const openEditor = async () => {
      await page.evaluate((h) => { location.hash = h; }, '#/jobs');
      await page.evaluate((h) => { location.hash = h; }, `#/jobs/${job}/photo/${photo}/map`);
      await expect(page.locator('canvas').first()).toBeVisible({ timeout: 20_000 });
    };
    /** The front labels drawn since the last clear: «<name> · <kind>…» (line tags and numbers are left out). */
    const labels = async () => [...new Set((await page.evaluate(() => window.__t164 ?? [])).filter((x) => x.includes(' · ')))];
    const clear = () => page.evaluate(() => { window.__t164 = []; });
    const shot = async (name: string, size: { width: number; height: number }) => {
      if (!SHOTS) return;
      const dir = join(SHOTS, 'T-164');
      mkdirSync(dir, { recursive: true });
      await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
      await page.waitForTimeout(400);
      await page.screenshot({ path: join(dir, `t164_${name}_${size === PHONE ? 'phone' : 'tablet'}_${lang}.png`) });
    };

    test.beforeAll(async ({ browser }) => {
      ctx = await browser.newContext({ baseURL: BASE, locale: LOCALE[lang], timezoneId: DEVICE_TZ[lang], viewport: TABLET, hasTouch: true });
      await watchCsp(ctx);
      await pinClock(ctx);
      await ctx.addInitScript(() => {
        const draw = CanvasRenderingContext2D.prototype.fillText;
        CanvasRenderingContext2D.prototype.fillText = function (text: string, x: number, y: number, maxWidth?: number) {
          (window.__t164 ??= []).push(String(text));
          return maxWidth === undefined ? draw.call(this, text, x, y) : draw.call(this, text, x, y, maxWidth);
        };
      });
      page = await ctx.newPage();
      csp = cspGuard(page);
    });
    test.afterEach(() => { expect(csp, 'CSP violations').toEqual([]); });
    test.afterAll(async () => { await ctx?.close(); });

    test('1. a synthetic job, its automatic map; the left base cabinet = a top drawer over two doors side by side', async () => {
      await openLogin(page, lang);
      await knownUser(page, email, user);
      await emailLogin(page, lang, email);
      await firstLoginSetup(page, lang, user);
      const r = page.request;
      const p = await r.post(`${API}/projects`, { headers: auth, data: { title: lang === 'he' ? 'מטבח זוגות' : 'Pairs kitchen', training_consent: false } });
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
      const lines = m.lines as Record<string, [number, number][]>;
      const fronts = m.fronts as MapFront[];
      const box = (f: MapFront) => {
        const [tl, rl, bl, ll] = f.sides.map((n) => lines[n]!);
        return { y0: tl![0]![1], x1: rl![0]![0], y1: bl![0]![1], x0: ll![0]![0] };
      };
      const row = fronts.filter((f) => f.type !== 'appliance' && box(f).y0 > 600).sort((x, y) => box(x).x0 - box(y).x0);
      expect(row.length, 'base row fronts').toBeGreaterThanOrEqual(3);
      const left = row[0]!, b = box(left);
      const mid = Math.round((b.x0 + b.x1) / 2), band = Math.round(b.y0 + 0.2 * (b.y1 - b.y0));
      lines.T164_band = [[0, band], [1800, band]];
      lines.T164_band2 = [[0, band + 3], [1800, band + 3]];
      lines.T164_mid = [[mid, 0], [mid, 1200]];
      lines.T164_mid2 = [[mid + 3, 0], [mid + 3, 1200]];
      const [T, R, B, L] = left.sides as [string, string, string, string];
      m.fronts = fronts.flatMap((f) => (f !== left ? [f] : [
        { id: `${f.id}a`, type: 'front', kind: 'drawer', sides: [T, R, 'T164_band', L] },
        { id: `${f.id}b`, type: 'front', kind: 'door', sides: ['T164_band2', 'T164_mid', B, L] },
        { id: `${f.id}c`, type: 'front', kind: 'door', sides: ['T164_band2', R, B, 'T164_mid2'] },
      ]));
      expect((await r.put(`${API}/photos/${photo}/map`, { headers: auth, data: { map: m } })).status()).toBe(200);
      base = (await engineMap()).map;
    });

    test('2. tablet: the two doors read «|» and each other\'s name, no other mark', async () => {
      await clear();
      await openEditor();
      await expect.poll(async () => (await labels()).length, { timeout: 15_000 }).toBeGreaterThanOrEqual(8);
      await shot('editor', TABLET);
      const all = await labels();
      await clear();
      await page.setViewportSize(PHONE);
      await expect.poll(async () => (await page.evaluate(() => window.__t164 ?? [])).length, { timeout: 15_000 }).toBeGreaterThanOrEqual(8);
      await shot('editor', PHONE);
      phone = await labels();
      await page.setViewportSize(TABLET);
      const name = (x: string) => x.split(' · ')[0]!.replace(/^\? /, '');
      const other = (x: string, mark: string) => x.slice(x.lastIndexOf(` ${mark}`) + 2);
      const bars = all.filter((x) => / \|\S+$/.test(x));
      expect(bars, all.join(' / ')).toHaveLength(2);
      expect(bars.every((x) => x.includes(t('kind.door'))), bars.join(' / ')).toBe(true);
      expect(other(bars[0]!, '|')).toBe(name(bars[1]!));
      expect(other(bars[1]!, '|')).toBe(name(bars[0]!));
      // the two middle drawers differ 11 % in this photo (> the 10 % "probably" limit) and no part is larger: no pair,
      // so no «≈» and no «=» here (both marks are unit-tested in core/pairmark.test.ts)
      expect(all.filter((x) => / [=≈]\S+$/.test(x)), all.join(' / ')).toEqual([]);
    });

    test('3. phone (labels read in 2): the same marks where the label fits; the map is unchanged (drawing only)', async () => {
      const all = phone;
      // T-111 r2: a label wider than its front falls back to the code alone (no mark), as for «=» / «≈» before
      for (const x of all.filter((y) => y.includes('|'))) expect(x).toMatch(/ \|\S+$/);
      expect(all.filter((x) => / =\S+$/.test(x))).toEqual([]);
      const now = (await engineMap()).map;
      expect(now.lines).toEqual(base!.lines);
      expect(now.fronts).toEqual(base!.fronts);
    });
  });
}
