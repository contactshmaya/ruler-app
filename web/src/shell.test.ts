// App shell checks across files: reason texts match the engine's codes (D-13), login adapters (D-138, D-105),
// the shell keeps to the layer rules (§6a) and shows no decision numbers (D-131).
// @ts-expect-error -- no Node types in this web project; vitest runs in Node (CSS imports are empty there)
import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
import he from '../messages/he.json';
import en from '../messages/en.json';
import serverEn from '../../server/cloud/messages/en.json';
import { REASONS, REASON_PARAMS, type Reason } from './core/shell';
import { createSupabaseAuth } from './adapters/auth';
import { createFakeAuth } from './adapters/fakeAuth';
import { AUTH_ERRORS, AuthError, authErrorFrom, buildAuthMode, loginErrorText, pickAuthMode } from './core/auth';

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

  it('a production build never falls back to the fake login', () => {
    expect(pickAuthMode(undefined, undefined, undefined, true)).toBe('misconfigured');
    expect(pickAuthMode('fake', 'https://x.supabase.co', 'k', true)).toBe('misconfigured');
    expect(pickAuthMode('supabase', 'https://x.supabase.co', 'k', true)).toBe('supabase');
    const prod = { command: 'build' as const, mode: 'production', hasUrl: true, hasAnonKey: true };
    // no AUTH_MODE: the real login
    expect(buildAuthMode({ ...prod, authMode: undefined })).toEqual({ authMode: 'supabase', production: true });
    expect(buildAuthMode({ ...prod, authMode: '' })).toEqual({ authMode: 'supabase', production: true });
    // the build fails: fake asked for, or the real login's settings missing (message names the variables only)
    expect(() => buildAuthMode({ ...prod, authMode: 'fake' })).toThrow(/AUTH_MODE=fake is refused/);
    expect(() => buildAuthMode({ ...prod, authMode: undefined, hasAnonKey: false })).toThrow(/VITE_SUPABASE_ANON_KEY/);
    expect(() => buildAuthMode({ ...prod, authMode: undefined, hasUrl: false })).toThrow(/VITE_SUPABASE_URL/);
    expect(() => buildAuthMode({ ...prod, authMode: 'supabse' })).toThrow(/AUTH_MODE must be/);
    // dev server, tests and local builds keep the test login by default
    expect(buildAuthMode({ authMode: undefined, command: 'serve', mode: 'development', hasUrl: false, hasAnonKey: false }))
      .toEqual({ authMode: 'fake', production: false });
    expect(buildAuthMode({ authMode: undefined, command: 'build', mode: 'localtest', hasUrl: false, hasAnonKey: false }))
      .toEqual({ authMode: 'fake', production: false });
    expect(buildAuthMode({ authMode: 'supabase', command: 'serve', mode: 'development', hasUrl: true, hasAnonKey: true }).authMode).toBe('supabase');
  });

  it('the build config wires the production rule (vite.config.ts)', () => {
    const cfg = Object.values(import.meta.glob('../vite.config.ts', { query: '?raw', import: 'default', eager: true }))[0] as string;
    expect(cfg).toMatch(/buildAuthMode\(\{ authMode: process\.env\.AUTH_MODE, command, mode/);
    expect(cfg).toMatch(/__PRODUCTION_BUILD__: JSON\.stringify\(auth\.production\)/);
    expect(cfg).not.toMatch(/AUTH_MODE === 'supabase' \? 'supabase' : 'fake'/);
  });
});

describe('login refusals (Supabase): each failure gets its exact reason', () => {
  const api = (code: string, status = 400, message = 'x') => ({ name: 'AuthApiError', code, status, message });
  it('maps library errors to reasons', () => {
    const cases: [unknown, 'send' | 'verify', string, Record<string, number>?][] = [
      [api('otp_expired', 403), 'verify', 'CODE_INVALID'],
      [api('validation_failed'), 'send', 'EMAIL_INVALID'],
      [api('validation_failed'), 'verify', 'CODE_INVALID'],
      [api('email_address_invalid'), 'send', 'EMAIL_INVALID'],
      [api('over_email_send_rate_limit', 429, 'For security purposes, you can only request this after 42 seconds.'), 'send', 'RATE_LIMIT_EMAIL', { seconds: 42 }],
      [api('over_email_send_rate_limit', 429, 'Email rate limit exceeded'), 'send', 'RATE_LIMIT_EMAIL', {}],
      [api('over_request_rate_limit', 429), 'verify', 'TOO_MANY_TRIES'],
      [api('signup_disabled', 422), 'send', 'EMAIL_NOT_ALLOWED'],
      [api('email_address_not_authorized', 400), 'send', 'EMAIL_NOT_ALLOWED'],
      [api('otp_disabled', 422), 'send', 'LOGIN_OFF'],
      [api('email_provider_disabled', 422), 'send', 'LOGIN_OFF'],
      [api('user_banned', 403), 'verify', 'ACCOUNT_BLOCKED'],
      [api('request_timeout', 504), 'send', 'UNAVAILABLE'],
      [{ name: 'AuthRetryableFetchError', status: 0, message: 'Failed to fetch' }, 'send', 'OFFLINE'],
      [{ name: 'AuthRetryableFetchError', status: 503, message: 'x' }, 'verify', 'UNAVAILABLE'],
      [new TypeError('Failed to fetch dynamically imported module'), 'send', 'OFFLINE'],
      [api('', 429), 'send', 'RATE_LIMIT_EMAIL', {}],
      [api('', 429), 'verify', 'TOO_MANY_TRIES'],
      [api('', 403), 'verify', 'CODE_INVALID'],
      [api('', 500), 'send', 'UNAVAILABLE'],
      [api('something_new', 400), 'send', 'UNEXPECTED'],
      [null, 'send', 'UNEXPECTED'],
    ];
    for (const [e, step, code, params] of cases) {
      const r = authErrorFrom(e, step);
      expect(r.code, JSON.stringify(e)).toBe(code);
      if (params) expect(r.params).toEqual(params);
    }
    expect(authErrorFrom(new AuthError('NOT_CONFIGURED'), 'send').code).toBe('NOT_CONFIGURED');
  });

  it('every reason has its text in both languages; a missing number picks the text without it', () => {
    for (const m of [he, en]) {
      const err = (m as { login: { error: Record<string, string> } }).login.error;
      for (const c of AUTH_ERRORS) expect(err[c], c).toBeTruthy();
      expect(err.RATE_LIMIT_EMAIL).toContain('{{seconds}}');
      expect(err.RATE_LIMIT_EMAIL_short).not.toMatch(/\{\{/);
    }
    expect(loginErrorText(new AuthError('RATE_LIMIT_EMAIL', { seconds: 30 }))).toEqual({ key: 'login.error.RATE_LIMIT_EMAIL', params: { seconds: 30 } });
    expect(loginErrorText(new AuthError('RATE_LIMIT_EMAIL'))).toEqual({ key: 'login.error.RATE_LIMIT_EMAIL_short', params: {} });
    expect(loginErrorText(new AuthError('OFFLINE')).key).toBe('login.error.OFFLINE');
  });

  it('the Supabase adapter passes each failure through as its reason', async () => {
    let send: () => Promise<unknown> = async () => ({ error: null });
    let verify: () => Promise<unknown> = async () => ({ data: { user: null, session: null }, error: null });
    const client = { auth: { signInWithOtp: () => send(), verifyOtp: () => verify(), getSession: async () => ({ data: { session: null } }) } };
    let loads = 0;
    const a = createSupabaseAuth('https://x.supabase.co', 'k', async () => {
      if (loads++ === 0) throw new TypeError('Failed to fetch dynamically imported module');
      return client as never;
    });
    await expect(a.sendCode('c@example.com')).rejects.toMatchObject({ code: 'OFFLINE' });          // library did not load
    send = async () => ({ error: api('over_email_send_rate_limit', 429, 'only request this after 17 seconds') });
    await expect(a.sendCode('c@example.com')).rejects.toMatchObject({ code: 'RATE_LIMIT_EMAIL', params: { seconds: 17 } });
    send = async () => ({ error: api('signup_disabled', 422) });
    await expect(a.sendCode('c@example.com')).rejects.toMatchObject({ code: 'EMAIL_NOT_ALLOWED' });
    send = async () => ({ error: null });
    await expect(a.sendCode('c@example.com')).resolves.toBeUndefined();
    verify = async () => ({ data: { user: null, session: null }, error: { name: 'AuthRetryableFetchError', status: 0 } });
    await expect(a.verifyCode('c@example.com', '123456')).rejects.toMatchObject({ code: 'OFFLINE' });
    verify = async () => ({ data: { user: null, session: null }, error: api('over_request_rate_limit', 429) });
    await expect(a.verifyCode('c@example.com', '123456')).rejects.toMatchObject({ code: 'TOO_MANY_TRIES' });
    verify = async () => ({ data: { user: null, session: null }, error: api('otp_expired', 403) });
    await expect(a.verifyCode('c@example.com', '123456')).rejects.toMatchObject({ code: 'CODE_INVALID' });
    await expect(a.verifyCode('c@example.com', '12')).rejects.toMatchObject({ code: 'CODE_INVALID' });
    verify = async () => { throw new Error('boom'); };
    await expect(a.verifyCode('c@example.com', '123456')).rejects.toMatchObject({ code: 'UNEXPECTED' });
    verify = async () => ({ data: { user: { id: '11111111-2222-4333-8444-555555555555', email: 'c@example.com' } }, error: null });
    await expect(a.verifyCode('c@example.com', '123456')).resolves.toMatchObject({ email: 'c@example.com' });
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

  it('refusal and login texts read as plain carpenter wording, no developer words (D-131)', () => {
    const texts = (m: object) => [...Object.values(reasons(m)), ...Object.values((m as { login: { error: Record<string, string> } }).login.error)];
    for (const x of texts(en)) expect(x).not.toMatch(/\bpilot\b|UUID|request id|RRGGBB|\bversion \{\{|JPEG|HEIC|font|switched on for|\bthe app should\b|settings are missing|work image|quality check/i);
    for (const x of texts(he)) expect(x).not.toMatch(/פיילוט|UUID|מזהה|RRGGBB|גרסה \{\{|JPEG|HEIC|גופן|צריכה ליצור|הגדרות הכניסה|בדיקת האיכות/);
  });
});

describe('daily photo limit notice (D-149)', () => {
  const ui = import.meta.glob(['./ui/shell/*.tsx'], { query: '?raw', import: 'default', eager: true }) as Record<string, string>;
  it('one dialog with an acknowledge button on every shell screen; quota read at login and on each screen change', () => {
    const shell = ui['./ui/shell/Shell.tsx']!;
    expect(shell).toMatch(/\{session && !justIn && <LimitNotice \/>\}/);
    expect(shell).toMatch(/if \(session\) void shellStore\.getState\(\)\.loadLimits\(\);/);
    const parts = ui['./ui/shell/parts.tsx']!;
    expect(parts).toMatch(/t\('shell\.limitWarn\.text', \{ n: w\.left \}\)/);
    expect(parts).toMatch(/onOk=\{\(\) => shellStore\.getState\(\)\.ackLimitWarning\(\)\}/);
    // D-151: the over-the-limit notice for a started job, with the per-job cap, acknowledged once
    expect(parts).toMatch(/t\('shell\.overLimit\.text', \{ max: PHOTO_MAX \}\)/);
    expect(parts).toMatch(/onOk=\{\(\) => shellStore\.getState\(\)\.ackOverLimit\(\)\}/);
  });
  it('no standing "maps left" display anywhere in the shell; the hard stop stays the USER_DAILY reason', () => {
    for (const [f, text] of Object.entries(ui)) {
      if (f === './ui/shell/parts.tsx') continue;
      expect(/maps_left_today|limits\./.test(text), f).toBe(false);
    }
    expect(ui['./ui/shell/parts.tsx']!).toMatch(/'USER_DAILY'/);
  });
  it('short, plain text with the number, in both languages; no decision number', () => {
    for (const m of [he, en] as { shell: { limitWarn: { text: string; ok: string }; overLimit: { text: string; ok: string } } }[]) {
      expect(m.shell.overLimit.text).toContain('{{max}}');
      expect(m.shell.overLimit.text.length).toBeLessThan(140);
      expect(m.shell.limitWarn.text).toContain('{{n}}');
      expect(m.shell.limitWarn.text.length).toBeLessThan(140);
      expect(m.shell.limitWarn.text).not.toMatch(/D-\d/);
      expect(m.shell.limitWarn.ok.length).toBeGreaterThan(0);
    }
  });
});

describe('T-013 screen review (D-156)', () => {
  const ui = import.meta.glob(['./ui/shell/*.tsx'], { query: '?raw', import: 'default', eager: true }) as Record<string, string>;
  const code = (f: string) => ui[`./ui/shell/${f}`]!.replace(/\/\/.*$/gm, '').replace(/\{\/\*[\s\S]*?\*\/\}/g, '');
  type Shell = { shell: { newJob: Record<string, string>; photos: Record<string, string>; jobs: Record<string, string> }; login: Record<string, unknown> };
  const H = he as unknown as Shell, E = en as unknown as Shell;

  it('no local test login on any screen: no text key, the login screen never names it', () => {
    expect(H.login.fake).toBeUndefined();
    expect(E.login.fake).toBeUndefined();
    expect(JSON.stringify([he, en])).not.toMatch(/כניסת בדיקה|test login|local login/i);
    expect(code('Login.tsx')).not.toMatch(/fake|Fake|FAKE/);
  });

  it('job name: no "optional"; an empty name shows the internal job id', () => {
    expect(H.shell.newJob.name).toBe('שם העבודה');
    expect(E.shell.newJob.name).toBe('Job name');
    for (const m of [H, E]) {
      expect(m.shell.newJob.name).not.toMatch(/לא חובה|optional/i);
      expect(m.shell.jobs.untitled).toMatch(/^\S+ \{\{n\}\}$/);
    }
    expect(H.shell.jobs.untitled).toBe('עבודה {{n}}');
    expect(E.shell.jobs.untitled).toBe('Job {{n}}');
    expect(code('Jobs.tsx')).toMatch(/<JobName p=\{p\} \/>/);
    expect(code('Jobs.tsx')).toMatch(/t\('shell\.jobs\.untitled', \{ n: l\.number \}\)/);
  });

  it('the new-job screen asks no photo-use question; the job is created without it', () => {
    const j = code('Jobs.tsx');
    const newJob = j.slice(j.indexOf('export function NewJob'));
    expect(newJob).not.toMatch(/checkbox|training|consent/i);
    expect(newJob).toMatch(/createProject\(title\)/);
    expect(H.shell.newJob.training).toBeUndefined();
    expect(E.shell.newJob.training).toBeUndefined();
  });

  it('the photo screen carries the photo-use tick: the owner\'s wording, the job\'s stored value, unticked by default', () => {
    expect(H.shell.photos.consent).toBe('אנחנו עשויים להשתמש בתמונות לצורך בקרת איכות פנימית בלבד');
    expect(E.shell.photos.consent).toBe('We may use the photos for internal quality control only');
    const ph = code('Photos.tsx');
    expect(ph).toMatch(/checked=\{p\?\.training_consent \?\? false\}/);
    expect(ph).toMatch(/setTrainingConsent\(e\.target\.checked\)/);
    expect(ph).not.toMatch(/!consent|homeownerConsent: consent/);            // the optional box never gates uploads
  });

  it('option (b): the required homeowner tick (D-133) sits next to the optional box, marked required, and gates uploads', () => {
    expect(H.shell.photos.homeowner).toBe('בעל/ת הבית הסכים/ה לצילום המטבח');
    expect(E.shell.photos.homeowner).toBe('The homeowner agreed to photos of the kitchen');
    expect(H.shell.photos.required).toBe('חובה');
    expect(E.shell.photos.required).toBe('Required');
    for (const m of [H, E]) expect((m as unknown as { reason: Record<string, string> }).reason.CONSENT_REQUIRED).toBeTruthy();
    const ph = code('Photos.tsx');
    expect(ph).toMatch(/t\('shell\.photos\.homeowner'\)\} <span className="chip chip-warn">\{t\('shell\.photos\.required'\)\}/);
    expect(ph).toMatch(/className="ph add" disabled=\{!homeowner \|\| working > 0\}/);
    expect(ph).toMatch(/disabled=\{!homeowner \|\| s\.busy\} onClick=\{\(\) => void useAnyway/);
    expect(ph.match(/homeownerConsent: homeowner/g)).toHaveLength(2);       // both upload paths send it
    // independent boxes: the optional one is the job's training_consent, the required one never touches it
    expect(ph).toMatch(/checked=\{homeowner\}/);
    expect(ph).not.toMatch(/setTrainingConsent\(homeowner|training_consent.*homeowner/);
  });
});

describe('owner-eye 12-17: phone header margin', () => {
  // vitest gives CSS imports as empty strings, so the file is read from disk
  it('a two-row top bar on a phone keeps a margin above its buttons', () => {
    const c = readFileSync(new URL('./ui/shell/shell.css', import.meta.url), 'utf8');
    const phone = c.slice(c.indexOf('@media (max-width: 599px)'));
    expect(phone).toMatch(/\.shell \.topbar:not\(\.one-row\) \{ padding-block: var\(--s-2\); \}/);
  });
});

describe('owner-eye 12-17 r2: checkbox size', () => {
  it('every shell checkbox has one fixed size that does not flex; the label row is the >= 44 pt target', () => {
    const c = readFileSync(new URL('./ui/shell/shell.css', import.meta.url), 'utf8');
    expect(c).toMatch(/\.shell \.check input \{ flex: none; inline-size: 24px; block-size: 24px; min-inline-size: 24px; min-block-size: 24px;/);
    expect(c).toMatch(/\.shell \.check \{[^}]*min-height: var\(--t-min\)/);
    expect(c).toMatch(/--t-min: (4[4-9]|[5-9]\d)px/);
  });
});
