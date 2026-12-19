/// <reference types="vite/client" />

/** Build-time settings (vite.config.ts `define`); not secrets. */
declare const __AUTH_MODE__: string;
declare const __ENGINE_ROOT__: string;
/** true only for `vite build` in production mode: the fake login is never used then. */
declare const __PRODUCTION_BUILD__: boolean;
/** false in a production build: the fake login (adapters/fakeAuth.ts) is then dead code and left out of the bundle. */
declare const __FAKE_LOGIN__: boolean;
/** Feature flags (core/flags.ts buildFlags): all off in a production build. */
declare const __FLAGS__: import('./core/flags').Flags;
