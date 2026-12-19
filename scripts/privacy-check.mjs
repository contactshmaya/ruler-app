// Privacy + secret check before every commit (app-CLAUDE §1, §2). No dependencies. Exit 1 on any finding.
//   node scripts/privacy-check.mjs            -> checks the files git would commit (tracked + staged)
//   node scripts/privacy-check.mjs --dir web/dist  -> scans a built bundle for key patterns (build check)
//   … --dir web/dist --prod  -> also fails on any fake-login marker (production bundle: no test login, T-013d)
//   node scripts/privacy-check.mjs --self-test  -> only the key-pattern self-test (it also runs before every scan)
import { execSync } from 'node:child_process';
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join } from 'node:path';

const IMAGE = /\.(jpe?g|png|heic|heif|webp)$/i;
const IMAGE_OK = /^(web\/public\/|tests\/fixtures\/synthetic\/)/;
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
  { name: 'service role name', re: /SUPABASE_SERVICE_ROLE|service_role/i },
  { name: 'private key', re: /-----BEGIN [A-Z ]*PRIVATE KEY-----/ },
];
// Obvious test values in the server tests (`sb_secret_test_only`, `…_never_printed`) are not keys.
const FAKE_VALUE = /test_only|never_print/i;

function secretHits(text, bundle) {
  const hits = [];
  for (const { name, re, bundleOk } of SECRETS) {
    if (bundle && bundleOk) continue;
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
    ['service role name', 'service' + '_role'],
    ['private key', '-----BEGIN ' + 'RSA PRIVATE KEY-----'],
  ];
  const bad = [];
  if (cases.length !== SECRETS.length) bad.push(`self-test covers ${cases.length} of ${SECRETS.length} patterns`);
  for (const [name, fake] of cases) {
    if (!secretHits(`x = "${fake}";`, false).includes(name)) bad.push(`pattern "${name}" misses its fake value`);
  }
  if (secretHits('k = "sb_' + 'secret_test_only_value"', false).length) bad.push('a test value is flagged');
  const pub = 'sb_' + 'publishable_' + r(31);
  if (secretHits(pub, true).length) bad.push('the publishable key is flagged in a bundle');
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
const bundle = dirArg > 0;
if (bundle) {
  const root = process.argv[dirArg + 1];
  files = [];
  (function walk(d) {
    for (const n of readdirSync(d)) {
      const p = join(d, n);
      if (statSync(p).isDirectory()) walk(p);
      else files.push(p.replaceAll('\\', '/'));
    }
  })(root);
} else {
  const out = execSync('git ls-files --cached --others --exclude-standard', { encoding: 'utf8' });
  files = out.split('\n').filter(Boolean);
}

for (const f of files) {
  if (IMAGE.test(f) && !IMAGE_OK.test(f)) problems.push(`image file: ${f}`);
  if (FOLDERS.test(f)) problems.push(`forbidden folder: ${f}`);
  if (SECRET_FILE.test(f)) problems.push(`secret-type file: ${f}`);
  if (IMAGE.test(f) || statSync(f).size > 2_000_000) continue;
  const text = readFileSync(f, 'utf8');
  if (!f.endsWith('privacy-check.mjs')) for (const name of secretHits(text, bundle)) problems.push(`secret pattern (${name}) in ${f}`);
  if (prod) for (const re of FAKE_LOGIN_MARKERS) if (re.test(text)) problems.push(`fake-login marker ${re.source} in ${f}`);
  if (PRICE.test(text) && !/\.md$/.test(f) && !f.endsWith('privacy-check.mjs') && f !== 'CLAUDE.md') problems.push(`price / cost-sheet text in ${f}`);
}

if (problems.length) {
  console.error('PRIVACY CHECK FAILED:\n' + problems.join('\n'));
  process.exit(1);
}
console.log(`privacy check: ${files.length} files, ${selfTested} key patterns (self-test OK), OK${prod ? ' (production: no fake-login marker)' : ''}`);
