// npm run check:prodbundle – the production bundle has no fake (test) login (T-013d, D-143).
// 1. Builds the production app with obviously fake placeholder login settings passed here (never a real setting:
//    env files are read from an empty temp folder, RULER_ENV_DIR) into a temp folder, then runs the bundle privacy
//    check with --prod, which fails on any fake-login marker.
// 2. Self-test: builds the local app (build:local mode, which keeps the test login) and expects the same check to
//    FAIL on it, so a marker list that no longer matches the fake login cannot pass silently.
// No keys are read; nothing is sent anywhere. Exit 1 on any failure.
import { spawnSync } from 'node:child_process';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const web = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const check = resolve(web, '..', 'scripts', 'privacy-check.mjs');
const vite = join(web, 'node_modules', 'vite', 'bin', 'vite.js');
const tmp = mkdtempSync(join(tmpdir(), 'ruler-prodbundle-'));
const envDir = join(tmp, 'env');            // empty: no env file is ever read
spawnSync(process.execPath, ['-e', `require('node:fs').mkdirSync(${JSON.stringify(envDir)})`]);

// a clean environment: only what node / vite need, plus placeholders that can never be real settings
const base = { PATH: process.env.PATH, SYSTEMROOT: process.env.SYSTEMROOT, TEMP: process.env.TEMP, TMP: process.env.TMP,
  RULER_ENV_DIR: envDir };
const PLACEHOLDER = { VITE_SUPABASE_URL: 'https://placeholder.invalid', VITE_SUPABASE_ANON_KEY: 'placeholder-not-a-key' };

function build(mode, out, env) {
  const r = spawnSync(process.execPath, [vite, 'build', '--mode', mode, '--outDir', out, '--emptyOutDir', '--logLevel', 'warn'],
    { cwd: web, env: { ...base, ...env }, stdio: 'inherit' });
  return r.status === 0;
}
function scan(dir) {
  const r = spawnSync(process.execPath, [check, '--dir', dir, '--prod'], { cwd: web, encoding: 'utf8' });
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
  }
  const local = join(tmp, 'local');
  if (!build('localtest', local, {})) { console.error('prod-bundle check: the local build failed'); failed = true; }
  else {
    const r = scan(local);
    if (r.ok || !/fake-login marker/.test(r.text)) {
      console.error('prod-bundle check: FAILED – self-test: the markers no longer find the fake login in a local build');
      failed = true;
    } else console.log('prod-bundle check: self-test OK (the local build with the test login is flagged)');
  }
} finally {
  rmSync(tmp, { recursive: true, force: true });
}
if (failed) process.exit(1);
console.log('prod-bundle check: OK – no fake login in the production bundle');
