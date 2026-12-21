// @NATIVE_MIGRATION storage: localStorage for small device values (request ids, feedback outbox, quote saves that report a full or blocked storage); native: AsyncStorage / MMKV.
import type { Kv } from '../core/shellStore';

export const deviceKv: Kv = {
  get: (k) => { try { return localStorage.getItem(k); } catch { return null; } },
  set: (k, v) => { try { localStorage.setItem(k, v); } catch { /* storage full or blocked: the value lives for this visit only */ } },
  del: (k) => { try { localStorage.removeItem(k); } catch { /* blocked: nothing stored */ } },
};

/** T-019 r7: a write whose failure matters (quote settings, job quotes): throws a reason code the store shows
 * (core saveFailReason) instead of keeping the value for this visit only. */
export function deviceKvSave(k: string, v: string): void {
  try { localStorage.setItem(k, v); } catch (e) {
    const name = (e as { name?: string } | null)?.name ?? '';
    throw new Error(name === 'QuotaExceededError' || name === 'NS_ERROR_DOM_QUOTA_REACHED' ? 'STORAGE_FULL' : 'STORAGE_BLOCKED');
  }
}

/** T-030: every key this app's origin keeps on the device (the account delete: core/account.ts picks which go). The app
 * keeps no IndexedDB data today; when it does, its wipe belongs here too. */
export function deviceKeys(): string[] {
  try {
    const ks: string[] = [];
    for (let i = 0; i < localStorage.length; i++) { const k = localStorage.key(i); if (k !== null) ks.push(k); }
    return ks;
  } catch { return []; }   // storage blocked: nothing was kept
}

/** T-030: remove the keys `pick` chooses; throws STORAGE_BLOCKED when any of them is still there afterwards. */
export function removeDeviceKeys(pick: (keys: string[]) => string[]): void {
  pick(deviceKeys()).forEach((k) => deviceKv.del(k));
  if (pick(deviceKeys()).length) throw new Error('STORAGE_BLOCKED');
}

export const newId = (): string => crypto.randomUUID();
export const sleep = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));
