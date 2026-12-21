// T-030 item 9: the security headers of the hosted app, read from web/vercel.json (the one place they are written).
// vite.config.ts sends the same headers from `vite preview`, so `npm run e2e` runs the app under the production CSP;
// scripts/e2e.mjs checks the served page carries every one of them.
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const file = join(dirname(fileURLToPath(import.meta.url)), '..', 'vercel.json');

/** { header name: value } of vercel.json's catch-all rule ("/(.*)"). Throws when that rule or its CSP is missing. */
export function productionHeaders() {
  const v = JSON.parse(readFileSync(file, 'utf8'));
  const rule = (v.headers ?? []).find((h) => h.source === '/(.*)');
  if (!rule) throw new Error('web/vercel.json: no headers rule for "/(.*)"');
  const out = Object.fromEntries(rule.headers.map((h) => [h.key, h.value]));
  if (!out['Content-Security-Policy']) throw new Error('web/vercel.json: no Content-Security-Policy');
  return out;
}
