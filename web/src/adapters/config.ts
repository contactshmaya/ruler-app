// App settings fixed at build time (vite.config.ts). Only VITE_SUPABASE_URL and VITE_SUPABASE_ANON_KEY may carry the
// VITE_ prefix (app-CLAUDE §2): both are public by design. AUTH_MODE and the engine path come in through `define`.
import type { Flags } from '../core/flags';
export interface AppConfig {
  authMode: string;                 // 'fake' (default for dev / local builds, D-105) | 'supabase'
  productionBuild: boolean;         // a production build never falls back to the fake login
  engineRoot: string;               // engine API v1 root, e.g. '/cloud/api/v1' (dev proxy)
  supabaseUrl: string | undefined;
  supabaseAnonKey: string | undefined;
  flags: Flags;                     // feature flags (core/flags.ts); all off in production
  glass: boolean;                   // T-024 feature flag `glass` (core/glass.ts): on in every build (CTO 2026-12-19)
}

export function appConfig(): AppConfig {
  return {
    authMode: __AUTH_MODE__,
    productionBuild: __PRODUCTION_BUILD__,
    engineRoot: __ENGINE_ROOT__,
    supabaseUrl: import.meta.env.VITE_SUPABASE_URL as string | undefined,
    supabaseAnonKey: import.meta.env.VITE_SUPABASE_ANON_KEY as string | undefined,
    flags: __FLAGS__,
    glass: __GLASS_FLAG__,
  };
}
