// Child-process environments for the test runners (T-033 item 1: e2e.mjs, smoke.mjs, prod-bundle-check.mjs).
// A child (engine, vite, Playwright, vitest, the privacy check, git, Python) gets ONLY the variables in PASS that the
// caller's shell has, plus the runner's own test settings (RULER_ENV, AUTH_MODE, ports …), never the caller's whole
// environment, so a key set in the shell (e.g. SUPABASE_SECRET_KEY) can never reach a test process.
// selfCheck(): before a run, each child environment is rebuilt from a parent that holds fake secrets, handed to a probe
// child (node), and the probe reports the variable NAMES it got (never values) and whether the fake value arrived.
// Any name outside PASS + the names the runner lists for that child (an explicit list per child, T-035 item 3: never
// "whatever the runner's builder adds"), or the fake value itself → the run stops. The check must bite: a probe given
// the full environment, and a child given one unlisted runner name, both have to be flagged, else the self-test fails.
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

// the names one child got that are neither in PASS nor in that child's own list (`allow`)
function unlisted(build, allow, poisoned, canary) {
  const up = (k) => (process.platform === 'win32' ? k.toUpperCase() : k);
  const allowed = new Set([...PASS, ...allow].map(up));
  const built = Object.keys(build({})).filter((k) => !allowed.has(up(k)));   // what the runner adds, before any child
  const got = probe(build(poisoned), canary);
  return { extra: [...new Set([...built, ...got.keys.filter((k) => !allowed.has(up(k)))])], canary: got.canary };
}

/** builders: { name: (parentEnv) => childEnvObject }; allow: { name: [variable names the runner may add] } – an
 * explicit list for every child (a child without one is a problem). Returns the problems found (empty = clean). */
export function selfCheck(builders, allow) {
  const canary = `never_print_${randomUUID()}`;
  const poisoned = { ...process.env, SUPABASE_SECRET_KEY: canary, RULER_CHILDENV_CANARY: canary };
  const problems = [];
  for (const [name, build] of Object.entries(builders)) {
    const list = allow?.[name];
    if (!Array.isArray(list)) { problems.push(`${name}: no list of the runner's own variable names for this child`); continue; }
    const got = unlisted(build, list, poisoned, canary);
    if (got.extra.length) problems.push(`${name}: variables outside the allowlist reached the child: ${got.extra.join(', ')}`);
    if (got.canary) problems.push(`${name}: a fake secret set in the parent reached the child`);
  }
  for (const n of Object.keys(allow ?? {})) if (!(n in builders)) problems.push(`${n}: a list for a child that does not exist`);
  if (!probe(poisoned, canary).canary) problems.push('self-test: the probe did not see a fake secret it was given');
  // the check must bite on an unlisted runner name too: a child given one extra (harmless) name has to be flagged
  const odd = `RULER_UNLISTED_${randomUUID().slice(0, 8).toUpperCase()}`;
  const bite = unlisted((from) => childEnv({ [odd]: '1' }, from), [], poisoned, canary);
  if (!bite.extra.includes(odd)) problems.push('self-test: a runner variable outside the child\'s list was not flagged');
  return problems;
}

/** Runs selfCheck and stops the runner (exit 1) on any problem. */
export function requireCleanChildren(label, builders, allow) {
  const problems = selfCheck(builders, allow);
  if (problems.length) {
    for (const p of problems) console.error(`${label}: ${p}`);
    console.error(`${label}: FAILED – child environment check`);
    process.exit(1);
  }
  console.log(`${label}: child environments OK (${Object.keys(builders).length} children, allowlist + each child's listed names only, fake secret not passed)`);
}
