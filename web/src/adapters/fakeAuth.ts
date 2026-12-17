// @NATIVE_MIGRATION auth: localStorage + crypto.randomUUID (fake login for local work); native: not shipped (dev builds only).
// The fake login: local work against the engine with AUTH_MODE=fake (`Bearer fake:<uuid>`, any 6 digits). Only dev and
// `npm run build:local` contain it: adapters/auth.ts uses it behind __FAKE_LOGIN__ (false in a production build), so
// the production bundle has none of this file (scripts/prod-bundle-check.mjs fails the check if a marker is found).
import { AuthError, emailOk, fakeToken, isUuid, type Auth, type Session } from '../core/auth';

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
