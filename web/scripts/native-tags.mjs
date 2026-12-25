// app-CLAUDE §6a: browser APIs only in adapters/ or ui/, each such file tagged // @NATIVE_MIGRATION.
// Writes src/NATIVE_MIGRATION_LOG.md from the tags (never hand-edit that file). Exit 1 on a violation.
import { readdirSync, readFileSync, statSync, writeFileSync } from 'node:fs';
import { join, relative } from 'node:path';
import { renderLog, sortPaths } from './native-log.mjs';

const root = new URL('../src/', import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, '$1');
const BROWSER = /\b(window|document|localStorage|sessionStorage|navigator|indexedDB|fetch|ResizeObserver|requestAnimationFrame|devicePixelRatio|new Image\(|HTMLCanvasElement|CanvasRenderingContext2D|setPointerCapture|getBoundingClientRect)\b/;

const files = [];
(function walk(d) {
  for (const n of readdirSync(d)) {
    const p = join(d, n);
    if (statSync(p).isDirectory()) walk(p);
    else if (/\.(ts|tsx)$/.test(n) && !/\.test\.ts$/.test(n) && !n.endsWith('.d.ts')) files.push(p);
  }
})(root);

const errors = [];
const rows = [];
// Fixed order on every OS (T-103): readdirSync order differs between NTFS and Linux, so sort the relative paths.
const byRel = new Map(files.map((f) => [relative(root, f).replaceAll('\\', '/'), f]));
for (const rel of sortPaths([...byRel.keys()])) {
  const f = byRel.get(rel);
  const src = readFileSync(f, 'utf8');
  const code = src.replace(/\/\/.*$/gm, '').replace(/\/\*[\s\S]*?\*\//g, '');
  const uses = BROWSER.test(code);
  const tags = [...src.matchAll(/@NATIVE_MIGRATION\s+(.*)$/gm)].map((m) => m[1].trim());
  if (uses && rel.startsWith('core/')) errors.push(`${rel}: browser API in core/ (${code.match(BROWSER)[0]})`);
  else if (uses && !rel.startsWith('adapters/') && !rel.startsWith('ui/') && rel !== 'main.tsx')
    errors.push(`${rel}: browser API outside adapters/ or ui/`);
  if (uses && !tags.length) errors.push(`${rel}: uses a browser API (${code.match(BROWSER)[0]}) but has no @NATIVE_MIGRATION tag`);
  for (const t of tags) rows.push(`| \`${rel}\` | ${t.replaceAll('|', '/')} |`);
}

// LF only, written as bytes (no platform newline translation); .gitattributes pins the file to eol=lf too.
const logPath = join(root, 'NATIVE_MIGRATION_LOG.md');
const log = renderLog(rows);
const old = (() => { try { return readFileSync(logPath, 'utf8'); } catch { return null; } })();
if (old !== log) writeFileSync(logPath, Buffer.from(log, 'utf8'));
if (readFileSync(logPath, 'utf8').includes('\r')) errors.push('NATIVE_MIGRATION_LOG.md: contains CR line endings');
if (errors.length) {
  console.error(errors.join('\n'));
  process.exit(1);
}
console.log(`native-tags: ${files.length} files checked, ${rows.length} tags, OK`);
