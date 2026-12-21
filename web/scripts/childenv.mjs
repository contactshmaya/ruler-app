// Child-process environments for the test runners (T-033 item 1: e2e.mjs, smoke.mjs, prod-bundle-check.mjs).
// A child (engine, vite, Playwright, vitest, the privacy check, git, Python) gets ONLY the variables in PASS that the
// caller's shell has, plus the runner's own test settings (RULER_ENV, AUTH_MODE, ports …), never the caller's whole
// environment, so a key set in the shell (e.g. SUPABASE_SECRET_KEY) can never reach a test process.
// selfCheck(): before a run, each child environment is rebuilt from a parent that holds fake secrets, handed to a probe
// child (node), and the probe reports the variable NAMES it got (never values) and whether the fake value arrived.
// Any name outside PASS + the runner's own settings, or the fake value itself → the run stops. The check must bite: a
// probe given the full environment has to be flagged, else the self-test fails.
import { spawnSync } from 'node:child_process';
import { randomUUID } from 'node:crypto';

// what node, Python, vite, Playwright and Chromium need on Windows / Linux / macOS (paths, temp, the browsers' folder).
// The second line: Windows system names that node (libuv) copies into every child on Windows even when the given
// environment leaves them out (seen in the probe), so they are listed rather than pretended away. None holds a key.
export const PASS = ['PATH', 'SYSTEMROOT', 'WINDIR', 'TEMP', 'TMP', 'TMPDIR', 'HOME', 'USERPROFILE', 'LOCALAPPDATA',
  'PLAYWRIGHT_BROWSERS_PATH',
  'SYSTEMDRIVE', 'HOMEDRIVE', 'HOMEPATH', 'USERDOMAIN', 'USERNAME', 'LOGONSERVER'];

/** The allowlisted variables of `from` (missing or empty ones left out) plus the runner's own settings. */
export function childEnv(extra = {}, from = process.env) {
  const env = {};
  for (const k of PASS) {
    const v = from[k];
    if (typeof v === 'string' && v !== '') env[k] = v;
  }
  return { ...env, ...extra };
}

// the probe prints variable names and one yes/no, never a value
const PROBE = 'const c=process.argv[1];process.stdout.write(JSON.stringify({keys:Object.keys(process.env),'
  + 'canary:Object.values(process.env).some((v)=>String(v).includes(c))}))';

function probe(env, canary) {
  const r = spawnSync(process.execPath, ['-e', PROBE, canary], { env, encoding: 'utf8' });
  if (r.status !== 0) throw new Error('childenv: the probe child did not run');
  return JSON.parse(r.stdout);
}

/** builders: { name: (parentEnv) => childEnvObject }. Returns the problems found (empty = clean). */
export function selfCheck(builders) {
  const canary = `never_print_${randomUUID()}`;
  const poisoned = { ...process.env, SUPABASE_SECRET_KEY: canary, RULER_CHILDENV_CANARY: canary };
  const problems = [];
  const up = (k) => (process.platform === 'win32' ? k.toUpperCase() : k);
  for (const [name, build] of Object.entries(builders)) {
    const allowed = new Set([...PASS, ...Object.keys(build({}))].map(up));
    const got = probe(build(poisoned), canary);
    const extra = got.keys.filter((k) => !allowed.has(up(k)));
    if (extra.length) problems.push(`${name}: variables outside the allowlist reached the child: ${extra.join(', ')}`);
    if (got.canary) problems.push(`${name}: a fake secret set in the parent reached the child`);
  }
  if (!probe(poisoned, canary).canary) problems.push('self-test: the probe did not see a fake secret it was given');
  return problems;
}

/** Runs selfCheck and stops the runner (exit 1) on any problem. */
export function requireCleanChildren(label, builders) {
  const problems = selfCheck(builders);
  if (problems.length) {
    for (const p of problems) console.error(`${label}: ${p}`);
    console.error(`${label}: FAILED – child environment check`);
    process.exit(1);
  }
  console.log(`${label}: child environments OK (${Object.keys(builders).length} children, allowlist only, fake secret not passed)`);
}
