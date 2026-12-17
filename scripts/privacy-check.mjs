// Privacy + secret check before every commit (app-CLAUDE §1, §2). No dependencies. Exit 1 on any finding.
//   node scripts/privacy-check.mjs            -> checks the files git would commit (tracked + staged)
//   node scripts/privacy-check.mjs --dir web/dist  -> scans a built bundle for key patterns (build check)
//   … --dir web/dist --prod  -> also fails on any fake-login marker (production bundle: no test login, T-013d)
import { execSync } from 'node:child_process';
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join } from 'node:path';

const IMAGE = /\.(jpe?g|png|heic|heif|webp)$/i;
const IMAGE_OK = /^(web\/public\/|tests\/fixtures\/synthetic\/)/;
const FOLDERS = /(^|\/)(images|refs|output|data|node_modules|venv|\.venv)\//;
const SECRET_FILE = /(^|\/)\.env(\.|$)|\.(pem|key)$/;
const SECRETS = [
  /sk-ant-[A-Za-z0-9_-]{10,}/, // Anthropic
  /\bsk-[A-Za-z0-9]{20,}/, // generic "sk-" keys
  /eyJhbGciOi[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{20,}/, // JWTs (Supabase service / anon keys)
  /\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}:[0-9a-f]{32}\b/, // fal key id:secret
  /SUPABASE_SERVICE_ROLE|service_role/i,
  /-----BEGIN [A-Z ]*PRIVATE KEY-----/,
];
const PRICE = /₪|Halperin/;
// The fake (test) login's fingerprints: its device keys, its token prefix as a string literal, its factory's name.
// A production bundle must contain none of them (web/src/adapters/fakeAuth.ts sits behind __FAKE_LOGIN__).
const FAKE_LOGIN_MARKERS = [/ruler\.fake\./, /["'`]fake:/, /createFakeAuth/, /Bearer fake/];
const prod = process.argv.includes('--prod');

const problems = [];
const dirArg = process.argv.indexOf('--dir');
let files;
if (dirArg > 0) {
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
  for (const re of SECRETS) if (re.test(text) && !f.endsWith('privacy-check.mjs')) problems.push(`secret pattern ${re.source.slice(0, 24)}… in ${f}`);
  if (prod) for (const re of FAKE_LOGIN_MARKERS) if (re.test(text)) problems.push(`fake-login marker ${re.source} in ${f}`);
  if (PRICE.test(text) && !/\.md$/.test(f) && !f.endsWith('privacy-check.mjs') && f !== 'CLAUDE.md') problems.push(`price / cost-sheet text in ${f}`);
}

if (problems.length) {
  console.error('PRIVACY CHECK FAILED:\n' + problems.join('\n'));
  process.exit(1);
}
console.log(`privacy check: ${files.length} files, OK${prod ? ' (production: no fake-login marker)' : ''}`);
