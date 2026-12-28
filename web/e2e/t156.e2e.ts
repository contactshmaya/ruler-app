// T-156 r5: the local editor's "Straighten to perspective" can wait seconds while the server finds the photo's handles.
// The editor says so (a working text from web/messages), pauses editing visibly, and Cancel leaves the map unchanged.
// The local editor's server (/api/v1) is played by page.route here (synthetic kitchen photo + its synthetic map from
// server/make_synthetic.py, which scripts/e2e.mjs runs first); the straighten answer is held until the test lets it go.
// Owner's-eye screenshots go to RULER_E2E_SHOTS when it is set (synthetic kitchen only).
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { expect, test, type Page, type Route } from '@playwright/test';
import { LANGS, PHOTO, exact, msg, type Lang } from './helpers';

const web = join(dirname(fileURLToPath(import.meta.url)), '..');
const MAP = readFileSync(join(web, '..', 'data', 'synthetic-ruler', 'bench_d42', 'syn1.json'), 'utf8');
const SHOTS = process.env.RULER_E2E_SHOTS;

async function fakeServer(page: Page) {
  let release: () => void = () => {};
  const asked: number[] = [];
  await page.route('**/api/v1/**', async (r: Route) => {
    const u = new URL(r.request().url());
    const p = u.pathname.replace(/^.*\/api\/v1/, '');
    const ok = (body: unknown) => r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(body) });
    if (p === '/set') return ok({ path: 'C:/synthetic', name: 'synthetic', kitchens: 1, recent: [] });
    if (p === '/kitchens') return ok({ kitchens: [{ id: 'syn1', maps: ['hand', 'agent', 'best'], edits: [], checked: [] }] });
    if (p === '/kitchens/syn1/photo') return r.fulfill({ status: 200, contentType: 'image/jpeg', body: readFileSync(PHOTO) });
    if (p.startsWith('/kitchens/syn1/maps/')) {
      if (r.request().method() === 'PUT') return ok({ saved: true, at: '2026-12-28T12:00:00Z' });
      return r.fulfill({ status: 200, contentType: 'application/json', body: MAP });
    }
    if (p.startsWith('/kitchens/syn1/history/')) return ok({ versions: [] });
    if (p === '/straighten') {
      asked.push(Date.now());
      await new Promise<void>((res) => { release = res; });
      return ok({ lines: {}, ms: 1, engine: 'T7' });
    }
    return ok({});
  });
  return { release: () => release(), asked };
}

for (const lang of LANGS) {
  test(`T-156 r5 (${lang}): straighten shows a working text and Cancel leaves the map unchanged`, async ({ page }) => {
    const server = await fakeServer(page);
    await page.goto('/?edition=internal');
    if (lang === 'en') await page.getByRole('button', { name: exact(msg('he', 'lang.other')) }).click();
    await page.getByRole('combobox', { name: msg(lang as Lang, 'top.kitchen') }).selectOption('syn1');
    await page.getByRole('button', { name: exact(msg(lang, 'adv.button')) }).click();     // the tool is under Advanced
    const straighten = page.getByRole('button', { name: exact(msg(lang, 'tool.straighten')) });
    await expect(straighten).toBeEnabled();

    await straighten.click();
    await expect.poll(() => server.asked.length).toBe(1);
    await page.waitForTimeout(300);
    if (SHOTS) await page.screenshot({ path: join(SHOTS, `t156_${lang}_waiting.png`) });
    const working = page.locator('[data-ed-overlay="straightening"]');
    await expect(working).toBeVisible();
    await expect(working).toContainText(msg(lang, 'tool.straightenWorking'));
    await expect(straighten).toBeDisabled();                                  // editing is paused, visibly
    const cancel = working.getByRole('button', { name: exact(msg(lang, 'tool.straightenCancel')) });
    const box = (await cancel.boundingBox())!;
    expect(box.height).toBeGreaterThanOrEqual(44);
    expect(box.width).toBeGreaterThanOrEqual(44);

    await cancel.click();
    await expect(working).toHaveCount(0);
    await expect(page.getByRole('status').filter({ hasText: msg(lang, 'info.straightenCancelled') })).toBeVisible();
    await expect(straighten).toBeEnabled();
    if (SHOTS) await page.screenshot({ path: join(SHOTS, `t156_${lang}_cancelled.png`) });
    server.release();                                                       // the late answer changes nothing
    await page.waitForTimeout(300);
    await expect(page.getByRole('status').filter({ hasText: msg(lang, 'info.straightenCancelled') })).toBeVisible();

    await straighten.click();                                               // a normal run ends the working text
    await expect(working).toBeVisible();
    await expect.poll(() => server.asked.length).toBe(2);
    server.release();
    await expect(working).toHaveCount(0);
    await expect(page.getByRole('status').filter({ hasText: msg(lang, 'info.straightNone', { kept: 0 }) })).toBeVisible();
  });
}
