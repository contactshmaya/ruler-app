// npm run check:prodbundle – the production bundle has no fake (test) login (T-013d, D-143).
// 1. Builds the production app with obviously fake placeholder login settings passed here (never a real setting:
//    env files are read from an empty temp folder, RULER_ENV_DIR) into a temp folder, then runs the bundle privacy
//    check with --prod, which fails on any fake-login marker.
// 2. Self-test: builds the local app (build:local mode, which keeps the test login) and expects the same check to
//    FAIL on it, so a marker list that no longer matches the fake login cannot pass silently.
// 3. T-038: the production bundle has no internal map editor: no LocalEditor chunk and none of the local editor API's
//    paths (core/api.ts createApi: '/kitchens…', '/browse?path='); the self-test expects the local build to have them.
// No keys are read; nothing is sent anywhere. Exit 1 on any failure.
import { spawnSync } from 'node:child_process';
import { mkdtempSync, readdirSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { childEnv } from './childenv.mjs';
import { metaCsp } from '../src/core/csp.ts';

const web = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const check = resolve(web, '..', 'scripts', 'privacy-check.mjs');
const vite = join(web, 'node_modules', 'vite', 'bin', 'vite.js');
const tmp = mkdtempSync(join(tmpdir(), 'ruler-prodbundle-'));
const envDir = join(tmp, 'env');            // empty: no env file is ever read
spawnSync(process.execPath, ['-e', `require('node:fs').mkdirSync(${JSON.stringify(envDir)})`], { env: childEnv() });

// a clean environment: only what node / vite need (scripts/childenv.mjs allowlist), plus placeholders that can never be real settings
const base = childEnv({ RULER_ENV_DIR: envDir });
const PLACEHOLDER = { VITE_SUPABASE_URL: 'https://placeholder.invalid', VITE_SUPABASE_ANON_KEY: 'placeholder-not-a-key',
  ENGINE_ROOT: 'https://engine.placeholder.invalid/api/v1' };

// T-030 item 9: the built page loads only its own scripts and carries this build's CSP meta tag (core/csp.ts layer 2):
// connect-src exactly 'self' + the Supabase project + the engine origin; no inline script, no 'unsafe-*' source.
function cspProblems(dir, settings) {
  const html = readFileSync(join(dir, 'index.html'), 'utf8');
  const out = [];
  const metas = [...html.matchAll(/<meta http-equiv="Content-Security-Policy" content="([^"]*)"/g)].map((m) => m[1].replace(/&#39;|&apos;/g, "'"));
  const want = metaCsp({ supabaseUrl: settings.VITE_SUPABASE_URL, engineRoot: settings.ENGINE_ROOT ?? '/cloud/api/v1' });
  if (metas.length !== 1) out.push(`index.html has ${metas.length} CSP meta tags (want 1)`);
  else if (metas[0] !== want) out.push('the CSP meta tag is not the one core/csp.ts makes for these settings');
  if (html.indexOf('Content-Security-Policy') > html.indexOf('<script')) out.push('the CSP meta tag comes after a script');
  if (/unsafe-/.test(metas.join(' '))) out.push("the CSP allows an 'unsafe-*' source");
  for (const m of html.matchAll(/<script\b([^>]*)>([\s\S]*?)<\/script>/g)) {
    const src = /\bsrc="([^"]+)"/.exec(m[1])?.[1];
    if (!src) out.push('index.html has an inline script');
    else if (!src.startsWith('/')) out.push(`index.html loads a remote script: ${src}`);
  }
  return out;
}

// T-038: fingerprints of the internal map editor (ui/LocalEditor.tsx + core/api.ts createApi, the local server's API)
const LOCAL_EDITOR_MARKERS = [/["'`]\/kitchens\b/, /\/browse\?path=/];
function localEditorHits(dir) {
  const out = [];
  const walk = (d) => {
    for (const e of readdirSync(d, { withFileTypes: true })) {
      const p = join(d, e.name);
      if (e.isDirectory()) walk(p);
      else if (/\.js$/.test(e.name)) {
        if (/^LocalEditor[-.]/.test(e.name)) out.push(`local editor chunk ${e.name}`);
        const text = readFileSync(p, 'utf8');
        for (const re of LOCAL_EDITOR_MARKERS) if (re.test(text)) out.push(`local editor API marker ${re.source} in ${e.name}`);
      }
    }
  };
  walk(dir);
  return out;
}

function build(mode, out, env) {
  const r = spawnSync(process.execPath, [vite, 'build', '--mode', mode, '--outDir', out, '--emptyOutDir', '--logLevel', 'warn'],
    { cwd: web, env: { ...base, ...env }, stdio: 'inherit' });
  return r.status === 0;
}
function scan(dir) {
  const r = spawnSync(process.execPath, [check, '--dir', dir, '--prod'], { cwd: web, encoding: 'utf8', env: childEnv() });
  return { ok: r.status === 0, text: `${r.stdout}${r.stderr}`.trim() };
}

let failed = false;
try {
  const prod = join(tmp, 'prod');
  if (!build('production', prod, PLACEHOLDER)) { console.error('prod-bundle check: the production build failed'); failed = true; }
  else {
    const r = scan(prod);
    console.log(r.text);
    if (!r.ok) { console.error('prod-bundle check: FAILED – the production bundle scan found the problems listed above'); failed = true; }
    const csp = cspProblems(prod, PLACEHOLDER);
    for (const x of csp) console.error(`prod-bundle check: CSP: ${x}`);
    if (csp.length) failed = true;
    else console.log('prod-bundle check: CSP meta OK (connect-src = self + Supabase project + engine origin; no inline or remote script)');
    const ed = localEditorHits(prod);
    for (const x of ed) console.error(`prod-bundle check: internal editor: ${x}`);
    if (ed.length) failed = true;
    else console.log('prod-bundle check: no internal map editor (no LocalEditor chunk, no local editor API path)');
  }
  const local = join(tmp, 'local');
  if (!build('localtest', local, {})) { console.error('prod-bundle check: the local build failed'); failed = true; }
  else {
    const r = scan(local);
    if (r.ok || !/fake-login marker/.test(r.text)) {
      console.error('prod-bundle check: FAILED – self-test: the markers no longer find the fake login in a local build');
      failed = true;
    } else console.log('prod-bundle check: self-test OK (the local build with the test login is flagged)');
    const ed = localEditorHits(local);
    if (!ed.some((x) => x.startsWith('local editor chunk')) || LOCAL_EDITOR_MARKERS.some((re) => !ed.some((x) => x.includes(re.source)))) {
      console.error('prod-bundle check: FAILED – self-test: the internal-editor markers no longer find the editor in a local build');
      failed = true;
    } else console.log('prod-bundle check: self-test OK (the local build with the internal editor is flagged)');
  }
} finally {
  rmSync(tmp, { recursive: true, force: true });
}
if (failed) process.exit(1);
console.log('prod-bundle check: OK – no fake login and no internal map editor in the production bundle');
