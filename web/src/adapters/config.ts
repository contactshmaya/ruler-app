// App settings fixed at build time (vite.config.ts). Only VITE_SUPABASE_URL and VITE_SUPABASE_ANON_KEY may carry the
// VITE_ prefix (app-CLAUDE §2): both are public by design. AUTH_MODE and the engine path come in through `define`.
export interface AppConfig {
  authMode: string;                 // 'fake' (default, D-105) | 'supabase'
  engineRoot: string;               // engine API v1 root, e.g. '/cloud/api/v1' (dev proxy)
  supabaseUrl: string | undefined;
  supabaseAnonKey: string | undefined;
}

export function appConfig(): AppConfig {
  return {
    authMode: __AUTH_MODE__,
    engineRoot: __ENGINE_ROOT__,
    supabaseUrl: import.meta.env.VITE_SUPABASE_URL as string | undefined,
    supabaseAnonKey: import.meta.env.VITE_SUPABASE_ANON_KEY as string | undefined,
  };
}
