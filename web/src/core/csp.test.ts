// T-030 item 9: the CSP and security headers (core/csp.ts, web/vercel.json, vite.config.ts). The browser side (the
// app runs under them with no violation) is proven by `npm run e2e` (e2e/security.e2e.ts + every e2e test).
import { describe, expect, it } from 'vitest';
import vercel from '../../vercel.json';
import { HEADER_CSP, metaCsp, originOf, OTHER_HEADERS, PAGE_CSS, PAGE_CSS_HASHES } from './csp';
// @ts-expect-error -- no Node types in this web project; vitest runs in Node
import { readFileSync, readdirSync, statSync } from 'node:fs';

const directives = (csp: string) => Object.fromEntries(csp.split(';').map((d) => d.trim().split(/\s+/)).map(([k, ...v]) => [k, v]));
const headers = Object.fromEntries(vercel.headers.find((h) => h.source === '/(.*)')!.headers.map((h) => [h.key, h.value]));

async function sha256(text: string): Promise<string> {
  const d = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text));
  return `'sha256-${btoa(String.fromCharCode(...new Uint8Array(d)))}'`;
}

describe('the hosted headers (web/vercel.json)', () => {
  it('every page: the CSP of core/csp.ts and the other security headers, exactly', () => {
    expect(headers['Content-Security-Policy']).toBe(HEADER_CSP);
    for (const [k, v] of Object.entries(OTHER_HEADERS)) expect(headers[k]).toBe(v);
    expect(headers['X-Content-Type-Options']).toBe('nosniff');
    expect(headers['Referrer-Policy']).toBe('strict-origin-when-cross-origin');
    expect(headers['Permissions-Policy']).toBe('camera=(), microphone=(), geolocation=()');   // no camera API is used
  });

  it('no remote, inline or eval script; no plugins; never framed; no form posts', () => {
    const d = directives(HEADER_CSP);
    expect(d['script-src']).toEqual(["'self'"]);
    expect(d['default-src']).toEqual(["'self'"]);
    expect(d['object-src']).toEqual(["'none'"]);
    expect(d['frame-ancestors']).toEqual(["'none'"]);
    expect(d['base-uri']).toEqual(["'none'"]);
    expect(d['form-action']).toEqual(["'none'"]);
    expect(HEADER_CSP).not.toMatch(/unsafe-|\*/);
  });

  it('the app page /app is served by index.html', () => {
    expect(vercel.rewrites).toEqual([{ source: '/app', destination: '/index.html' },
      { source: '/s/:maker', destination: '/index.html' }]);           // T-073: the simulator page, same index.html
  });
});

describe('the build meta tag (connect-src of one build)', () => {
  it('local build (engine behind the same-origin proxy, no Supabase): only the page itself', () => {
    expect(directives(metaCsp({ engineRoot: '/cloud/api/v1' }))['connect-src']).toEqual(["'self'"]);
  });

  it('hosted build: exactly the Supabase project and the engine origin, never a path or a wildcard', () => {
    const csp = metaCsp({ supabaseUrl: 'https://abcdefgh.supabase.co', engineRoot: 'https://engine.example.test/api/v1' });
    expect(directives(csp)['connect-src']).toEqual(["'self'", 'https://abcdefgh.supabase.co', 'https://engine.example.test']);
    // the meta tag repeats the header's rules except the two only a header can carry (frame-ancestors) or widens
    const h = directives(HEADER_CSP), m = directives(csp);
    for (const k of Object.keys(h)) if (k !== 'connect-src' && k !== 'frame-ancestors') expect(m[k]).toEqual(h[k]);
    expect(m['frame-ancestors']).toBeUndefined();   // ignored (and warned about) in a meta tag
    expect(csp).not.toMatch(/unsafe-|\*/);
  });

  it('origins: scheme + host (+ port), lower case; a path, a user part or a non-http URL is not one', () => {
    expect(originOf('https://Engine.Example.test:8443/api/v1?x=1')).toBe('https://engine.example.test:8443');
    expect(originOf('/cloud/api/v1')).toBeNull();
    expect(originOf('https://user@evil.test/')).toBeNull();
    expect(originOf('javascript:alert(1)')).toBeNull();
    expect(() => metaCsp({ engineRoot: 'engine.example.test/api' })).toThrow(/ENGINE_ROOT/);
    expect(() => metaCsp({ supabaseUrl: 'abc.supabase.co', engineRoot: '/cloud/api/v1' })).toThrow(/VITE_SUPABASE_URL/);
  });
});

describe('inline style: only the printed estimate paper, allowed by its hash', () => {
  it('the hashes are the SHA-256 of the two texts', async () => {
    expect([await sha256(PAGE_CSS.a4), await sha256(PAGE_CSS.letter)]).toEqual([...PAGE_CSS_HASHES]);
    for (const h of PAGE_CSS_HASHES) expect(directives(HEADER_CSP)['style-src']).toContain(h);
  });

  it('the app screens have one <style> element (Estimate.tsx: one of the two hashed texts) and no eval / new Function', () => {
    const files: string[] = [];
    const walk = (dir: URL) => {
      for (const n of readdirSync(dir) as string[]) {
        const u = new URL(n, dir);
        if (statSync(u).isDirectory()) walk(new URL(`${n}/`, dir));
        else if (/\.tsx?$/.test(n) && !/\.test\.ts$/.test(n)) files.push(u.href);
      }
    };
    walk(new URL('../', import.meta.url));
    const styles: string[] = [];
    for (const f of files) {
      const src = readFileSync(new URL(f), 'utf8') as string;
      if (f.endsWith('.tsx') && /<style[\s>]/.test(src)) styles.push(f.replace(/^.*\/src\//, ''));
      expect(src, f).not.toMatch(/\bnew Function\(|\beval\(/);
    }
    expect(styles).toEqual(['ui/quote/Estimate.tsx']);
    const est = readFileSync(new URL('../ui/quote/Estimate.tsx', import.meta.url), 'utf8') as string;
    // the element's template, filled for both papers, gives exactly the two hashed texts
    const tpl = [...est.matchAll(/<style>\{`([^`]*)`\}<\/style>/g)].map((m) => m[1] as string);
    expect(tpl).toEqual(["@page { size: ${localeFor(qc).paper === 'letter' ? 'letter' : 'A4'}; }"]);
    const fill = (paper: 'A4' | 'letter') => tpl[0]!.replace(/\$\{[^}]*\}/, paper);
    expect([fill('A4'), fill('letter')]).toEqual([PAGE_CSS.a4, PAGE_CSS.letter]);
  });
});
