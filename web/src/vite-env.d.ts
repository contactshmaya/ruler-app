/// <reference types="vite/client" />

/** Build-time settings (vite.config.ts `define`); not secrets. */
declare const __AUTH_MODE__: string;
declare const __ENGINE_ROOT__: string;
/** true only for `vite build` in production mode: the fake login is never used then. */
declare const __PRODUCTION_BUILD__: boolean;
