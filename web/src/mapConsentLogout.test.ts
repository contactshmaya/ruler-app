// T-039 QA (Vera): the provider-notice taps (`ruler.mapConsent.<photo>`, D-209) never outlive a login. Every way a
// login ends – the logout button (signOutAndForget), expiry / an engine refusal (the shell's no-session effect runs
// forgetOpenQuoteHere), account delete – removes every such device key and the in-memory taps. The app's own
// singletons on a stub device store and a stub fetch, as in golive.test.ts.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { loginEnd, MAP_CONSENT_VERSION } from './core/shell';
import { mapConsentKey, mapConsentKeys } from './core/shellStore';
// @ts-expect-error -- no Node types in this web project; vitest runs in Node
import { readFileSync } from 'node:fs';

const mem = new Map<string, string>();
const ls = {
  get length() { return mem.size; },
  key: (i: number) => [...mem.keys()][i] ?? null,
  getItem: (k: string) => mem.get(k) ?? null,
  setItem: (k: string, v: string) => void mem.set(k, v),
  removeItem: (k: string) => void mem.delete(k),
};

describe('provider-notice taps are cleared whenever a login ends (T-039 QA)', () => {
  beforeEach(() => {
    mem.clear();
    vi.stubGlobal('localStorage', ls);
    vi.stubGlobal('fetch', async (url: string, init?: { method?: string }) => {
      if ((init?.method ?? 'GET') === 'DELETE' && url.endsWith('/me')) return new Response(null, { status: 204 });
      return Response.json({ reason: 'NOT_FOUND' }, { status: 404 });
    });
  });
  afterEach(() => { vi.unstubAllGlobals(); });

  const tapped = async () => {
    const { shellStore } = await import('./ui/shell/deps');
    for (const p of ['p1', 'p2']) mem.set(mapConsentKey(p), MAP_CONSENT_VERSION);
    mem.set('ruler.req.auto_map.p1', 'kept-rid');                    // other device keys stay
    shellStore.setState({ mapConsent: { p1: MAP_CONSENT_VERSION, p2: MAP_CONSENT_VERSION } });
    return shellStore;
  };
  const noTaps = () => expect(mapConsentKeys([...mem.keys()])).toEqual([]);

  it('the logout button (signOutAndForget)', async () => {
    const { auth } = await import('./ui/shell/deps');
    const { signOutAndForget } = await import('./ui/quote/deps');
    await auth.verifyCode('carpenter-a@example.test', '123456');
    const shell = await tapped();
    expect(await signOutAndForget()).toBe(true);
    noTaps();
    expect(shell.getState().mapConsent).toEqual({});
    expect(mem.get('ruler.req.auto_map.p1')).toBe('kept-rid');
  });

  for (const reason of ['AUTH_EXPIRED', 'NOT_INVITED'] as const) {
    it(`a login that ended from outside (${reason}): the shell's no-session effect`, async () => {
      expect(loginEnd(reason)).not.toBeNull();
      const { forgetOpenQuoteHere } = await import('./ui/quote/deps');
      const shell = await tapped();
      forgetOpenQuoteHere();                                           // Shell.tsx: session === null → this
      noTaps();
      expect(shell.getState().mapConsent).toEqual({});
    });
  }

  it('account delete', async () => {
    const { auth } = await import('./ui/shell/deps');
    const { deleteAccountHere } = await import('./ui/quote/deps');
    await auth.verifyCode('carpenter-b@example.test', '123456');
    const shell = await tapped();
    expect(await deleteAccountHere()).toEqual({ ok: true, deviceCleared: true });
    noTaps();
    expect(shell.getState().mapConsent).toEqual({});
  });

  it('wiring: the shell runs forgetOpenQuoteHere on every no-login state, and that clears the taps', () => {
    const code = (f: string) => (readFileSync(new URL(f, import.meta.url), 'utf8') as string).replace(/\r\n/g, '\n');
    expect(code('./ui/shell/Shell.tsx')).toMatch(/useEffect\(\(\) => \{ if \(session === null\) forgetOpenQuoteHere\(\); \}, \[session\]\);/);
    const deps = code('./ui/quote/deps.ts');
    expect(deps).toMatch(/export function forgetOpenQuoteHere\(\): void \{[^}]*forgetMapConsentHere\(\);/);
    expect(deps).toMatch(/export async function signOutAndForget[\s\S]*?forgetOpenQuoteHere\(\);[\s\S]*?auth\.signOut\(\)/);
  });
});
