// Privacy + secret check before every commit (app-CLAUDE §1, §2). No dependencies. Exit 1 on any finding.
//   node scripts/privacy-check.mjs            -> checks the files git would commit (tracked + staged)
//   node scripts/privacy-check.mjs --dir web/dist  -> scans a built bundle for key patterns (build check)
//   … --dir web/dist --prod  -> also fails on any fake-login marker (production bundle: no test login, T-013d)
//   node scripts/privacy-check.mjs --dir <tree> --source  -> a source tree (e.g. `git archive` → tar): the normal mode's
//        rules exactly (no bundle allowance), on the folder's files instead of git's list (T-076)
//   node scripts/privacy-check.mjs --self-test  -> only the key-pattern self-test (it also runs before every scan)
import { execSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { mkdtempSync, mkdirSync, readdirSync, readFileSync, rmSync, statSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

const IMAGE = /\.(jpe?g|png|heic|heif|webp)$/i;
const IMAGE_OK = /^(web\/public\/|tests\/fixtures\/synthetic\/)/;
// D-240 (owner, 2026-12-24; T-080): the Formex logo + the 10 shown swatches are committed for the live demo, served only
// behind the demo code. Exactly these 11 paths, fully anchored: no folder or wildcard allowance; the hidden colours
// (AC07, AC11), any other file, subfolder or maker stay flagged (self-test below). Content-bound (CTO): each path passes
// only when the file's SHA-256 is the one pinned here (= the D-240 table in that folder's SOURCES.md); a missing,
// unreadable or changed file at an allowed path is flagged.
const D240_FORMEX = /^server\/sim\/makers\/formex\/(logo\.png|ac0[1-6]\.jpg|ac0[89]\.jpg|ac1[04]\.jpg)$/;
const D240_FORMEX_SHA256 = {
  'logo.png': '4ef581d5091bf1b2947e799867ab7dc395bc646b5e3bd9833298edab9e806881',
  'ac01.jpg': 'c85f1eb35b43a9d5e1a0a0bd05980f7f837d0481320e08c71fd3f5e3cd23dee2',
  'ac02.jpg': 'f2a2b5855e855adcaa5960a88c2efe735adcb21ccdb000479efedfc11beb8d26',
  'ac03.jpg': '9de45722d4e3fe6979e54b912f6a0bc6ce155a0249b16452963a464073e38407',
  'ac04.jpg': '038cc904dfc2db3bccc4d62192efad410e88b8c379cb92bd1862d4618b51854c',
  'ac05.jpg': 'e42b6c6d33770b6ce6153c8f179fbae75ff662e877441326a3310fd73dee5ea5',
  'ac06.jpg': '566887fab7b4bde80896aefa2e9c8a0dc1cd6ff07688f5b602cb7e8d858d17ab',
  'ac08.jpg': '5f597ed08998d924e298edaa67b4d18b4c15d9a20581c71bc1385f4fe0ec8152',
  'ac09.jpg': 'cc809e8345cfcb76f958ed8fa947843715c06a609b3d17df1c5d7960346988c7',
  'ac10.jpg': 'eb889a3e088dd5d7ae65376f7cdc5937cfa69e66bcc25863c58d4cfece16959e',
  'ac14.jpg': '09f9ffa598e7bf1504727a973cd789a1adfa6bf37e0359504ba6cedd3bd4cad5',
};
const sha256 = (b) => createHash('sha256').update(b).digest('hex');
// `f` = the path as listed (repo-relative), `full` = where its bytes are on disk
function imageFlagged(f, full) {
  if (!IMAGE.test(f) || IMAGE_OK.test(f)) return false;
  const m = D240_FORMEX.exec(f);
  if (!m || !Object.hasOwn(D240_FORMEX_SHA256, m[1])) return true;
  try { return sha256(readFileSync(full)) !== D240_FORMEX_SHA256[m[1]]; } catch { return true; }
}
const FOLDERS = /(^|\/)(images|refs|output|data|node_modules|venv|\.venv)\//;
const SECRET_FILE = /(^|\/)\.env(\.|$)|\.(pem|key)$/;
// Key patterns (T-027 audit fix 2). `bundleOk` patterns may appear in a built bundle (the public Supabase key is meant to
// ship there, app-CLAUDE §2) but never in a file git would commit.
const SECRETS = [
  { name: 'Anthropic key', re: /sk-ant-[A-Za-z0-9_-]{10,}/ },
  { name: 'generic sk- key', re: /\bsk-[A-Za-z0-9]{20,}/ },
  { name: 'JWT (Supabase legacy service / anon key)', re: /eyJhbGciOi[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{20,}/ },
  { name: 'Supabase secret key', re: /\bsb_secret_[A-Za-z0-9_-]{10,}/g },
  { name: 'Supabase publishable key', re: /\bsb_publishable_[A-Za-z0-9_-]{10,}/g, bundleOk: true },
  { name: 'Supabase access token', re: /\bsbp_[A-Za-z0-9]{20,}/ },
  { name: 'fal key', re: /\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}:[0-9a-f]{32}\b/ },
  { name: 'Google / Gemini API key', re: /\bAIza[0-9A-Za-z_-]{30,}/ },
  { name: 'GitHub token', re: /\b(gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,})/ },
  { name: 'Stripe live key', re: /\b[sr]k_live_[A-Za-z0-9]{20,}/ },
  { name: 'service role key name', re: /SUPABASE_SERVICE_ROLE/i },
  { name: 'service role name', re: /service_role/i, rolePathsOk: true },
  { name: 'private key', re: /-----BEGIN [A-Z ]*PRIVATE KEY-----/ },
];
// T-030 (CTO level 1): the Postgres role name itself (exactly `service` + `_role`, lower case, whole word) is allowed in
// these 4 paths only, where GRANTs and the privilege-matrix check must name it. `SUPABASE_SERVICE_ROLE` and every
// key-shaped value stay banned there too; any other spelling or path is still a finding.
const ROLE_NAME_PATHS = [/^supabase\/migrations\/[^/]+\.sql$/, /^server\/scripts\/rls_check\.py$/,
  /^server\/scripts\/expected_privileges\.json$/, /^server\/tests\/test_rls_check\.py$/];
const ROLE_NAME = /\bservice_role\b/g;
// Obvious test values in the server tests (`sb_secret_test_only`, `…_never_printed`) are not keys.
const FAKE_VALUE = /test_only|never_print/i;

// `path` is relative to the checked tree in both modes (repo root, or the --dir folder), so the T-030 list above is the
// one allowance for both (T-076: `--dir` on a `git archive` of the repo must give the same result as the normal mode).
function secretHits(text, bundle, path = '') {
  const hits = [];
  const roleOk = ROLE_NAME_PATHS.some((p) => p.test(path));
  for (const { name, re, bundleOk, rolePathsOk } of SECRETS) {
    if (bundle && bundleOk) continue;
    if (rolePathsOk && roleOk) text = text.replace(ROLE_NAME, '');
    if (re.global) {
      for (const m of text.matchAll(re)) if (!FAKE_VALUE.test(m[0])) { hits.push(name); break; }
    } else if (re.test(text)) hits.push(name);
  }
  return hits;
}

// Self-test on every run: each pattern must catch a synthetic fake value built here at runtime (no key-shaped string
// sits in this file), and the test values / the bundle allowance must behave as described.
function selfTest() {
  const r = (n, abc = 'aB3dE5gH7jK9mN1pQ2rS4tU6vW8xY0z') => abc.repeat(3).slice(0, n);
  const hex = (n) => 'a1b2c3d4e5f60789'.repeat(4).slice(0, n);
  const cases = [
    ['Anthropic key', ['sk', 'ant', 'api03', r(40)].join('-')],
    ['generic sk- key', 'sk' + '-' + r(32)],
    ['JWT (Supabase legacy service / anon key)', 'eyJhbGciOi' + r(30) + '.' + r(30)],
    ['Supabase secret key', 'sb_' + 'secret_' + r(31)],
    ['Supabase publishable key', 'sb_' + 'publishable_' + r(31)],
    ['Supabase access token', 'sbp' + '_' + hex(40)],
    ['fal key', [hex(8), hex(4), hex(4), hex(4), hex(12)].join('-') + ':' + hex(32)],
    ['Google / Gemini API key', 'AI' + 'za' + r(35)],
    ['GitHub token', 'gh' + 'p_' + r(36)],
    ['Stripe live key', 'sk' + '_live_' + r(24)],
    ['service role key name', 'SUPABASE_' + 'SERVICE' + '_ROLE'],
    ['service role name', 'service' + '_role'],
    ['private key', '-----BEGIN ' + 'RSA PRIVATE KEY-----'],
  ];
  const bad = [];
  if (cases.length !== SECRETS.length) bad.push(`self-test covers ${cases.length} of ${SECRETS.length} patterns`);
  for (const [name, fake] of cases) {
    if (!secretHits(`x = "${fake}";`, false).includes(name)) bad.push(`pattern "${name}" misses its fake value`);
  }
  if (secretHits('k = "sb_' + 'secret_test_only_value"', false).length) bad.push('a test value is flagged');
  // T-030 role-name allowance: only the plain name, only in the 4 paths
  const role = 'service' + '_role', mig = 'supabase/migrations/20990101000001_selftest.sql';
  if (!secretHits(`grant select on t to ${role};`, false, 'web/src/core/x.ts').includes('service role name')) bad.push('the role name passes outside the 4 paths');
  if (!secretHits(`grant select on t to ${role};`, false, 'supabase/dev-only/x.sql').includes('service role name')) bad.push('the role name passes in supabase/dev-only');
  if (!secretHits('x = SUPABASE_' + 'SERVICE_ROLE', false, mig).includes('service role key name')) bad.push('SUPABASE_SERVICE_ROLE passes in a migration');
  if (!secretHits('x = "sb_' + 'secret_' + r(31) + '"', false, mig).includes('Supabase secret key')) bad.push('a key-shaped value passes in a migration');
  if (!secretHits(`grant select on t to ${role.toUpperCase()};`, false, mig).includes('service role name')) bad.push('an upper-case role name passes in a migration');
  if (!secretHits(`x="${role}"`, true, 'assets/index-abc.js').includes('service role name')) bad.push('the role name passes in a bundle file');
  if (secretHits(`grant select on t to ${role};`, true, mig).length) bad.push('the plain role name is flagged in a migration under --dir');
  if (secretHits(`grant select on t to ${role};`, false, mig).length) bad.push('the plain role name is flagged in a migration');
  if (secretHits(`ROLES = ("anon", "${role}")`, false, 'server/scripts/rls_check.py').length) bad.push('the plain role name is flagged in rls_check.py');
  const pub = 'sb_' + 'publishable_' + r(31);
  if (secretHits(pub, true).length) bad.push('the publishable key is flagged in a bundle');
  // D-240 image allowance: exactly the 11 Formex names, each pinned to its bytes; everything around them is flagged
  const fx = 'server/sim/makers/formex/';
  const d240 = ['logo.png', 'ac01.jpg', 'ac02.jpg', 'ac03.jpg', 'ac04.jpg', 'ac05.jpg', 'ac06.jpg', 'ac08.jpg', 'ac09.jpg', 'ac10.jpg', 'ac14.jpg'];
  if (Object.keys(D240_FORMEX_SHA256).sort().join() !== [...d240].sort().join()) bad.push('the D-240 hash list is not the 11 files');
  for (const n of d240) if (!D240_FORMEX.test(fx + n)) bad.push(`the D-240 path ${n} does not match`);
  const tmp = mkdtempSync(join(tmpdir(), 'privacy-selftest-'));
  try {
    for (const f of [fx + 'ac07.jpg', fx + 'ac11.jpg', fx + 'other.png', 'server/sim/gallery/x.jpg', fx + 'sub/ac01.jpg',
      'server/sim/makers/other/ac01.jpg', fx + 'AC01.JPG', fx + 'ac01.jpg.png', 'x/' + fx + 'ac01.jpg', fx + 'ac01.png', fx + 'logo.jpg']) {
      if (!imageFlagged(f, join(tmp, 'none'))) bad.push(`an image passes outside D-240: ${f}`);
    }
    // a different image under an allowed name (and a missing file) is flagged: the allowance is bound to the bytes
    mkdirSync(join(tmp, fx), { recursive: true });
    writeFileSync(join(tmp, fx, 'logo.png'), Buffer.from('89504e470d0a1a0a0000000d49484452', 'hex'));
    writeFileSync(join(tmp, fx, 'ac09.jpg'), Buffer.from('ffd8ffe000104a464946', 'hex'));
    if (!imageFlagged(fx + 'logo.png', join(tmp, fx, 'logo.png'))) bad.push('a different logo.png passes under its D-240 name');
    if (!imageFlagged(fx + 'ac09.jpg', join(tmp, fx, 'ac09.jpg'))) bad.push('a different ac09.jpg passes under its D-240 name');
    if (!imageFlagged(fx + 'ac01.jpg', join(tmp, fx, 'ac01.jpg'))) bad.push('a missing D-240 file passes');
  } finally {
    rmSync(tmp, { recursive: true, force: true });
  }
  if (!secretHits(pub + ' sb_' + 'secret_' + r(31), true).includes('Supabase secret key')) bad.push('a secret key passes in a bundle');
  if (bad.length) {
    console.error('PRIVACY CHECK SELF-TEST FAILED:\n' + bad.join('\n'));
    process.exit(1);
  }
  return cases.length;
}
const selfTested = selfTest();
if (process.argv.includes('--self-test')) {
  console.log(`privacy check self-test: ${selfTested} key patterns each catch a synthetic fake value, OK`);
  process.exit(0);
}

const PRICE = /₪|Halperin/;
// The fake (test) login's fingerprints: its device keys, its token prefix as a string literal, its factory's name.
// A production bundle must contain none of them (web/src/adapters/fakeAuth.ts sits behind __FAKE_LOGIN__).
const FAKE_LOGIN_MARKERS = [/ruler\.fake\./, /["'`]fake:/, /createFakeAuth/, /Bearer fake/];
const prod = process.argv.includes('--prod');

const problems = [];
const dirArg = process.argv.indexOf('--dir');
let files;
const fromDir = dirArg > 0;
const bundle = fromDir && !process.argv.includes('--source');   // the bundle rules only for a real built bundle
let root = '.';
if (fromDir) {
  root = process.argv[dirArg + 1];
  files = [];
  (function walk(d, rel) {                          // paths relative to the folder, as git ls-files gives them
    for (const n of readdirSync(d)) {
      const p = join(d, n), r = rel ? `${rel}/${n}` : n;
      if (statSync(p).isDirectory()) walk(p, r);
      else files.push(r);
    }
  })(root, '');
} else {
  const out = execSync('git ls-files --cached --others --exclude-standard', { encoding: 'utf8' });
  files = out.split('\n').filter(Boolean);
}

for (const f of files) {
  const full = join(root, f);
  if (imageFlagged(f, full)) problems.push(`image file: ${f}`);
  if (FOLDERS.test(f)) problems.push(`forbidden folder: ${f}`);
  if (SECRET_FILE.test(f)) problems.push(`secret-type file: ${f}`);
  if (IMAGE.test(f) || statSync(full).size > 2_000_000) continue;
  const text = readFileSync(full, 'utf8');
  if (!f.endsWith('privacy-check.mjs')) for (const name of secretHits(text, bundle, f)) problems.push(`secret pattern (${name}) in ${f}`);
  if (prod) for (const re of FAKE_LOGIN_MARKERS) if (re.test(text)) problems.push(`fake-login marker ${re.source} in ${f}`);
  if (PRICE.test(text) && !/\.md$/.test(f) && !f.endsWith('privacy-check.mjs') && f !== 'CLAUDE.md') problems.push(`price / cost-sheet text in ${f}`);
}

if (problems.length) {
  console.error('PRIVACY CHECK FAILED:\n' + problems.join('\n'));
  process.exit(1);
}
console.log(`privacy check: ${files.length} files, ${selfTested} key patterns (self-test OK), OK${prod ? ' (production: no fake-login marker)' : ''}`);
