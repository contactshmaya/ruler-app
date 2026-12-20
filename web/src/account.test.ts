// T-030 (pre-go-live blockers 3 + 4, web side): invite-only login (no account is created by the app; a not-invited
// login is signed out with its reason) and "Delete account and all data" (engine first, then this device, then the
// login). Core logic, the storage adapter's wipe, the Supabase adapter's call and the texts in both languages.
import { afterEach, describe, expect, it, vi } from 'vitest';
import he from '../messages/he.json';
import en from '../messages/en.json';
import { accountDeviceKeys, deleteAccount } from './core/account';
import { AUTH_ERRORS, authErrorFrom, loginErrorText, AuthError } from './core/auth';
import { createCloudClient, EngineError, type CloudHttp, type CloudHttpInit, type CloudClient } from './core/cloud';
import { loginEnd, NOT_INVITED, PENDING_REASONS, REASONS, reasonText, stopsUploads, UPLOAD_NOT_ALLOWED } from './core/shell';
import { createShellStore, type Kv } from './core/shellStore';
import { createSupabaseAuth } from './adapters/auth';
import { removeDeviceKeys } from './adapters/storage';
// @ts-expect-error -- no Node types in this web project; vitest runs in Node
import { readFileSync } from 'node:fs';

const ME = '0b0c7a52-9e0b-4d4e-8f4a-2f0e3f0a1c11';
const OTHER = '66666666-7777-4888-9999-aaaaaaaaaaaa';

describe('account delete: which device keys go', () => {
  it("this login's keys and every app key not tied to a login; another login's keys and other apps' keys stay", () => {
    const keys = [
      `ruler.quote.${ME}.settings`, `ruler.quote.${ME}.job.j1`, `ruler.quote.${ME}.pin`, `ruler.quote.${ME}.pinTries`,
      `ruler.limitWarn.${ME}`, `ruler.overLimit.${ME}.j1`, 'ruler.quote.none.job.j9',
      'ruler.req.auto_map.p1', 'ruler.req.render.p1', 'ruler.feedback.outbox', 'ruler.measurer', 'ruler.fake.users', 'ruler.fake.current',
      `ruler.quote.${OTHER}.settings`, `ruler.quote.${OTHER}.job.j2`, `ruler.limitWarn.${OTHER}`, `ruler.overLimit.${OTHER}.j2`,
      'sb-abc-auth-token', 'i18nextLng', 'other.app',
    ];
    const gone = accountDeviceKeys(keys, ME);
    expect(gone).toEqual(keys.slice(0, 13));
    expect(gone.some((k) => k.includes(OTHER))).toBe(false);
    // a user id that is a prefix of another one is not mistaken for it
    expect(accountDeviceKeys([`ruler.quote.${ME}x.settings`], ME)).toEqual([]);
  });
});

describe('account delete: the order and every outcome (core)', () => {
  function deps(o: { refuse?: unknown; clearFails?: boolean; signOutFails?: boolean } = {}) {
    const steps: string[] = [];
    const client: Pick<CloudClient, 'deleteMe'> = {
      async deleteMe() { steps.push('engine'); if (o.refuse) throw o.refuse; },
    };
    return {
      steps,
      d: {
        client,
        clearDevice: async () => { steps.push('device'); if (o.clearFails) throw new Error('STORAGE_BLOCKED'); },
        signOut: async () => { steps.push('signOut'); if (o.signOutFails) throw new Error('x'); },
      },
    };
  }

  it('engine first, then the device copies, then the login', async () => {
    const { steps, d } = deps();
    expect(await deleteAccount(d)).toEqual({ ok: true, deviceCleared: true });
    expect(steps).toEqual(['engine', 'device', 'signOut']);
  });

  it('a refusal deletes nothing here, keeps the login and returns the exact reason', async () => {
    const { steps, d } = deps({ refuse: new EngineError('ENGINE_DOWN', 503, null, {}) });
    expect(await deleteAccount(d)).toEqual({ ok: false, refusal: { reason: 'ENGINE_DOWN', resetsAt: null, params: {} } });
    expect(steps).toEqual(['engine']);
    const r = await deleteAccount(deps({ refuse: new EngineError('AUTH_EXPIRED', 401) }).d);
    expect(r).toMatchObject({ ok: false, refusal: { reason: 'AUTH_EXPIRED' } });
    expect(await deleteAccount(deps({ refuse: new Error('boom') }).d)).toEqual({ ok: false, refusal: { reason: 'SERVER_ERROR' } });
  });

  it('a device wipe that fails still ends the login and says so; a failed sign-out does not undo the delete', async () => {
    const a = deps({ clearFails: true });
    expect(await deleteAccount(a.d)).toEqual({ ok: true, deviceCleared: false });
    expect(a.steps).toEqual(['engine', 'device', 'signOut']);
    expect(await deleteAccount(deps({ signOutFails: true }).d)).toEqual({ ok: true, deviceCleared: true });
  });

  it('the engine client sends DELETE /me with the login and takes the 204', async () => {
    const calls: { url: string; init?: CloudHttpInit }[] = [];
    const http: CloudHttp = async (url, init) => { calls.push({ url, init }); return { ok: true, status: 204, json: async () => null }; };
    const c = createCloudClient({ http, root: '/cloud/api/v1', token: async () => `fake:${ME}`, lang: () => 'en' });
    await expect(c.deleteMe()).resolves.toBeUndefined();
    expect(calls).toHaveLength(1);
    expect(calls[0]!.url).toBe('/cloud/api/v1/me');
    expect(calls[0]!.init?.method).toBe('DELETE');
    expect(calls[0]!.init?.headers).toMatchObject({ Authorization: `Bearer fake:${ME}` });
    const refused: CloudHttp = async () => ({ ok: false, status: 503, json: async () => ({ reason: 'ENGINE_DOWN' }) });
    const c2 = createCloudClient({ http: refused, root: '', token: async () => `fake:${ME}`, lang: () => 'en' });
    await expect(c2.deleteMe()).rejects.toMatchObject({ reason: 'ENGINE_DOWN', status: 503 });
  });
});

describe('account delete: the storage adapter wipe', () => {
  const mem = new Map<string, string>();
  const ls = {
    get length() { return mem.size; },
    key: (i: number) => [...mem.keys()][i] ?? null,
    getItem: (k: string) => mem.get(k) ?? null,
    setItem: (k: string, v: string) => void mem.set(k, v),
    removeItem: (k: string) => void mem.delete(k),
  };
  afterEach(() => { vi.unstubAllGlobals(); mem.clear(); });

  it("removes the picked keys and keeps the rest", () => {
    vi.stubGlobal('localStorage', ls);
    for (const k of [`ruler.quote.${ME}.job.j1`, 'ruler.feedback.outbox', `ruler.quote.${OTHER}.job.j2`, 'other.app']) mem.set(k, '1');
    removeDeviceKeys((keys) => accountDeviceKeys(keys, ME));
    expect([...mem.keys()].sort()).toEqual(['other.app', `ruler.quote.${OTHER}.job.j2`]);
  });

  it('throws when the browser does not let a key go (the screen then says the device copies are left)', () => {
    vi.stubGlobal('localStorage', { ...ls, get length() { return mem.size; }, removeItem: () => { throw new Error('SecurityError'); } });
    mem.set('ruler.feedback.outbox', '1');
    expect(() => removeDeviceKeys((keys) => accountDeviceKeys(keys, ME))).toThrow('STORAGE_BLOCKED');
  });
});

describe('invite only: login', () => {
  const api = (code: string, status: number, message: string) => ({ name: 'AuthApiError', code, status, message });

  it('the Supabase adapter never asks to create an account', async () => {
    const asked: unknown[] = [];
    const client = { auth: { signInWithOtp: async (a: unknown) => { asked.push(a); return { error: null }; }, getSession: async () => ({ data: { session: null } }) } };
    const a = createSupabaseAuth('https://x.supabase.co', 'k', async () => client as never);
    await a.sendCode(' c@example.com ');
    expect(asked).toEqual([{ email: 'c@example.com', options: { shouldCreateUser: false } }]);
  });

  it('an email without an account (sign-ups not allowed) is told the app is invite-only', async () => {
    expect(authErrorFrom(api('otp_disabled', 422, 'Signups not allowed for otp'), 'send').code).toBe('EMAIL_NOT_ALLOWED');
    expect(authErrorFrom(api('signup_disabled', 422, 'Signups not allowed for this instance'), 'send').code).toBe('EMAIL_NOT_ALLOWED');
    expect(authErrorFrom(api('otp_disabled', 422, 'OTP is disabled'), 'send').code).toBe('LOGIN_OFF');   // the login switched off
    const client = { auth: { signInWithOtp: async () => ({ error: api('otp_disabled', 422, 'Signups not allowed for otp') }), getSession: async () => ({ data: { session: null } }) } };
    const a = createSupabaseAuth('https://x.supabase.co', 'k', async () => client as never);
    await expect(a.sendCode('new@example.com')).rejects.toMatchObject({ code: 'EMAIL_NOT_ALLOWED' });
  });

  it('the engine refusing a login as NOT_INVITED signs out with that reason; an expired login without a note', () => {
    expect(loginEnd(NOT_INVITED)).toEqual({ notice: 'NOT_INVITED' });
    expect(loginEnd('AUTH_EXPIRED')).toEqual({ notice: null });
    expect(loginEnd('AUTH_INVALID')).toEqual({ notice: null });
    expect(loginEnd('USER_DAILY')).toBeNull();
    expect(AUTH_ERRORS).toContain('NOT_INVITED');
    expect(loginErrorText(new AuthError('NOT_INVITED')).key).toBe('login.error.NOT_INVITED');
  });

  it('the first account read (GET /me) passes NOT_INVITED to the shell; other failures stay quiet', async () => {
    const kvData = new Map<string, string>();
    const kv: Kv = { get: (k) => kvData.get(k) ?? null, set: (k, v) => void kvData.set(k, v), del: (k) => void kvData.delete(k) };
    const mk = (e: EngineError) => createShellStore({ client: { me: async () => { throw e; } } as unknown as CloudClient, kv, uuid: () => 'u', sleep: async () => {} });
    const a = mk(new EngineError(NOT_INVITED, 403));
    await a.getState().loadLimits();
    expect(a.getState().refusal).toMatchObject({ at: 'account', reason: NOT_INVITED });
    expect(a.getState().account).toBe('failed');
    const b = mk(new EngineError('ENGINE_DOWN', 503));
    await b.getState().loadLimits();
    expect(b.getState().refusal).toBeNull();
    expect(b.getState().account).toBe('failed');
  });
});

describe('texts in both languages', () => {
  type M = { account: Record<string, string>; login: { error: Record<string, string>; notice: Record<string, string> }; reason: Record<string, string> };
  const keys = ['title', 'delete', 'confirmTitle', 'confirmServer', 'confirmDevice', 'confirmFinal', 'understand', 'yes', 'notDeleted'];

  it('every account-delete and invite-only text exists in Hebrew and English, Hebrew in Hebrew', () => {
    for (const [m, lang] of [[he, 'he'], [en, 'en']] as const) {
      const x = m as unknown as M;
      const texts = [...keys.map((k) => x.account[k]), x.login.notice.deleted, x.login.notice.deletedDeviceLeft,
        x.login.error.NOT_INVITED, x.login.error.EMAIL_NOT_ALLOWED, x.reason.NOT_INVITED];
      for (const s of texts) {
        expect(s, lang).toBeTruthy();
        expect(/[֐-׿]/.test(s!), `${lang}: ${s}`).toBe(lang === 'he');
        expect(s).not.toMatch(/\{\{/);
      }
    }
  });

  it('the confirm says what is deleted and that it cannot be undone; the login says invite-only', () => {
    expect(en.account.confirmServer).toMatch(/email/);
    expect(en.account.confirmServer).toMatch(/photo/);
    expect(en.account.confirmDevice).toMatch(/quotes/);
    expect(en.account.confirmFinal).toMatch(/can't be undone/);
    expect(he.account.confirmFinal).toMatch(/אי אפשר לבטל/);
    for (const s of [en.login.error.EMAIL_NOT_ALLOWED, en.login.error.NOT_INVITED]) expect(s).toMatch(/invite-only/);
    for (const s of [he.login.error.EMAIL_NOT_ALLOWED, he.login.error.NOT_INVITED]) expect(s).toMatch(/בהזמנה בלבד/);
  });
});

describe('D-196: photo upload not open for this account yet (UPLOAD_NOT_ALLOWED)', () => {
  const kv: Kv = { get: () => null, set: () => {}, del: () => {} };

  it('its own text in both languages (not the server-error text); the same for NOT_INVITED', () => {
    for (const r of PENDING_REASONS) {
      expect(reasonText({ reason: r }, new Date()).key).toBe(`reason.${r}`);
      expect((REASONS as readonly string[]).includes(r)).toBe(false);   // moves into REASONS with the engine's messages file
    }
    expect(en.reason.UPLOAD_NOT_ALLOWED).toMatch(/upload/i);
    expect(en.reason.UPLOAD_NOT_ALLOWED).toMatch(/privacy/);
    expect(he.reason.UPLOAD_NOT_ALLOWED).toMatch(/העלאת תמונות/);
    expect(he.reason.UPLOAD_NOT_ALLOWED).toMatch(/פרטיות/);
    for (const m of [he, en]) expect((m.reason as Record<string, string>).UPLOAD_NOT_ALLOWED).not.toMatch(/\{\{/);
  });

  it('one request, the refusal kept with its reason, never sent again by itself', async () => {
    let calls = 0;
    const client = {
      uploadPhoto: async () => { calls++; throw new EngineError(UPLOAD_NOT_ALLOWED, 403); },
    } as unknown as CloudClient;
    const store = createShellStore({ client, kv, uuid: () => 'u', sleep: async () => {} });
    store.setState({ project: { project_id: 'j1', job_number: 1, title: '', training_consent: false, created_at: '', photos: [] } });
    expect(await store.getState().upload(new Uint8Array([1]), 'image/jpeg', { allowSmall: false, longSide: 1800 })).toBe(false);
    await new Promise((r) => setTimeout(r, 20));
    expect(calls).toBe(1);
    expect(store.getState().refusal).toMatchObject({ at: 'upload', reason: UPLOAD_NOT_ALLOWED });
    expect(store.getState().busy).toBe(false);
  });

  it('a batch of photos stops at this refusal; other refusals do not stop it', () => {
    expect(stopsUploads(UPLOAD_NOT_ALLOWED)).toBe(true);
    for (const r of ['PHOTO_TOO_LARGE', 'ENGINE_DOWN', 'SERVER_ERROR']) expect(stopsUploads(r)).toBe(false);
    const photos = readFileSync(new URL('./ui/shell/Photos.tsx', import.meta.url), 'utf8') as string;
    expect(photos).toMatch(/stopsUploads\(shellStore\.getState\(\)\.refusal\?\.reason \?\? ''\)\) \{\s*setWorking\(0\);[^\n]*\n\s*break;/);
  });
});
