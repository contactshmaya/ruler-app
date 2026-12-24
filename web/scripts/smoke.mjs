// npm run smoke – the app shell's core against a real local cloud engine, $0, synthetic kitchen only.
// Starts server/cloud_app.py (AUTH_MODE=fake, fake map + render providers, in-memory data, temp storage) on
// 127.0.0.1:RULER_SMOKE_PORT (8799), makes the synthetic photos (server/make_synthetic.py), runs smoke/*.smoke.ts,
// stops the engine. T-031: also a second, invite-only engine on RULER_SMOKE_PORT + 1 (smoke/carpenter.smoke.ts). Python: RULER_PYTHON, server/.venv, or the main checkout's server/.venv. No keys are read or needed.
import { spawn, spawnSync } from 'node:child_process';
import { randomUUID } from 'node:crypto';
import { existsSync, mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { childEnv, requireCleanChildren } from './childenv.mjs';
import { takenPorts } from './ports.mjs';
import { takePortLocks } from './runlock.mjs';

const web = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const server = resolve(web, '..', 'server');
// the venv: RULER_PYTHON, else this checkout's server/.venv, else the main checkout's (a git worktree has no venv)
const venvPy = (srv) => join(srv, '.venv', process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python');
function mainServer() {
  const r = spawnSync('git', ['rev-parse', '--path-format=absolute', '--git-common-dir'], { cwd: web, encoding: 'utf8', env: childEnv() });
  return r.status === 0 && r.stdout.trim() ? join(dirname(r.stdout.trim()), 'server') : null;
}
const py = [process.env.RULER_PYTHON, venvPy(server), mainServer() && venvPy(mainServer())].find((p) => p && existsSync(p));
if (!py) { console.error('smoke: no Python found (set RULER_PYTHON to the server venv python)'); process.exit(2); }
const port = process.env.RULER_SMOKE_PORT || '8799';
const cap = '5';
// T-063: both engine ports must be free before anything starts (as e2e.mjs, T-045). Two smoke runs at once (another
// checkout or agent on the same default ports) made the second run's engines fail to bind while its tests talked to
// the first run's engines (another invite list, stopped halfway): 10/37 failed. Now that is a clear stop instead.
// T-063 r2: first the run lock of both ports (scripts/runlock.mjs), at once and before anything slow: a second run
// started during the first one's start-up (its ports still free) stops here, before any test.
const lock = takePortLocks([Number(port), Number(port) + 1], 'smoke');
if (!lock.ok) {
  console.error(`smoke: port ${lock.port} is held by another test run (process ${lock.pid > 0 ? lock.pid : 'starting'}) – wait for it to end or set RULER_SMOKE_PORT`);
  process.exit(1);
}
process.on('exit', lock.release);
for (const sig of ['SIGINT', 'SIGTERM']) process.on(sig, () => process.exit(130));
const taken = await takenPorts({ engine: Number(port), 'invite-only engine': Number(port) + 1 });
if (taken.length) {
  for (const t of taken) {
    console.error(`smoke: the ${t.name} port ${t.port} is taken (${t.why === 'answers' ? 'something answers there' : 'it cannot be bound'}) – stop what runs there or set RULER_SMOKE_PORT`);
  }
  process.exit(1);
}
const tmp = mkdtempSync(join(tmpdir(), 'ruler-smoke-'));

// synthetic photos: the generated kitchen (1800 × 1200) and a 1000 px copy for the small-photo rule
const mk = spawnSync(py, ['-I', '-c', `
import sys, cv2
sys.path.insert(0, ${JSON.stringify(server)})
import make_synthetic as m
m.main()
img = cv2.imread(str(m.OUT / "images" / "syn1.jpg"))
cv2.imwrite(${JSON.stringify(join(tmp, 'syn1.jpg'))}, img)
cv2.imwrite(${JSON.stringify(join(tmp, 'syn1-small.jpg'))}, cv2.resize(img, (1000, 667)))
`], { stdio: 'inherit', env: childEnv() });
if (mk.status !== 0) process.exit(mk.status ?? 1);

// a clean environment: only the allowlist of scripts/childenv.mjs + the test settings (T-033), never the caller's shell
const engineSettings = {
  RULER_ENV: 'development', AUTH_MODE: 'fake', DATA_MODE: 'memory', SPEND_MODE: 'memory', STORAGE_MODE: 'local',
  LOCAL_STORAGE_DIR: join(tmp, 'storage'), AUTO_MAP_PROVIDER: 'fake', RENDER_ENGINE: 'fake',
  MAX_PHOTOS_PER_PROJECT: '8', CAP_USER_DAILY_MAPS: cap, PYTHONIOENCODING: 'utf-8',
  STRAIGHTEN_PREVIEW: 'stub',                                  // T-023: the "align fronts" step's stub, flag on
};
// T-031: a second engine as the pilot runs it, invite only (INVITES=list, fake login only): the carpenter is invited
// and may upload photos (D-196 flag); a second invited login may not upload; any other login is not invited.
// Its own storage folder and port (RULER_SMOKE_PORT + 1); the same cap. Fresh ids every run.
const invitePort = String(Number(port) + 1);
const carpenter = randomUUID();
const noUpload = randomUUID();
const inviteSettings = {
  ...engineSettings, LOCAL_STORAGE_DIR: join(tmp, 'storage-invite'),
  INVITES: 'list', INVITE_ALLOWLIST: `${carpenter},${noUpload}`, RAW_UPLOAD_ALLOWLIST: carpenter,
};
const url = `http://127.0.0.1:${port}`;
const inviteUrl = `http://127.0.0.1:${invitePort}`;
const envs = {
  engine: (from) => childEnv(engineSettings, from),
  inviteEngine: (from) => childEnv(inviteSettings, from),
  vitest: (from) => childEnv({ RULER_SMOKE_URL: url, RULER_SMOKE_PHOTO: join(tmp, 'syn1.jpg'), RULER_SMOKE_SMALL: join(tmp, 'syn1-small.jpg'),
    RULER_SMOKE_CAP: cap, RULER_SMOKE_INVITE_URL: inviteUrl, RULER_SMOKE_CARPENTER: carpenter, RULER_SMOKE_NO_UPLOAD: noUpload }, from),
};
// T-035 item 3: the names each child may get on top of the allowlist, written out (not read from the settings above),
// so a name added there by mistake stops the run
const ENGINE_NAMES = ['RULER_ENV', 'AUTH_MODE', 'DATA_MODE', 'SPEND_MODE', 'STORAGE_MODE', 'LOCAL_STORAGE_DIR', 'AUTO_MAP_PROVIDER',
  'RENDER_ENGINE', 'MAX_PHOTOS_PER_PROJECT', 'CAP_USER_DAILY_MAPS', 'PYTHONIOENCODING', 'STRAIGHTEN_PREVIEW'];
requireCleanChildren('smoke', envs, {
  engine: ENGINE_NAMES,
  inviteEngine: [...ENGINE_NAMES, 'INVITES', 'INVITE_ALLOWLIST', 'RAW_UPLOAD_ALLOWLIST'],
  vitest: ['RULER_SMOKE_URL', 'RULER_SMOKE_PHOTO', 'RULER_SMOKE_SMALL', 'RULER_SMOKE_CAP', 'RULER_SMOKE_INVITE_URL',
    'RULER_SMOKE_CARPENTER', 'RULER_SMOKE_NO_UPLOAD'],
});
const start = (p, e) => spawn(py, ['-m', 'uvicorn', 'cloud_app:app', '--host', '127.0.0.1', '--port', p, '--log-level', 'warning'],
  { cwd: server, env: e, stdio: ['ignore', 'inherit', 'inherit'] });
const engines = [start(port, envs.engine(process.env)), start(invitePort, envs.inviteEngine(process.env))];
const stop = () => { for (const e of engines) { try { e.kill(); } catch { /* already gone */ } } };
process.on('exit', () => { stop(); rmSync(tmp, { recursive: true, force: true }); });

for (const u of [url, inviteUrl]) {
  let up = false;
  for (let i = 0; i < 60 && !up; i++) {
    try { up = (await fetch(`${u}/api/v1/health`)).ok; } catch { await new Promise((r) => setTimeout(r, 500)); }
  }
  if (!up) { console.error(`smoke: the engine at ${u} did not start`); stop(); process.exit(1); }
}
// T-063: what answered must be our own engines – one that quit (its port taken after the check) fails the run
const quit = engines.filter((e) => e.exitCode !== null || e.signalCode !== null);
if (quit.length) { console.error(`smoke: ${quit.length} of the started engines quit (port taken?) – the answers came from something else`); stop(); process.exit(1); }

const vitest = spawnSync(process.execPath, [join(web, 'node_modules', 'vitest', 'vitest.mjs'), 'run', '--config', 'vitest.smoke.config.ts'], {
  cwd: web, stdio: 'inherit', env: envs.vitest(process.env),
});
stop();
process.exit(vitest.status ?? 1);
