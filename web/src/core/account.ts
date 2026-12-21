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
    return owner === userId || owner === 'none';   // 'none': quote keys written while no login was known
  });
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
