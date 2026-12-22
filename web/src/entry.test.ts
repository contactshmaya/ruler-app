// T-038: which app a page load shows (core/entry.ts) and the production wiring (main.tsx, web/vercel.json).
import { describe, expect, it } from 'vitest';
import { entryFor, isShellPath } from './core/entry';

const raw = (glob: Record<string, unknown>) => Object.values(glob)[0] as string;

describe('page entry (T-038)', () => {
  it('production: always the shell; any other path is replaced by /app with the hash kept', () => {
    expect(entryFor({ production: true, pathname: '/', hash: '' })).toEqual({ page: 'shell', redirect: '/app' });
    expect(entryFor({ production: true, pathname: '/', hash: '#/jobs/j1' })).toEqual({ page: 'shell', redirect: '/app#/jobs/j1' });
    expect(entryFor({ production: true, pathname: '/index.html', hash: '#x' })).toEqual({ page: 'shell', redirect: '/app#x' });
    expect(entryFor({ production: true, pathname: '/app', hash: '#/jobs/j1' })).toEqual({ page: 'shell' });
    expect(entryFor({ production: true, pathname: '/app/', hash: '' })).toEqual({ page: 'shell' });
  });

  it('dev and local builds: unchanged (/ = editor, /app = shell, no redirect)', () => {
    expect(entryFor({ production: false, pathname: '/', hash: '' })).toEqual({ page: 'editor' });
    expect(entryFor({ production: false, pathname: '/', hash: '#/jobs/j1' })).toEqual({ page: 'editor' });
    expect(entryFor({ production: false, pathname: '/app', hash: '#/jobs/j1' })).toEqual({ page: 'shell' });
    expect(entryFor({ production: false, pathname: '/app/', hash: '' })).toEqual({ page: 'shell' });
  });

  it('shell path test matches the old isShellPage rule', () => {
    for (const p of ['/app', '/app/', '/app//']) expect(isShellPath(p)).toBe(true);
    for (const p of ['/', '', '/apps', '/application', '/index.html']) expect(isShellPath(p)).toBe(false);
  });

  it('main.tsx loads the local editor only outside production builds', () => {
    const main = raw(import.meta.glob('./main.tsx', { query: '?raw', import: 'default', eager: true }));
    expect(main).toMatch(/const LocalEditor = __PRODUCTION_BUILD__ \? null : lazy\(\(\) => import\('\.\/ui\/LocalEditor'\)\)/);
    expect(main).toMatch(/pageEntry\(__PRODUCTION_BUILD__\)/);
    expect(main).not.toMatch(/from '\.\/ui\/App'/);
    expect(main).not.toMatch(/from '\.\/ui\/LocalEditor'/);
  });

  it('vercel.json sends / to /app before the page loads, keeps the /app rewrite', () => {
    const v = JSON.parse(raw(import.meta.glob('../vercel.json', { query: '?raw', import: 'default', eager: true }))) as
      { redirects: unknown[]; rewrites: unknown[] };
    expect(v.redirects).toEqual([{ source: '/', destination: '/app', permanent: false }]);
    expect(v.rewrites).toEqual([{ source: '/app', destination: '/index.html' }]);
  });
});
