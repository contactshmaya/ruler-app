// @NATIVE_MIGRATION auth: localStorage + crypto.randomUUID (fake login) and @supabase/supabase-js with browser session storage (real login); native: supabase-js with AsyncStorage / SecureStore session storage.
// Two logins behind one interface (core/auth.ts). The fake is the default until Supabase is live (D-105); the real
// one is loaded only when the build asks for it, and then reads only VITE_SUPABASE_URL + VITE_SUPABASE_ANON_KEY (§2).
import { AuthError, authErrorFrom, emailOk, fakeToken, isUuid, pickAuthMode, type Auth, type Session } from '../core/auth';
import { appConfig } from './config';

const FAKE_USERS = 'ruler.fake.users';      // email → uuid (so the same email is the same local user)
const FAKE_CURRENT = 'ruler.fake.current';

export function createFakeAuth(store: Pick<Storage, 'getItem' | 'setItem' | 'removeItem'> = localStorage,
  uuid: () => string = () => crypto.randomUUID()): Auth {
  const users = (): Record<string, string> => {
    try { return JSON.parse(store.getItem(FAKE_USERS) ?? '{}') as Record<string, string>; } catch { return {}; }
  };
  const current = (): Session | null => {
    try {
      const s = JSON.parse(store.getItem(FAKE_CURRENT) ?? 'null') as Session | null;
      return s && isUuid(s.userId) ? s : null;
    } catch { return null; }
  };
  return {
    mode: 'fake',
    session: async () => current(),
    async sendCode(email) {
      if (!emailOk(email)) throw new AuthError('EMAIL_INVALID');
    },
    async verifyCode(email, code) {
      if (!emailOk(email)) throw new AuthError('EMAIL_INVALID');
      if (!/^\d{6}$/.test(code.trim())) throw new AuthError('CODE_INVALID');   // any 6 digits: local work only
      const key = email.trim().toLowerCase();
      const u = users();
      if (!u[key] || !isUuid(u[key])) { u[key] = uuid(); store.setItem(FAKE_USERS, JSON.stringify(u)); }
      const s: Session = { userId: u[key], email: key };
      store.setItem(FAKE_CURRENT, JSON.stringify(s));
      return s;
    },
    signOut: async () => { store.removeItem(FAKE_CURRENT); },
    token: async () => { const s = current(); return s ? fakeToken(s.userId) : null; },
  };
}

type SupabaseClient = import('@supabase/supabase-js').SupabaseClient;

/** `make` is for tests only (a stand-in client); the app always loads supabase-js. */
export function createSupabaseAuth(url: string, anonKey: string, make?: () => Promise<SupabaseClient>): Auth {
  let client: Promise<SupabaseClient> | null = null;
  const load = make ?? (() => import('@supabase/supabase-js').then((m) => m.createClient(url, anonKey, {
    auth: { persistSession: true, autoRefreshToken: true, detectSessionInUrl: false, flowType: 'pkce' },
  })));
  const sb = () => (client ??= load().catch((e: unknown) => { client = null; throw e; }));   // a failed load is tried again next tap
  const toSession = (u: { id: string; email?: string | null } | null | undefined): Session | null =>
    u ? { userId: u.id, email: u.email ?? null } : null;
  return {
    mode: 'supabase',
    async session() {
      const { data } = await (await sb()).auth.getSession();
      return toSession(data.session?.user);
    },
    // every failure becomes its exact reason (core/auth.ts authErrorFrom); the library's text is never shown or logged
    async sendCode(email) {
      if (!emailOk(email)) throw new AuthError('EMAIL_INVALID');
      let error: unknown;
      try {
        ({ error } = await (await sb()).auth.signInWithOtp({ email: email.trim(), options: { shouldCreateUser: true } }));
      } catch (e) { error = e; }                                      // loading the library or the request itself failed
      if (error) throw authErrorFrom(error, 'send');
    },
    async verifyCode(email, code) {
      if (!emailOk(email)) throw new AuthError('EMAIL_INVALID');
      if (!/^\d{6,10}$/.test(code.trim())) throw new AuthError('CODE_INVALID');
      let res: Awaited<ReturnType<SupabaseClient['auth']['verifyOtp']>>;
      try {
        res = await (await sb()).auth.verifyOtp({ email: email.trim(), token: code.trim(), type: 'email' });
      } catch (e) { throw authErrorFrom(e, 'verify'); }
      if (res.error) throw authErrorFrom(res.error, 'verify');
      const s = toSession(res.data.user);
      if (!s) throw new AuthError('UNEXPECTED');                      // no error and no user: an answer we don't know
      return s;
    },
    async signOut() { await (await sb()).auth.signOut(); },
    async token() {
      const { data } = await (await sb()).auth.getSession();
      return data.session?.access_token ?? null;
    },
  };
}

/** A login that refuses everything: the build asked for Supabase without its two public settings. */
function misconfigured(): Auth {
  const no = async (): Promise<never> => { throw new AuthError('NOT_CONFIGURED'); };
  return { mode: 'supabase', session: async () => null, sendCode: no, verifyCode: no, signOut: async () => {}, token: async () => null };
}

export function createAuth(): Auth {
  const c = appConfig();
  const mode = pickAuthMode(c.authMode, c.supabaseUrl, c.supabaseAnonKey, c.productionBuild);
  if (mode === 'fake') return createFakeAuth();
  if (mode === 'supabase') return createSupabaseAuth(c.supabaseUrl!, c.supabaseAnonKey!);
  return misconfigured();
}
