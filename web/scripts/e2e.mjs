// npm run e2e – real-browser tests (Playwright, Chromium) of the app's main screens and the printed quote, $0 (T-032, D-198).
// Like scripts/smoke.mjs: a clean environment (no env file, no key is read), synthetic photos only (server/make_synthetic.py),
// fixed ports, everything stopped and the temp folder removed at the end. Steps:
//   1. the ports must be free (a stale server there would answer instead of the fresh one)
//   2. the synthetic kitchen photo (1800 × 1200) into a temp folder
//   3. the built app with the test login, as `npm run build:local` builds it (vite --mode localtest + the bundle
//      privacy check), into the temp folder (web/dist stays as it is); env files are read from an empty folder
//   4. the local engine as the pilot runs it: AUTH_MODE=fake, INVITES=list, fake map + render providers, in-memory data,
//      cap 5 maps a day; invited: one carpenter per language (with the photo-upload flag) and one login without it
//   5. `vite preview` of the built app, its /cloud proxy pointing at that engine (vite.config.ts, RULER_CLOUD_PORT)
//   6. playwright test (playwright.config.ts, e2e/*.e2e.ts); screenshots / traces only on failure, in web/e2e-results/
// Not part of `npm run check`, the smoke run or any build. Ports: RULER_E2E_PORT (engine, 8811) and +1 (app, 8812).
import { spawn, spawnSync } from 'node:child_process';
import { randomUUID } from 'node:crypto';
import { existsSync, mkdirSync, mkdtempSync, rmSync } from 'node:fs';
import { createServer } from 'node:net';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const web = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const server = resolve(web, '..', 'server');
const venvPy = (srv) => join(srv, '.venv', process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python');
function mainServer() {
  const r = spawnSync('git', ['rev-parse', '--path-format=absolute', '--git-common-dir'], { cwd: web, encoding: 'utf8' });
  return r.status === 0 && r.stdout.trim() ? join(dirname(r.stdout.trim()), 'server') : null;
}
const py = [process.env.RULER_PYTHON, venvPy(server), mainServer() && venvPy(mainServer())].find((p) => p && existsSync(p));
if (!py) { console.error('e2e: no Python found (set RULER_PYTHON to the server venv python)'); process.exit(2); }
const enginePort = Number(process.env.RULER_E2E_PORT || '8811');
const appPort = enginePort + 1;
const cap = '5';

// 1. free ports only
const free = (port) => new Promise((ok) => {
  const s = createServer().once('error', () => ok(false)).once('listening', () => s.close(() => ok(true)));
  s.listen(port, '127.0.0.1');
});
for (const p of [enginePort, appPort]) {
  if (!await free(p)) { console.error(`e2e: port ${p} is in use – stop what runs there or set RULER_E2E_PORT`); process.exit(1); }
}

const tmp = mkdtempSync(join(tmpdir(), 'ruler-e2e-'));
const children = [];
const stop = () => { for (const c of children) { try { c.kill(); } catch { /* already gone */ } } };
process.on('exit', () => { stop(); rmSync(tmp, { recursive: true, force: true }); });
for (const sig of ['SIGINT', 'SIGTERM']) process.on(sig, () => process.exit(130));

// 2. the synthetic kitchen
const photo = join(tmp, 'syn1.jpg');
const mk = spawnSync(py, ['-I', '-c', `
import sys, cv2
sys.path.insert(0, ${JSON.stringify(server)})
import make_synthetic as m
m.main()
img = cv2.imread(str(m.OUT / "images" / "syn1.jpg"))
assert img.shape[:2] == (1200, 1800), img.shape
cv2.imwrite(${JSON.stringify(photo)}, img)
`], { stdio: 'inherit' });
if (mk.status !== 0) process.exit(mk.status ?? 1);

// a clean environment for every child that is not the test runner: nothing from the caller's shell that could hold a key
const base = { PATH: process.env.PATH, SYSTEMROOT: process.env.SYSTEMROOT, TEMP: process.env.TEMP, TMP: process.env.TMP };
const envDir = join(tmp, 'env');          // empty: vite reads no env file
mkdirSync(envDir);

// 3. the local build (build:local's vite step and its bundle check, into the temp folder)
const app = join(tmp, 'app');
const vite = join(web, 'node_modules', 'vite', 'bin', 'vite.js');
const b = spawnSync(process.execPath, [vite, 'build', '--mode', 'localtest', '--outDir', app, '--emptyOutDir', '--logLevel', 'warn'],
  { cwd: web, env: { ...base, RULER_ENV_DIR: envDir }, stdio: 'inherit' });
if (b.status !== 0) { console.error('e2e: the local build failed'); process.exit(1); }
const pc = spawnSync(process.execPath, [resolve(web, '..', 'scripts', 'privacy-check.mjs'), '--dir', app], { cwd: web, stdio: 'inherit' });
if (pc.status !== 0) { console.error('e2e: the bundle privacy check failed'); process.exit(1); }

// 4. the engine: invite only, fresh ids every run
const users = {
  he: { carpenter: randomUUID(), noUpload: randomUUID() },
  en: { carpenter: randomUUID(), noUpload: randomUUID() },
};
const invited = [users.he.carpenter, users.he.noUpload, users.en.carpenter, users.en.noUpload];
const engineEnv = {
  ...base, RULER_ENV: 'development', AUTH_MODE: 'fake', DATA_MODE: 'memory', SPEND_MODE: 'memory', STORAGE_MODE: 'local',
  LOCAL_STORAGE_DIR: join(tmp, 'storage'), AUTO_MAP_PROVIDER: 'fake', RENDER_ENGINE: 'fake',
  MAX_PHOTOS_PER_PROJECT: '8', CAP_USER_DAILY_MAPS: cap, PYTHONIOENCODING: 'utf-8',
  INVITES: 'list', INVITE_ALLOWLIST: invited.join(','), RAW_UPLOAD_ALLOWLIST: `${users.he.carpenter},${users.en.carpenter}`,
};
children.push(spawn(py, ['-m', 'uvicorn', 'cloud_app:app', '--host', '127.0.0.1', '--port', String(enginePort), '--log-level', 'warning'],
  { cwd: server, env: engineEnv, stdio: ['ignore', 'inherit', 'inherit'] }));

// 5. the built app, its /cloud proxy to the engine
children.push(spawn(process.execPath, [vite, 'preview', '--mode', 'localtest', '--outDir', app, '--host', '127.0.0.1',
  '--port', String(appPort), '--strictPort', '--logLevel', 'warn'],
{ cwd: web, env: { ...base, RULER_ENV_DIR: envDir, RULER_CLOUD_PORT: String(enginePort) }, stdio: ['ignore', 'inherit', 'inherit'] }));

const appUrl = `http://127.0.0.1:${appPort}`;
async function waitOk(u) {
  for (let i = 0; i < 60; i++) {
    try { if ((await fetch(u)).ok) return true; } catch { /* not up yet */ }
    await new Promise((r) => setTimeout(r, 500));
  }
  return false;
}
for (const u of [`http://127.0.0.1:${enginePort}/api/v1/health`, `${appUrl}/app`, `${appUrl}/cloud/api/v1/health`]) {
  if (!await waitOk(u)) { console.error(`e2e: ${u} did not answer`); stop(); process.exit(1); }
}

// 6. the browser tests
const cli = join(web, 'node_modules', '@playwright', 'test', 'cli.js');
const pw = spawnSync(process.execPath, [cli, 'test', '--config', 'playwright.config.ts', ...process.argv.slice(2)], {
  cwd: web, stdio: 'inherit',
  env: { ...process.env, RULER_E2E_URL: appUrl, RULER_E2E_PHOTO: photo, RULER_E2E_CAP: cap, RULER_E2E_USERS: JSON.stringify(users) },
});
stop();
process.exit(pw.status ?? 1);
