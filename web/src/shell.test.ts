// App shell checks across files: reason texts match the engine's codes (D-13), login adapters (D-138, D-105),
// the shell keeps to the layer rules (§6a) and shows no decision numbers (D-131).
import { describe, expect, it } from 'vitest';
import he from '../messages/he.json';
import en from '../messages/en.json';
import serverEn from '../../server/cloud/messages/en.json';
import { REASONS, REASON_PARAMS, type Reason } from './core/shell';
import { createFakeAuth } from './adapters/auth';
import { AuthError, pickAuthMode } from './core/auth';

const reasons = (m: object) => (m as { reason: Record<string, string> }).reason;

describe('reason texts', () => {
  it('one web text per engine reason code, in both languages', () => {
    const codes = Object.keys(serverEn).sort();
    expect([...REASONS].sort()).toEqual(codes);
    for (const m of [he, en]) for (const c of codes) expect(reasons(m)[c], c).toBeTruthy();
  });

  it('a text uses only numbers the app has; each reason with numbers has a text without them', () => {
    for (const m of [he, en]) {
      for (const [k, text] of Object.entries(reasons(m))) {
        const base = k.replace(/_short$/, '') as Reason;
        const allowed = k.endsWith('_short') ? (base === 'PHOTO_TOO_SMALL' ? ['min_side'] : []) : REASON_PARAMS[base] ?? [];
        for (const p of text.matchAll(/\{\{(\w+)\}\}/g)) expect(allowed, `${k}: {{${p[1]}}}`).toContain(p[1]);
        expect(text, k).not.toMatch(/(^|[^{])\{\w+\}/);       // no server-style {x} left
      }
      for (const r of Object.keys(REASON_PARAMS)) expect(reasons(m)[`${r}_short`], `${r}_short`).toBeTruthy();
    }
  });
});

describe('login adapters', () => {
  const mem = () => {
    const d = new Map<string, string>();
    return { getItem: (k: string) => d.get(k) ?? null, setItem: (k: string, v: string) => void d.set(k, v), removeItem: (k: string) => void d.delete(k) };
  };
  const ids = ['11111111-2222-4333-8444-555555555555', '66666666-7777-4888-9999-aaaaaaaaaaaa'];

  it('fake: Bearer fake:<uuid>, one user per email, signed out after signOut', async () => {
    const st = mem();
    let i = 0;
    const a = createFakeAuth(st, () => ids[i++]!);
    expect(await a.token()).toBeNull();
    await a.sendCode('c@example.com');
    const s = await a.verifyCode('C@example.com ', '123456');
    expect(s.userId).toBe(ids[0]);
    expect(await a.token()).toBe(`fake:${ids[0]}`);
    await a.signOut();
    expect(await a.session()).toBeNull();
    expect((await a.verifyCode('c@example.com', '000000')).userId).toBe(ids[0]);
    expect((await a.verifyCode('d@example.com', '000000')).userId).toBe(ids[1]);
  });

  it('fake: bad email or code refused with a reason', async () => {
    const a = createFakeAuth(mem(), () => ids[0]!);
    await expect(a.sendCode('nope')).rejects.toEqual(new AuthError('EMAIL_INVALID'));
    await expect(a.verifyCode('c@example.com', '12')).rejects.toMatchObject({ code: 'CODE_INVALID' });
  });

  it('mode: fake unless supabase is asked for with both public settings', () => {
    expect(pickAuthMode(undefined, 'https://x.supabase.co', 'k')).toBe('fake');
    expect(pickAuthMode('fake', 'https://x.supabase.co', 'k')).toBe('fake');
    expect(pickAuthMode('supabase', 'https://x.supabase.co', 'k')).toBe('supabase');
    expect(pickAuthMode('supabase', undefined, 'k')).toBe('misconfigured');
    expect(pickAuthMode('supabase', 'https://x.supabase.co', '')).toBe('misconfigured');
  });
});

const sources = import.meta.glob(['./ui/shell/**/*.{ts,tsx}', './adapters/**/*.ts', './core/**/*.ts', '!./**/*.test.ts'], {
  query: '?raw', import: 'default', eager: true,
}) as Record<string, string>;

describe('shell layer rules', () => {
  it('screens make no direct fetch; supabase-js only in the login adapter; only the two VITE_ settings', () => {
    for (const [f, src] of Object.entries(sources)) {
      const code = src.replace(/\/\/.*$/gm, '');
      if (f.startsWith('./ui/')) expect(code, f).not.toMatch(/\bfetch\(/);
      if (f !== './adapters/auth.ts') expect(code, f).not.toMatch(/@supabase\//);
      for (const m of code.matchAll(/\bVITE_[A-Z_]+/g)) expect(['VITE_SUPABASE_URL', 'VITE_SUPABASE_ANON_KEY'], f).toContain(m[0]);
    }
  });

  it('no decision numbers in the screen texts (D-131)', () => {
    const shellText = JSON.stringify([(he as Record<string, unknown>).shell, (en as Record<string, unknown>).shell,
      (he as Record<string, unknown>).login, (en as Record<string, unknown>).login, reasons(he), reasons(en)]);
    expect(shellText).not.toMatch(/\bD-\d+/);
  });
});
