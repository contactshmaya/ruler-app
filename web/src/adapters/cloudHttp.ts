// @NATIVE_MIGRATION network: the browser's fetch for the cloud engine API (same-origin path, dev proxy /cloud); native: React Native's fetch with the engine's full URL.
import type { CloudHttp } from '../core/cloud';

export const cloudHttp: CloudHttp = (url, init) =>
  fetch(url, { method: init?.method, headers: init?.headers, body: init?.body as BodyInit | undefined, cache: 'no-store' });
