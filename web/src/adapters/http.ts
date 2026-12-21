// @NATIVE_MIGRATION network: uses the browser's fetch (same-origin /api via the Vite proxy); native: React Native's fetch with the engine's full URL.
import type { HttpFn } from '../core/api';

export const browserHttp: HttpFn = (url, init) => fetch(url, { ...init, cache: 'no-store' });
