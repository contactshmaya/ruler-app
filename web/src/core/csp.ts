// T-030 item 9 (security review): the Content Security Policy of the static app. Two layers, both enforced by the
// browser (a page under two policies must pass both):
//  1. HEADER (web/vercel.json, the same headers on `vite preview` through vite.config.ts): everything that does not
//     depend on the build's settings – no remote or inline script, no eval, no plugins, no framing (frame-ancestors
//     works only as a header), no form posts. Its connect-src allows any https origin because the Supabase project
//     and the engine origin are build settings (VITE_SUPABASE_URL, ENGINE_ROOT) a static vercel.json can't read.
//  2. META tag written into index.html at build time (vite.config.ts) from the same two settings: connect-src only
//     'self' + the Supabase project origin + the engine's origin. That narrows layer 1 to exactly those origins.
// No setting is a secret: VITE_SUPABASE_URL and the engine URL are public by design (app-CLAUDE §2).
// No DOM here: plain strings, used by vite.config.ts (node) and checked by csp.test.ts.

/** The printed estimate's paper (ui/quote/Estimate.tsx): the only inline style element the app writes (its template
 * gives exactly one of these two texts; csp.test.ts checks it). Allowed by hash (style-src): no 'unsafe-inline'. */
export const PAGE_CSS = { a4: '@page { size: A4; }', letter: '@page { size: letter; }' } as const;
/** SHA-256 (base64) of each PAGE_CSS text; csp.test.ts recomputes them, so a changed text fails the check. */
export const PAGE_CSS_HASHES = ["'sha256-AIspp2kuKWbtjvToat5sfaoG33YAO5r6UfLKuKD1yWE='", "'sha256-b/hOFxcWJnVWck/KMPCZWJhzIMnuYNwW5N5CGteJdVE='"] as const;

/** The directives both layers share (the browser enforces both; the meta tag repeats them so it stands alone). */
const COMMON: [string, string][] = [
  ['default-src', "'self'"],
  ['script-src', "'self'"],
  ['style-src', `'self' ${PAGE_CSS_HASHES.join(' ')}`],
  ['img-src', "'self' blob: data:"],      // engine images come as blob: URLs (adapters/authImage.ts)
  ['font-src', "'self'"],
  ['object-src', "'none'"],
  ['base-uri', "'none'"],
  ['form-action', "'none'"],
  ['frame-src', "'none'"],
  ['worker-src', "'none'"],
  ['manifest-src', "'self'"],
];

const join = (d: [string, string][]) => d.map(([k, v]) => `${k} ${v}`).join('; ');

/** Layer 1, the header (exactly the value in web/vercel.json; csp.test.ts keeps them equal). */
export const HEADER_CSP = join([...COMMON, ['connect-src', "'self' https:"], ['frame-ancestors', "'none'"]]);

/** The origin of an absolute http(s) URL; null for a relative path (same origin) or anything else. */
export function originOf(url: string | undefined | null): string | null {
  const m = url ? /^(https?):\/\/([a-z0-9.-]+(?::\d{1,5})?)(?:[/?#]|$)/i.exec(url) : null;   // no userinfo, no odd hosts
  return m ? `${m[1]!.toLowerCase()}://${m[2]!.toLowerCase()}` : null;
}

/** Layer 2, the meta tag of one build: connect-src = 'self' + the Supabase project + the engine (when on another
 * origin). Throws on a setting that is neither a relative path nor an http(s) URL, so a typo can't widen it. */
export function metaCsp(o: { supabaseUrl?: string | null; engineRoot: string }): string {
  const origins: string[] = [];
  for (const [name, v] of [['VITE_SUPABASE_URL', o.supabaseUrl], ['ENGINE_ROOT', o.engineRoot]] as const) {
    if (!v) continue;
    const origin = originOf(v);
    if (origin) { if (!origins.includes(origin)) origins.push(origin); }
    else if (name === 'VITE_SUPABASE_URL' || !v.startsWith('/')) throw new Error(`${name} must be an http(s) URL${name === 'ENGINE_ROOT' ? ' or a path starting with /' : ''}`);
  }
  return join([...COMMON, ['connect-src', ["'self'", ...origins].join(' ')]]);
}

/** The other security headers (web/vercel.json and `vite preview`). The app uses no camera API (photos come through
 * a file input), no microphone and no location: all three are off. */
export const OTHER_HEADERS: Record<string, string> = {
  'X-Content-Type-Options': 'nosniff',
  'Referrer-Policy': 'strict-origin-when-cross-origin',
  'Permissions-Policy': 'camera=(), microphone=(), geolocation=()',
  'X-Frame-Options': 'DENY',
};
