// T-030 item 9: the app is served with the production security headers (web/vercel.json, sent by `vite preview` too)
// and its build's CSP meta tag; Chromium really enforces them. This also proves the violation guard the other browser
// tests rely on: each blocked action below must show up as a violation there.
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { expect, test } from '@playwright/test';
import { BASE, cspGuard, exact, msg, watchCsp } from './helpers';

const vercel = JSON.parse(readFileSync(join(dirname(fileURLToPath(import.meta.url)), '..', 'vercel.json'), 'utf8')) as
  { headers: { source: string; headers: { key: string; value: string }[] }[] };
const HEADERS = vercel.headers.find((h) => h.source === '/(.*)')!.headers;

test.describe('security headers and CSP in a real browser', () => {
  test.use({ baseURL: BASE });

  test('the app page carries every production header and its build CSP; the app starts with no violation', async ({ page }) => {
    await watchCsp(page);
    const csp = cspGuard(page);
    const res = (await page.goto('/app'))!;
    const h = res.headers();
    expect(HEADERS.length).toBeGreaterThanOrEqual(5);
    for (const { key, value } of HEADERS) expect(h[key.toLowerCase()], key).toBe(value);
    const meta = await page.locator('meta[http-equiv="Content-Security-Policy"]').getAttribute('content');
    expect(meta).toMatch(/connect-src 'self'(;|$)/);        // local build: the engine is behind the same-origin proxy
    await expect(page.getByRole('heading', { name: exact(msg('he', 'login.title')) })).toBeVisible();
    expect(csp).toEqual([]);
  });

  // eval is not tried here: code run through Playwright's evaluate is exempt from the page's CSP in Chromium, so it would
  // prove nothing. The app's own eval path (Zod's probe, switched off in core/schema.ts) is covered by the guard in the
  // carpenter tests (map editor) and the header / meta checks in core/csp.test.ts.
  test('blocked: an inline script, a remote script, a call to another origin, framing', async ({ page }) => {
    await watchCsp(page);
    const csp = cspGuard(page);
    await page.goto('/app');
    await expect(page.getByRole('heading', { name: exact(msg('he', 'login.title')) })).toBeVisible();
    const r = await page.evaluate(async () => {
      const w = window as unknown as Record<string, unknown>;
      const inline = document.createElement('script');
      inline.textContent = 'window.__inlineRan = true';
      document.head.appendChild(inline);
      const remote = document.createElement('script');
      remote.src = 'https://example.invalid/x.js';
      const remoteDone = new Promise<string>((ok) => { remote.onload = () => ok('loaded'); remote.onerror = () => ok('error'); });
      document.head.appendChild(remote);
      let fetched = 'sent';
      try { await fetch('https://example.invalid/'); } catch { fetched = 'blocked'; }
      return { inlineRan: w.__inlineRan === true, remote: await remoteDone, fetched };
    });
    expect(r).toEqual({ inlineRan: false, remote: 'error', fetched: 'blocked' });
    // each script is refused by BOTH policies (header and meta tag: 2 scripts × 2); the other origin only by the meta tag
    // (the header allows any https origin, the build's meta tag only its own: proof that the narrow layer is enforced)
    await expect.poll(() => csp.filter((s) => s.startsWith('CSP violation')).map((s) => s.split(' ')[2]).sort())
      .toEqual(['connect-src', 'script-src-elem', 'script-src-elem', 'script-src-elem', 'script-src-elem']);

    // framing: a page of another origin can't show the app (frame-ancestors 'none' + X-Frame-Options DENY)
    const framer = await page.context().newPage();
    const refused = cspGuard(framer);
    await framer.setContent(`<iframe src="${BASE}/app" width="400" height="300"></iframe>`);   // waits for the frame's load
    await expect.poll(() => refused.some((s) => /frame-ancestors|X-Frame-Options/.test(s))).toBe(true);
    const frame = framer.frames().find((f) => f !== framer.mainFrame())!;
    expect(await frame.locator('#root').count()).toBe(0);
  });
});
