// Login adapter interface (no DOM). Two implementations live in adapters/auth.ts:
//   supabase – email code login through Supabase Auth (only VITE_SUPABASE_URL + VITE_SUPABASE_ANON_KEY in web/, §2)
//   fake     – `Bearer fake:<uuid>` for local work against the engine with AUTH_MODE=fake (refused in production)

export type AuthMode = 'fake' | 'supabase';

export interface Session { userId: string; email: string | null }

export interface Auth {
  mode: AuthMode;
  /** The signed-in user, or null. */
  session(): Promise<Session | null>;
  /** Send a one-time code to the email address. */
  sendCode(email: string): Promise<void>;
  /** Check the code; signs in on success. */
  verifyCode(email: string, code: string): Promise<Session>;
  signOut(): Promise<void>;
  /** The access token for `Authorization: Bearer …` (never logged, never shown). */
  token(): Promise<string | null>;
}

/** Login refusals the login screen explains (message keys `login.error.*`), one per reason (app-CLAUDE §6). */
export const AUTH_ERRORS = [
  'EMAIL_INVALID', 'CODE_INVALID', 'NOT_CONFIGURED', 'UNAVAILABLE', 'OFFLINE', 'RATE_LIMIT_EMAIL', 'TOO_MANY_TRIES',
  'EMAIL_NOT_ALLOWED', 'LOGIN_OFF', 'ACCOUNT_BLOCKED', 'UNEXPECTED',
  'NOT_INVITED',   // T-030: signed in, but the engine refused the login as not invited (engine reason NOT_INVITED)
] as const;
export type AuthErrorCode = (typeof AUTH_ERRORS)[number];

/** T-030: what the login screen says when the login ended without the logout button: why the app signed out (a login
 * reason, e.g. NOT_INVITED) or that the account was deleted (and whether this device's copies could go too). */
export type LoginNote = { error: AuthErrorCode } | { info: 'deleted' | 'deletedDeviceLeft' };
export class AuthError extends Error {
  constructor(public code: AuthErrorCode, public params: Record<string, number> = {}) { super(code); }
}

/** Message key + numbers for a login refusal; a missing number picks the text without it (`…_short`). */
export function loginErrorText(e: AuthError): { key: string; params: Record<string, number> } {
  if (e.code === 'RATE_LIMIT_EMAIL' && e.params.seconds === undefined) return { key: 'login.error.RATE_LIMIT_EMAIL_short', params: {} };
  return { key: `login.error.${e.code}`, params: e.params };
}

/** What a login library error carries (Supabase Auth: name, code, status, message). Only these fields are read. */
interface AuthFailure { name?: unknown; code?: unknown; status?: unknown; message?: unknown }

/** Turn any failure of a login step into its exact reason. The library's text is never shown or logged; only the
 * "after N seconds" number of the per-email code limit is read from it. */
export function authErrorFrom(e: unknown, step: 'send' | 'verify'): AuthError {
  if (e instanceof AuthError) return e;
  const f = (e && typeof e === 'object' ? e : {}) as AuthFailure;
  const code = typeof f.code === 'string' ? f.code : '';
  const status = typeof f.status === 'number' ? f.status : undefined;
  const retryable = f.name === 'AuthRetryableFetchError';
  switch (code) {
    case 'otp_expired': case 'invalid_credentials': return new AuthError('CODE_INVALID');
    case 'email_address_invalid': return new AuthError('EMAIL_INVALID');
    case 'validation_failed': return new AuthError(step === 'send' ? 'EMAIL_INVALID' : 'CODE_INVALID');
    case 'over_email_send_rate_limit': {
      const m = typeof f.message === 'string' ? /(\d{1,5})\s*sec/i.exec(f.message) : null;
      return new AuthError('RATE_LIMIT_EMAIL', m ? { seconds: Number(m[1]) } : {});
    }
    case 'over_request_rate_limit': return new AuthError('TOO_MANY_TRIES');
    case 'signup_disabled': case 'email_address_not_authorized': case 'user_not_found': return new AuthError('EMAIL_NOT_ALLOWED');
    // T-030: with shouldCreateUser false, an email without an account is refused as otp_disabled "Signups not allowed
    // for otp" (invite only); otp_disabled without that text is the email-code login being switched off
    case 'otp_disabled':
      return typeof f.message === 'string' && /sign[- ]?ups? not allowed/i.test(f.message)
        ? new AuthError('EMAIL_NOT_ALLOWED') : new AuthError('LOGIN_OFF');
    case 'email_provider_disabled': case 'provider_disabled': return new AuthError('LOGIN_OFF');
    case 'user_banned': return new AuthError('ACCOUNT_BLOCKED');
    case 'request_timeout': case 'hook_timeout': case 'hook_timeout_after_retry': case 'unexpected_failure':
      return new AuthError('UNAVAILABLE');
  }
  if (status === 429) return new AuthError(step === 'send' ? 'RATE_LIMIT_EMAIL' : 'TOO_MANY_TRIES');
  if ((retryable && !status) || e instanceof TypeError) return new AuthError('OFFLINE');   // no answer at all
  if (retryable || (status !== undefined && status >= 500)) return new AuthError('UNAVAILABLE');
  if (step === 'verify' && (status === 401 || status === 403)) return new AuthError('CODE_INVALID');
  return new AuthError('UNEXPECTED');
}

/** The fake login's token prefix (dev, local builds and tests only: the production bundle drops it as unused). */
export const FAKE_PREFIX = 'fake:';
export const fakeToken = (userId: string) => `${FAKE_PREFIX}${userId}`;

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
export const isUuid = (s: string) => UUID.test(s);

export const emailOk = (s: string) => /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(s.trim());

/** Which login to use: fake unless the build says supabase AND both public Supabase settings are there.
 * A production build never uses the fake login: without supabase it refuses every login instead. */
export function pickAuthMode(mode: string | undefined, url: string | undefined, anonKey: string | undefined,
  production = false): AuthMode | 'misconfigured' {
  if (mode !== 'supabase') return production ? 'misconfigured' : 'fake';
  return url && anonKey ? 'supabase' : 'misconfigured';
}

/** Build-time choice of the login (vite.config.ts). A production build (`vite build`, mode production) without
 * AUTH_MODE gets the real login, never the fake; it fails when the real login's two public settings are missing or
 * AUTH_MODE=fake is asked for. Local builds use another mode (`npm run build:local`). Messages name variables only. */
export function buildAuthMode(o: { authMode: string | undefined; command: 'build' | 'serve'; mode: string;
  hasUrl: boolean; hasAnonKey: boolean }): { authMode: AuthMode; production: boolean } {
  const production = o.command === 'build' && o.mode === 'production';
  const asked = o.authMode?.trim() || undefined;
  if (asked !== undefined && asked !== 'fake' && asked !== 'supabase') throw new Error(`AUTH_MODE must be fake or supabase`);
  if (!production) return { authMode: asked === 'supabase' ? 'supabase' : 'fake', production };
  if (asked === 'fake') throw new Error('AUTH_MODE=fake is refused in a production build (use npm run build:local for local work)');
  if (!o.hasUrl || !o.hasAnonKey) {
    const missing = [o.hasUrl ? null : 'VITE_SUPABASE_URL', o.hasAnonKey ? null : 'VITE_SUPABASE_ANON_KEY'].filter(Boolean);
    throw new Error(`The production build stopped: the app's real login needs ${missing.join(' and ')}, `
      + `and ${missing.length > 1 ? 'they are' : 'it is'} not set. Set ${missing.length > 1 ? 'them' : 'it'} in the hosting settings `
      + '(Vercel project variables) or in the shell before `npm run build`. For a local build with the test login, '
      + 'run `npm run build:local` instead.');
  }
  return { authMode: 'supabase', production };
}
