// @NATIVE_MIGRATION storage: localStorage for small device values (request ids, feedback outbox); native: AsyncStorage / MMKV.
import type { Kv } from '../core/shellStore';

export const deviceKv: Kv = {
  get: (k) => { try { return localStorage.getItem(k); } catch { return null; } },
  set: (k, v) => { try { localStorage.setItem(k, v); } catch { /* storage full or blocked: the value lives for this visit only */ } },
  del: (k) => { try { localStorage.removeItem(k); } catch { /* blocked: nothing stored */ } },
};

export const newId = (): string => crypto.randomUUID();
export const sleep = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));
