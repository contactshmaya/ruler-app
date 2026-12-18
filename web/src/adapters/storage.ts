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

export const newId = (): string => crypto.randomUUID();
export const sleep = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));
