// T-030 (app-CLAUDE §6 "Delete account and data in settings from day one", privacy B1, security F4): delete the
// account. No DOM: the engine client, the device wipe and the sign-out come from adapters / the UI wiring.
// Order: the engine deletes first (jobs, photos, maps, renders, training copies and the login itself). Only when it
// answered yes does anything on this device go; a refusal keeps everything and says why (D-13).
import { EngineError, type CloudClient } from './cloud';
import type { ReasonLike } from './shell';

/** Every key the app keeps on the device starts with this (adapters/storage.ts, quoteStore, feedback, measurer). */
export const DEVICE_PREFIX = 'ruler.';
/** Device keys that belong to one login: `<prefix><userId>…`. Keys of other logins on the same device stay. */
export const USER_SCOPED_PREFIXES = ['ruler.quote.', 'ruler.limitWarn.', 'ruler.overLimit.'] as const;

/** The device keys to remove when `userId` deletes the account: this login's keys (quotes, signatures, settings, the
 * price-screen code, notices) and every app key not tied to a login (request ids, feedback outbox, measurer lock,
 * local test login). Another login's quote data on a shared device is kept. Keys of other apps are never touched. */
export function accountDeviceKeys(keys: readonly string[], userId: string): string[] {
  return keys.filter((k) => {
    if (!k.startsWith(DEVICE_PREFIX)) return false;
    const scoped = USER_SCOPED_PREFIXES.find((p) => k.startsWith(p));
    if (!scoped) return true;
    const owner = k.slice(scoped.length).split('.')[0];
    if (owner !== 'none') return owner === userId;
    // 'none': quote keys written while no login was active. Tied to the device's last login (T-035): only that
    // account's delete removes them; untied ones (no login known when written) go with any login's delete, as before.
    const tied = orphanOwner(k);
    return tied === null || tied === userId;
  });
}

// ---------------------------------------------------------------- T-035 item 1: orphan quotes (D-201 "nothing lost")
// A quote save that runs after the login is gone (e.g. expiry mid-edit) has no account. It is written under
// `ruler.quote.none.<last login>.<name>` (the account that last logged in on this device, LAST_LOGIN_KEY), so it is
// tied to that account, and moved into `ruler.quote.<that account>.` at its next login. Another login never reads it
// (it only reads its own prefix) and never adopts it (only keys tied to its own id move). With no login ever known
// the old untied form `ruler.quote.none.<name>` stays.

/** The device key that holds the id of the account that last logged in on this device. */
export const LAST_LOGIN_KEY = 'ruler.lastLogin';
const QUOTE_PREFIX = 'ruler.quote.';
const NONE_PREFIX = `${QUOTE_PREFIX}none.`;
/** First name part of an untied orphan key (the quote store's own names: settings, job.<id>, pin, pinTries, and
 * T-042's kitchen.<id>, T-123's look.<id>). */
const QUOTE_NAMES = new Set(['settings', 'job', 'pin', 'pinTries', 'pinForget', 'kitchen', 'look']);   // T-056: pinForget; T-123: look

/** The key a quote value goes to when no login is active: tied to the last login if one is known. */
export function orphanQuoteKey(lastLogin: string | null, name: string): string {
  return lastLogin ? `${NONE_PREFIX}${lastLogin}.${name}` : `${NONE_PREFIX}${name}`;
}

/** For an orphan quote key: the account it is tied to, or null when untied. undefined: not an orphan key. */
export function orphanOwner(key: string): string | null | undefined {
  if (!key.startsWith(NONE_PREFIX)) return undefined;
  const first = key.slice(NONE_PREFIX.length).split('.')[0] ?? '';
  return QUOTE_NAMES.has(first) ? null : first;
}

/** The orphan keys tied to `userId` and where each goes (`ruler.quote.<userId>.<name>`). Untied keys and keys tied to
 * another account are never picked. */
export function orphanMoves(keys: readonly string[], userId: string): { from: string; to: string; name: string }[] {
  if (!userId || userId === 'none' || QUOTE_NAMES.has(userId)) return [];
  const tied = `${NONE_PREFIX}${userId}.`;
  return keys.filter((k) => k.startsWith(tied)).map((k) => {
    const name = k.slice(tied.length);
    return { from: k, to: `${QUOTE_PREFIX}${userId}.${name}`, name };
  });
}

/** T-042 P1b (app-CLAUDE §6a, decided by George, accepted by the CTO): the kitchen's device copies of one login – its
 * own (`ruler.quote.<user>.kitchen.<job>`) and the ones saved while no login was active and tied to it, plus untied
 * ones. They go when that login ends, like the map copies (the editor stores, dropped from memory at logout whether
 * their edits reached the engine or not – the kitchen follows that exactly: an edit not synced yet goes too). The
 * engine keeps the last saved kitchen. The job quotes are not touched (D-201 keeps them). */
export function kitchenCopyKeys(keys: readonly string[], userId: string | null): string[] {
  const mine = userId ? [`${QUOTE_PREFIX}${userId}.kitchen.`, `${NONE_PREFIX}${userId}.kitchen.`] : [];
  return keys.filter((k) => [...mine, `${NONE_PREFIX}kitchen.`].some((p) => k.startsWith(p)));
}

/** Which value the account keeps when an orphan moves in. Job quotes and settings: the orphan (it was saved after
 * everything under the account's own prefix: orphans move in at each login of that account). The price-screen code:
 * the account's own if it has one. Wrong-code count: the stricter (later wait, then more fails), so moving never
 * shortens a wait. */
export function mergedOrphanValue(name: string, orphan: string, account: string | null): string {
  if (account === null) return orphan;
  if (name === 'pin') return account || orphan;
  if (name === 'pinTries') {
    const read = (v: string): [number, number] => { try { const t = JSON.parse(v) as { fails?: unknown; until?: unknown }; return [Number(t.until) || 0, Number(t.fails) || 0]; } catch { return [0, 0]; } };
    const [ou, of] = read(orphan), [au, af] = read(account);
    return ou > au || (ou === au && of > af) ? orphan : account;
  }
  return orphan;
}

// D-201 (owner 2026-12-21): logout, expiry and an engine refusal keep every login's job quotes whole on the device
// (customer name, signature and site note included), under that login's key prefix; the T-033 strip is gone. Only the
// account delete (deleteAccount below, keys from accountDeviceKeys) removes a login's device data.

export type DeleteAccountResult =
  | { ok: true; deviceCleared: boolean }
  | { ok: false; refusal: ReasonLike };

export interface DeleteAccountDeps {
  client: Pick<CloudClient, 'deleteMe'>;
  /** Remove this login's data from the device (storage adapter + in-memory stores). */
  clearDevice: () => Promise<void>;
  signOut: () => Promise<void>;
}

/** Delete the account on the engine, then this device's copies, then sign out. A refusal (offline, engine down, login
 * expired …) changes nothing here and returns the engine's reason code; the account is then NOT deleted. */
export async function deleteAccount(d: DeleteAccountDeps): Promise<DeleteAccountResult> {
  try {
    await d.client.deleteMe();
  } catch (e) {
    return { ok: false, refusal: e instanceof EngineError
      ? { reason: e.reason, resetsAt: e.resetsAt, params: e.params }
      : { reason: 'SERVER_ERROR' } };
  }
  let deviceCleared = true;
  try { await d.clearDevice(); } catch { deviceCleared = false; }   // the screen says so: the account itself is gone
  try { await d.signOut(); } catch { /* the login no longer exists on the server: its token is refused from now on */ }
  return { ok: true, deviceCleared };
}
