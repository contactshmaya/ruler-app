// T-076: `privacy-check.mjs --dir <tree> --source` (the gate-visible route: git archive → tar → check) must give exactly
// the result of the normal mode (git's file list) on the same tree: the same T-030 role-name allowance, nothing looser,
// and no built-bundle allowance (r2, Vera F1: a publishable key in a source file). Plain `--dir` stays the bundle check.
// Synthetic trees only; key-shaped values are built at runtime (no key-shaped string sits in this file).
// @ts-expect-error -- no Node types in this web project; vitest runs in Node
import { execFileSync, spawnSync } from 'node:child_process';
// @ts-expect-error -- no Node types in this web project; vitest runs in Node
import { cpSync, mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
// @ts-expect-error -- no Node types in this web project; vitest runs in Node
import { tmpdir } from 'node:os';
// @ts-expect-error -- no Node types in this web project; vitest runs in Node
import { dirname, join, resolve } from 'node:path';
// @ts-expect-error -- no Node types in this web project; vitest runs in Node
import { fileURLToPath } from 'node:url';
import { afterAll, describe, expect, it } from 'vitest';

const SCRIPT = resolve(dirname(fileURLToPath(import.meta.url)), '..', '..', 'scripts', 'privacy-check.mjs');
const ROLE = 'service' + '_role';
const temps: string[] = [];
afterAll(() => { for (const t of temps) rmSync(t, { recursive: true, force: true }); });

function tree(files: Record<string, string>) {
  const repo = mkdtempSync(join(tmpdir(), 't076-repo-'));
  temps.push(repo);
  execFileSync('git', ['init', '-q'], { cwd: repo });
  for (const [p, text] of Object.entries(files)) {
    mkdirSync(dirname(join(repo, p)), { recursive: true });
    writeFileSync(join(repo, p), text);
  }
  const copy = mkdtempSync(join(tmpdir(), 't076-dir-'));          // the archive's files, without .git
  temps.push(copy);
  cpSync(repo, copy, { recursive: true, filter: (src: string) => !src.split(/[\\/]/).includes('.git') });
  return { repo, copy };
}

function run(cwd: string, args: string[]) {
  // @ts-expect-error -- no Node types: `process` is Node's
  const r = spawnSync(process.execPath, [SCRIPT, ...args], { cwd, encoding: 'utf8' });
  return { status: r.status, out: (r.stdout + r.stderr).trim() };
}

function bothModes(files: Record<string, string>) {
  const { repo, copy } = tree(files);
  return { normal: run(repo, []), dir: run(repo, ['--dir', copy, '--source']) };
}

function bundleMode(files: Record<string, string>) {
  const { repo, copy } = tree(files);
  return run(repo, ['--dir', copy]);
}

// The 4 T-030 paths, each naming the role as GRANTs and the privilege check must.
const CLEAN = {
  'supabase/migrations/20990101000001_t076.sql': `grant select, insert on public.t to ${ROLE};\n`,
  'server/scripts/rls_check.py': `ROLES = ("anon", "authenticated", "${ROLE}")\n`,
  'server/scripts/expected_privileges.json': `{"table:public.t": {"${ROLE}": ["SELECT"]}}\n`,
  'server/tests/test_rls_check.py': `ROLE = "${ROLE}"\n`,
  'web/src/plain.ts': 'export const x = 1;\n',
  'README.md': 'synthetic tree\n',
};

const PUBLISHABLE = 'sb_' + 'publishable_' + 'aB3dE5gH7jK9mN1pQ2rS4tU6vW8xY0z';

describe('privacy-check: --dir --source gives the same result as the normal mode (T-076)', () => {
  it('a clean tree with the role name in the 4 T-030 paths passes in both modes, with the same output', () => {
    const { normal, dir } = bothModes(CLEAN);
    expect(normal.status).toBe(0);
    expect(dir).toEqual(normal);
  });

  it('a planted real hit is caught by both modes, with the same findings', () => {
    const secret = 'sb_' + 'secret_' + 'aB3dE5gH7jK9mN1pQ2rS4tU6vW8xY0z';
    const { normal, dir } = bothModes({
      ...CLEAN,
      'web/src/leak.ts': `const role = "${ROLE}";\n`,                                 // role name outside the 4 paths
      'supabase/migrations/20990101000002_t076.sql': `-- key = '${secret}'\ngrant select on t to ${ROLE};\n`,
      'supabase/dev-only/seed.sql': `grant select on t to ${ROLE};\n`,               // a .sql outside migrations/
      'web/src/cfg.ts': `export const key = "${PUBLISHABLE}";\n`,                    // r2: publishable key in a source file
    });
    expect(normal.status).toBe(1);
    expect(dir).toEqual(normal);
    expect(normal.out).toContain('secret pattern (Supabase publishable key) in web/src/cfg.ts');
    for (const f of ['web/src/leak.ts', 'supabase/migrations/20990101000002_t076.sql', 'supabase/dev-only/seed.sql']) {
      expect(normal.out).toContain(f);
    }
    expect(normal.out).not.toContain('20990101000001_t076.sql');                   // the allowed one stays allowed
  });

  it('a publishable key alone in a source file: normal and --source both fail, the same way', () => {
    const { normal, dir } = bothModes({ ...CLEAN, 'web/src/cfg.ts': `export const key = "${PUBLISHABLE}";\n` });
    expect(normal.status).toBe(1);
    expect(normal.out).toContain('Supabase publishable key');
    expect(dir).toEqual(normal);
  });

  it('plain --dir keeps the built-bundle rule (the public key may ship in web/dist), other keys still fail there', () => {
    const bundle = bundleMode({ 'assets/index.js': `const k="${PUBLISHABLE}";\n` });
    expect(bundle.status).toBe(0);
    const secret = 'sb_' + 'secret_' + 'aB3dE5gH7jK9mN1pQ2rS4tU6vW8xY0z';
    const r = bundleMode({ 'assets/index.js': `const k="${PUBLISHABLE}";const s="${secret}";\n` });
    expect(r.status).toBe(1);
    expect(r.out).toContain('Supabase secret key');
  });
});
