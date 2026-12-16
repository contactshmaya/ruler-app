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

/** Login refusals the login screen explains (message keys `login.error.*`). */
export type AuthErrorCode = 'EMAIL_INVALID' | 'CODE_INVALID' | 'NOT_CONFIGURED' | 'UNAVAILABLE';
export class AuthError extends Error {
  constructor(public code: AuthErrorCode) { super(code); }
}

export const FAKE_PREFIX = 'fake:';
export const fakeToken = (userId: string) => `${FAKE_PREFIX}${userId}`;

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
export const isUuid = (s: string) => UUID.test(s);

export const emailOk = (s: string) => /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(s.trim());

/** Which login to use: fake unless the build says supabase AND both public Supabase settings are there. */
export function pickAuthMode(mode: string | undefined, url: string | undefined, anonKey: string | undefined): AuthMode | 'misconfigured' {
  if (mode !== 'supabase') return 'fake';
  return url && anonKey ? 'supabase' : 'misconfigured';
}
