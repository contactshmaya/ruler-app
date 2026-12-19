// npm run check:deps – the web scripts use web/node_modules only, at the lockfile's versions (T-027 audit fix 4).
// Node and Vite look for a package in every parent folder's node_modules too, so a package missing here can be picked
// up silently from a stray folder higher up (C:\DIR\node_modules had an older @supabase/supabase-js). This check runs
// before every build / test / smoke script and fails if:
//   1. a package the lockfile installs at the top level (node_modules/<name>) is missing from web/node_modules or has
//      another version than the lockfile says;
//   2. a direct dependency of package.json resolves (as the app's code would, from web/src) to a file outside
//      web/node_modules.
// No network, no install, no keys. Fix: `npm ci` in web/. Exit 1 on any finding.
import { existsSync, readFileSync, realpathSync } from 'node:fs';
import { createRequire } from 'node:module';
import { dirname, join, relative, resolve, sep } from 'node:path';
import { fileURLToPath } from 'node:url';

const web = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const nm = join(web, 'node_modules');
const readJson = (p) => JSON.parse(readFileSync(p, 'utf8'));
const pkg = readJson(join(web, 'package.json'));
const lock = readJson(join(web, 'package-lock.json'));
const problems = [];

if (!existsSync(nm)) {
  console.error('deps check FAILED: web/node_modules is missing – run `npm ci` in web/');
  process.exit(1);
}
const nmReal = realpathSync(nm) + sep;
const inside = (p) => realpathSync(p).startsWith(nmReal);

// 1. every top-level lockfile package, at its locked version
let top = 0;
for (const [key, entry] of Object.entries(lock.packages ?? {})) {
  if (!key.startsWith('node_modules/') || key.indexOf('/node_modules/', 1) > 0 || entry.link) continue;
  const name = key.slice('node_modules/'.length);
  top++;
  const pj = join(nm, ...name.split('/'), 'package.json');
  if (!existsSync(pj)) {
    if (!entry.optional && !entry.peer) problems.push(`${name} is not in web/node_modules (lockfile ${entry.version})`);
    continue;
  }
  const v = readJson(pj).version;
  if (v !== entry.version) problems.push(`${name} is ${v} in web/node_modules, the lockfile says ${entry.version}`);
}

// 2. direct dependencies resolve inside web/node_modules (from where the app's code sits)
const req = createRequire(join(web, 'src', 'deps-check.js'));
const direct = Object.keys({ ...pkg.dependencies, ...pkg.devDependencies });
for (const name of direct) {
  const locked = lock.packages?.[`node_modules/${name}`]?.version;
  const want = { ...pkg.dependencies, ...pkg.devDependencies }[name];
  if (locked !== want) problems.push(`${name}: package.json pins ${want}, the lockfile has ${locked ?? 'nothing'}`);
  let where = null;
  for (const spec of [name, `${name}/package.json`]) {
    try { where = req.resolve(spec); break; } catch { /* types-only or exports without that entry: try the next */ }
  }
  if (where === null) {
    if (!existsSync(join(nm, ...name.split('/'), 'package.json'))) problems.push(`${name} does not resolve at all`);
  } else if (!inside(where)) {
    problems.push(`${name} resolves outside web/node_modules: ${relative(web, where)}`);
  }
}

if (problems.length) {
  console.error('deps check FAILED (run `npm ci` in web/):\n  ' + problems.join('\n  '));
  process.exit(1);
}
const sb = readJson(join(nm, '@supabase', 'supabase-js', 'package.json')).version;
console.log(`deps check: ${top} lockfile packages in web/node_modules at their locked versions, ${direct.length} direct ` +
  `dependencies resolve inside it (@supabase/supabase-js ${sb}), OK`);
