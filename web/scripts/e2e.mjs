// npm run e2e – real-browser tests (Playwright, Chromium) of the app's main screens and the printed quote, $0 (T-032, D-198).
// Like scripts/smoke.mjs: a clean environment (no env file, no key is read), synthetic photos only (server/make_synthetic.py),
// fixed ports, everything stopped and the temp folder removed at the end. Steps:
//   0. the run lock of both ports (scripts/runlock.mjs, T-066): a second run stops at once, before any test
//   1. the ports must be free (a stale server there would answer instead of the fresh one)
//   2. the synthetic kitchen photo (1800 × 1200) and a 1000 px copy into a temp folder
//   3. the built app with the test login, as `npm run build:local` builds it (vite --mode localtest + the bundle
//      privacy check), into the temp folder (web/dist stays as it is); env files are read from an empty folder
//   4. the local engine as the pilot runs it: AUTH_MODE=fake, INVITES=list, fake map + render providers, in-memory data,
//      cap 5 maps a day; invited: one carpenter per language (with the photo-upload flag) and one login without it
//   5. `vite preview` of the built app, its /cloud proxy pointing at that engine (vite.config.ts, RULER_CLOUD_PORT)
//   6. playwright test (playwright.config.ts, e2e/*.e2e.ts); screenshots / traces only on failure, in web/e2e-results/
// Not part of `npm run check`, the smoke run or any build. Ports: RULER_E2E_PORT (engine, 8811) and +1 (app, 8812).
// T-033: every child (git, Python, vite, the privacy check, the engine, Playwright) gets only the allowlisted variables
// of scripts/childenv.mjs plus its own test settings, never the caller's environment; checked before the run starts
// (a fake secret set in the parent must not reach any child, else exit 1). The app is served with the same security
// headers and CSP as production (web/vercel.json, applied by vite.config.ts); a CSP violation fails the browser tests.
import { spawn, spawnSync } from 'node:child_process';
import { randomUUID } from 'node:crypto';
import { existsSync, mkdirSync, mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { childEnv, requireCleanChildren } from './childenv.mjs';
import { takenPorts } from './ports.mjs';
import { takePortLocks } from './runlock.mjs';
import { productionHeaders } from './vercel-headers.mjs';

const web = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const server = resolve(web, '..', 'server');
const venvPy = (srv) => join(srv, '.venv', process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python');
function mainServer() {
  const r = spawnSync('git', ['rev-parse', '--path-format=absolute', '--git-common-dir'], { cwd: web, encoding: 'utf8', env: childEnv() });
  return r.status === 0 && r.stdout.trim() ? join(dirname(r.stdout.trim()), 'server') : null;
}
const enginePort = Number(process.env.RULER_E2E_PORT || '8811');
const appPort = enginePort + 1;
const cap = '5';

// 0. T-066 (Vera, T-063 r2 review): the run lock of both ports first (scripts/runlock.mjs, as smoke.mjs), at once and
// before anything slow. The free-port check below alone left a window as long as the first run's start-up (synthetic
// photo, build, engine import): its ports stay free until its servers bind, so a second run started then passed the
// check and tested the first run's servers. Now that second run stops here, before any test; the lock goes at exit.
const lock = takePortLocks([enginePort, appPort], 'e2e');
if (!lock.ok) {
  console.error(`e2e: port ${lock.port} is held by another test run (process ${lock.pid > 0 ? lock.pid : 'starting'}) – wait for it to end or set RULER_E2E_PORT`);
  process.exit(1);
}
process.on('exit', lock.release);
for (const sig of ['SIGINT', 'SIGTERM']) process.on(sig, () => process.exit(130));

// 1. free ports only, checked first (T-045, Vera): the engine's and the app's port must be free on every local address
// and nothing may answer there – else the tests would run against whatever answers. Stop with the port and the reason.
const taken = await takenPorts({ engine: enginePort, app: appPort });
if (taken.length) {
  for (const t of taken) {
    console.error(`e2e: the ${t.name} port ${t.port} is taken (${t.why === 'answers' ? 'something answers there' : 'it cannot be bound'}) – stop what runs there or set RULER_E2E_PORT`);
  }
  process.exit(1);
}
const py = [process.env.RULER_PYTHON, venvPy(server), mainServer() && venvPy(mainServer())].find((p) => p && existsSync(p));
if (!py) { console.error('e2e: no Python found (set RULER_PYTHON to the server venv python)'); process.exit(2); }

// T-062: one pinned clock for the run (engine + browser). A run that crossed midnight in Israel reset the daily map
// limit halfway and its notice came back over later screens. The run's clock starts at 12:00 Israel time on the Israel
// date of "now" (the real time, or RULER_E2E_NOW, an ISO time, to try a given moment) and runs on from there, so no run
// crosses the engine's midnight. The engine runs on it through scripts/e2e_engine.py, the browser through
// e2e/helpers.ts pinClock; firstLoginSetup checks that both are on it.
const wallNow = process.env.RULER_E2E_NOW ? Date.parse(process.env.RULER_E2E_NOW) : Date.now();
if (!Number.isFinite(wallNow)) { console.error('e2e: RULER_E2E_NOW is not a readable ISO time'); process.exit(2); }
function israelNoon(ms) {
  const day = new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Jerusalem' }).format(ms);          // YYYY-MM-DD
  const [y, m, d] = day.split('-').map(Number);
  const noonUtc = Date.UTC(y, m - 1, d, 12);
  const off = new Intl.DateTimeFormat('en-US', { timeZone: 'Asia/Jerusalem', timeZoneName: 'longOffset' })
    .formatToParts(noonUtc).find((p) => p.type === 'timeZoneName').value;                            // GMT+02:00 / GMT+03:00
  const [, sign, hh, mm] = /GMT([+-])(\d\d):(\d\d)/.exec(off);
  return { day, ms: noonUtc - (sign === '-' ? -1 : 1) * (Number(hh) * 60 + Number(mm)) * 60000 };
}
const pin = israelNoon(wallNow);
const clockPin = new Date(pin.ms).toISOString();
const clockReal = String(Date.now());          // the real moment the pin stands for; both clocks run on from it
console.log(`e2e: the run's clock starts at ${clockPin} (12:00 Israel time, ${pin.day})`);

const tmp = mkdtempSync(join(tmpdir(), 'ruler-e2e-'));
const children = [];
const stop = () => { for (const c of children) { try { c.kill(); } catch { /* already gone */ } } };
process.on('exit', () => { stop(); rmSync(tmp, { recursive: true, force: true }); });

// every child's environment: the allowlist (scripts/childenv.mjs) + its own test settings, built from a parent env
const envDir = join(tmp, 'env');          // empty: vite reads no env file
mkdirSync(envDir);
const photo = join(tmp, 'syn1.jpg');
const smallPhoto = join(tmp, 'syn1-small.jpg');   // 1000 px: under the 1600 px rule (waits for "use it anyway")
// T-094 r2: the same kitchen at 1700 px wide; the e2e engine's fake map provider answers it as an unfinished map
// (the agent's deadline stop with a checked map), see scripts/e2e_engine.py UNFINISHED_W
const unfinishedPhoto = join(tmp, 'syn1-unfinished.jpg');
// T-095: the same kitchen at 1650 px wide; the e2e engine holds its automatic map while the hold file exists
// (scripts/e2e_engine.py HOLD_W), so the "still working" spec sees a running map, leaves the screen and comes back
const slowPhoto = join(tmp, 'syn1-slow.jpg');
const holdFile = join(tmp, 'map-hold');
const users = {                           // the engine: invite only, fresh ids every run
  // second: D-201 (another login, same device); multi: T-041 (a job with 3 photos, only photo 2 mapped);
  // kitchen: T-042 P1 (a job with 3 mapped photos: one numbering, a link, "Confirm all")
  // openings: T-045 (a job with 2 mapped photos, quoted and signed in the app, then measured: the Openings step)
  // feedback: T-047 (an old outbox note goes at login, a new note is sent, an offline note waits and goes later)
  // phone: T-048 (the screens and the map editor at phone width, 390 × 844 and 360 × 780)
  // hint: T-058 (the straight-on line on the photos screen: 0, 1+, full and closed jobs)
  // scale: T-055 / T-054 (the scale screen on a touch phone: page scroll over the photo, the tile points' cross, drag, pen)
  // session: T-056 (an expired login shows no job; back on the same step after the email login, no second code setup;
  // a new device knows the account's code); offline: T-056 r2 (a code set while the engine can't be reached is kept
  // and reaches the engine at the next online look)
  // zoom: T-053 (pinch-zoom / pan on the scale photo and the preview; the preview button waits for the picture)
  // unfinished: T-094 (an automatic map that came back unfinished: the processing screen's "needs checking" notice)
  // waiting: T-095 (a map that takes long: elapsed time, the calmer line, leave the screen and come back)
  // paper: T-116 (the estimate printed to sign by hand, then marked signed on paper: measuring opens as after a screen signature)
  // tapflash: T-121 (a colour swatch tap in the editor flashes the fronts it paints, then the colour applies)
  // summary: T-122 (the summary bar on the map, preview and quote screens; the turn-sideways hint on an upright phone)
  // setup: T-123 (job setup and the first-run pricing steps, one question per step, phone + tablet)
  // sidepanels: T-130 (the side panels line on the price step reaches the customer's estimate; phone + tablet)
  // notquoted: T-131 part 1 (the two reasons for "not in quote" in the editor; the quote's "fronts to measure on site")
  // t152: T-152 (stack 2 owner's eye: colour row, phone preview button, quote numbers – layout checks + shots)
  // t155: T-155 r2 (a map edit whose save is still on its way survives the job opening again at once)
  // t164: T-164 (the editor's pair marks: «|» two doors side by side, «=» stacked, «≈» probably; phone + tablet)
  // t160: T-160 (an open bay over a toe kick asks "missing front?"; "leave it" stays after a reload; phone + tablet)
  // t137: T-137 (one front name everywhere, plinth wording, the picture's colour – owner's-eye shots, phone + tablet)
  // t145: T-145 (the carpenter-only reminder for fronts trimmed under the worktop; never on the customer copy)
  he: { carpenter: randomUUID(), noUpload: randomUUID(), second: randomUUID(), multi: randomUUID(), kitchen: randomUUID(), openings: randomUUID(), phone: randomUUID(), feedback: randomUUID(), hint: randomUUID(), scale: randomUUID(), session: randomUUID(), offline: randomUUID(), zoom: randomUUID(), unfinished: randomUUID(), waiting: randomUUID(), paper: randomUUID(), tapflash: randomUUID(), summary: randomUUID(), setup: randomUUID(), sidepanels: randomUUID(), notquoted: randomUUID(), t137: randomUUID(), t145: randomUUID(), t152: randomUUID(), t155: randomUUID(), t160: randomUUID(), t164: randomUUID() },
  en: { carpenter: randomUUID(), noUpload: randomUUID(), second: randomUUID(), multi: randomUUID(), kitchen: randomUUID(), openings: randomUUID(), phone: randomUUID(), feedback: randomUUID(), hint: randomUUID(), scale: randomUUID(), session: randomUUID(), offline: randomUUID(), zoom: randomUUID(), unfinished: randomUUID(), waiting: randomUUID(), paper: randomUUID(), tapflash: randomUUID(), summary: randomUUID(), setup: randomUUID(), sidepanels: randomUUID(), notquoted: randomUUID(), t137: randomUUID(), t145: randomUUID(), t152: randomUUID(), t155: randomUUID(), t160: randomUUID(), t164: randomUUID() },
};
const invited = [users.he.carpenter, users.he.noUpload, users.he.second, users.he.multi, users.he.kitchen, users.he.openings, users.he.phone, users.he.feedback, users.he.hint, users.he.scale, users.he.session, users.he.offline, users.he.zoom, users.he.unfinished, users.he.waiting, users.he.paper, users.he.tapflash, users.he.summary, users.he.setup, users.he.sidepanels, users.he.notquoted, users.he.t137, users.he.t145, users.he.t152, users.he.t155, users.he.t160, users.he.t164,
  users.en.carpenter, users.en.noUpload, users.en.second, users.en.multi, users.en.kitchen, users.en.openings, users.en.phone, users.en.feedback, users.en.hint, users.en.scale, users.en.session, users.en.offline, users.en.zoom, users.en.unfinished, users.en.waiting, users.en.paper, users.en.tapflash, users.en.summary, users.en.setup, users.en.sidepanels, users.en.notquoted, users.en.t137, users.en.t145, users.en.t152, users.en.t155, users.en.t160, users.en.t164];
const appUrl = `http://127.0.0.1:${appPort}`;
// T-073: the simulator's demo access code for this run only: a fake random value (never the owner's), and a synthetic
// fallback gallery (drawn kitchen only) in the temp folder
const simCode = `e2e-${randomUUID().slice(0, 12)}`;
const simGallery = join(tmp, 'sim-gallery');
const envs = {
  python: (from) => childEnv({}, from),
  build: (from) => childEnv({ RULER_ENV_DIR: envDir }, from),
  privacy: (from) => childEnv({}, from),
  engine: (from) => childEnv({
    RULER_ENV: 'development', AUTH_MODE: 'fake', DATA_MODE: 'memory', SPEND_MODE: 'memory', STORAGE_MODE: 'local',
    LOCAL_STORAGE_DIR: join(tmp, 'storage'), AUTO_MAP_PROVIDER: 'fake', RENDER_ENGINE: 'fake',
    MAX_PHOTOS_PER_PROJECT: '8', CAP_USER_DAILY_MAPS: cap, PYTHONIOENCODING: 'utf-8',
    SIM_DEMO_CODE: simCode, SIM_GALLERY_DIR: simGallery,
    INVITES: 'list', INVITE_ALLOWLIST: invited.join(','), RAW_UPLOAD_ALLOWLIST: `${users.he.carpenter},${users.en.carpenter},${users.he.multi},${users.en.multi},${users.he.kitchen},${users.en.kitchen},${users.he.openings},${users.en.openings},${users.he.phone},${users.en.phone},${users.he.hint},${users.en.hint},${users.he.scale},${users.en.scale},${users.he.zoom},${users.en.zoom},${users.he.unfinished},${users.en.unfinished},${users.he.waiting},${users.en.waiting},${users.he.paper},${users.en.paper},${users.he.tapflash},${users.en.tapflash},${users.he.summary},${users.en.summary},${users.he.sidepanels},${users.en.sidepanels},${users.he.notquoted},${users.en.notquoted},${users.he.t137},${users.en.t137},${users.he.t145},${users.en.t145},${users.he.t152},${users.en.t152},${users.he.t155},${users.en.t155},${users.he.t160},${users.en.t160},${users.he.t164},${users.en.t164}`,
    E2E_MAP_HOLD: holdFile,
  }, from),
  preview: (from) => childEnv({ RULER_ENV_DIR: envDir, RULER_CLOUD_PORT: String(enginePort) }, from),
  playwright: (from) => childEnv({ RULER_E2E_URL: appUrl, RULER_E2E_PHOTO: photo, RULER_E2E_SMALL: smallPhoto, RULER_E2E_UNFINISHED: unfinishedPhoto, RULER_E2E_SLOW: slowPhoto, RULER_E2E_HOLD: holdFile, RULER_E2E_CAP: cap,
    RULER_E2E_USERS: JSON.stringify(users), RULER_E2E_CLOCK_PIN: clockPin, RULER_E2E_CLOCK_REAL: clockReal,
    RULER_E2E_SIM_CODE: simCode,
    // T-042: optional folder for the owner's-eye screenshots of the Kitchen step (synthetic kitchen only); off when unset
    ...(process.env.RULER_E2E_SHOTS ? { RULER_E2E_SHOTS: process.env.RULER_E2E_SHOTS } : {}) }, from),
};
// T-035 item 3: the names each child may get on top of the allowlist, written out (not read from the builders above),
// so a name a builder adds by mistake stops the run
const ENGINE_NAMES = ['RULER_ENV', 'AUTH_MODE', 'DATA_MODE', 'SPEND_MODE', 'STORAGE_MODE', 'LOCAL_STORAGE_DIR', 'AUTO_MAP_PROVIDER',
  'RENDER_ENGINE', 'MAX_PHOTOS_PER_PROJECT', 'CAP_USER_DAILY_MAPS', 'PYTHONIOENCODING', 'INVITES', 'INVITE_ALLOWLIST', 'RAW_UPLOAD_ALLOWLIST',
  'SIM_DEMO_CODE', 'SIM_GALLERY_DIR', 'E2E_MAP_HOLD'];
requireCleanChildren('e2e', envs, {
  python: [], build: ['RULER_ENV_DIR'], privacy: [], engine: ENGINE_NAMES, preview: ['RULER_ENV_DIR', 'RULER_CLOUD_PORT'],
  playwright: ['RULER_E2E_URL', 'RULER_E2E_PHOTO', 'RULER_E2E_SMALL', 'RULER_E2E_UNFINISHED', 'RULER_E2E_SLOW', 'RULER_E2E_HOLD', 'RULER_E2E_CAP', 'RULER_E2E_USERS', 'RULER_E2E_CLOCK_PIN',
    'RULER_E2E_CLOCK_REAL', 'RULER_E2E_SHOTS', 'RULER_E2E_SIM_CODE'],
});

// 2. the synthetic kitchen
const mk = spawnSync(py, ['-I', '-c', `
import sys, cv2
sys.path.insert(0, ${JSON.stringify(server)})
import make_synthetic as m
m.main()
img = cv2.imread(str(m.OUT / "images" / "syn1.jpg"))
assert img.shape[:2] == (1200, 1800), img.shape
cv2.imwrite(${JSON.stringify(photo)}, img)
cv2.imwrite(${JSON.stringify(smallPhoto)}, cv2.resize(img, (1000, 667)))
cv2.imwrite(${JSON.stringify(unfinishedPhoto)}, cv2.resize(img, (1700, 1133)))
cv2.imwrite(${JSON.stringify(slowPhoto)}, cv2.resize(img, (1650, 1100)))
# T-073: the simulator's fallback gallery, drawn kitchen only: before + two colours
import json, os, numpy as np
k = os.path.join(${JSON.stringify(simGallery)}, "demo", "k1")
os.makedirs(k)
small = cv2.resize(img, (900, 600))
cv2.imwrite(os.path.join(k, "before.jpg"), small)
bright = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY) > 215
for code, bgr in (("P236", (148, 174, 157)), ("P402", (87, 62, 46))):
    out = small.copy(); out[bright] = bgr
    cv2.imwrite(os.path.join(k, code + ".jpg"), out)
open(os.path.join(${JSON.stringify(simGallery)}, "demo", "manifest.json"), "w").write(json.dumps(
    {"kitchens": [{"id": "k1", "variants": [{"colour_code": "P236"}, {"colour_code": "P402"}]}]}))
`], { stdio: 'inherit', env: envs.python(process.env) });
if (mk.status !== 0) process.exit(mk.status ?? 1);

// 3. the local build (build:local's vite step and its bundle check, into the temp folder)
const app = join(tmp, 'app');
const vite = join(web, 'node_modules', 'vite', 'bin', 'vite.js');
const b = spawnSync(process.execPath, [vite, 'build', '--mode', 'localtest', '--outDir', app, '--emptyOutDir', '--logLevel', 'warn'],
  { cwd: web, env: envs.build(process.env), stdio: 'inherit' });
if (b.status !== 0) { console.error('e2e: the local build failed'); process.exit(1); }
const pc = spawnSync(process.execPath, [resolve(web, '..', 'scripts', 'privacy-check.mjs'), '--dir', app],
  { cwd: web, env: envs.privacy(process.env), stdio: 'inherit' });
if (pc.status !== 0) { console.error('e2e: the bundle privacy check failed'); process.exit(1); }

// 4. the engine: invite only (one carpenter per language with the photo-upload flag, one login without it); cloud_app's
// start-up on the run's pinned clock (T-062, scripts/e2e_engine.py)
children.push(spawn(py, [join(web, 'scripts', 'e2e_engine.py'), server, clockPin, clockReal, String(enginePort)],
  { cwd: server, env: envs.engine(process.env), stdio: ['ignore', 'inherit', 'inherit'] }));

// 5. the built app, its /cloud proxy to the engine; the production headers + CSP (web/vercel.json via vite.config.ts)
children.push(spawn(process.execPath, [vite, 'preview', '--mode', 'localtest', '--outDir', app, '--host', '127.0.0.1',
  '--port', String(appPort), '--strictPort', '--logLevel', 'warn'],
{ cwd: web, env: envs.preview(process.env), stdio: ['ignore', 'inherit', 'inherit'] }));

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
// T-045 (Vera): what answered must be our own engine and app – a child that quit (its port taken after the check) fails
const quit = children.filter((c) => c.exitCode !== null || c.signalCode !== null);
if (quit.length) { console.error(`e2e: ${quit.length} of the started servers quit (port taken?) – the answers came from something else`); stop(); process.exit(1); }
// the app page carries every production header with vercel.json's exact value (else the CSP would not be under test)
const page = await fetch(`${appUrl}/app`);
const wrong = Object.entries(productionHeaders()).filter(([k, v]) => page.headers.get(k) !== v).map(([k]) => k);
if (wrong.length) { console.error(`e2e: the app is not served with the production headers: ${wrong.join(', ')}`); stop(); process.exit(1); }
// T-073: the simulator page is served (same index.html) with the noindex header
const simPage = await fetch(`${appUrl}/s/demo`);
if (!simPage.ok || simPage.headers.get('x-robots-tag') !== 'noindex, nofollow') { console.error('e2e: /s/demo is not served with X-Robots-Tag noindex'); stop(); process.exit(1); }

// 6. the browser tests
const cli = join(web, 'node_modules', '@playwright', 'test', 'cli.js');
const pw = spawnSync(process.execPath, [cli, 'test', '--config', 'playwright.config.ts', ...process.argv.slice(2)], {
  cwd: web, stdio: 'inherit', env: envs.playwright(process.env),
});
stop();
process.exit(pw.status ?? 1);