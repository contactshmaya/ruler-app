import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';

// Build-time app settings (not secrets; app-CLAUDE §2: only VITE_SUPABASE_URL / VITE_SUPABASE_ANON_KEY carry VITE_).
//   AUTH_MODE    fake (default until Supabase is live, D-105) | supabase
//   ENGINE_ROOT  cloud engine API v1 root as the browser sees it (default: the dev proxy below)
const authMode = process.env.AUTH_MODE === 'supabase' ? 'supabase' : 'fake';
const engineRoot = process.env.ENGINE_ROOT || '/cloud/api/v1';

// Local dev mode only: everything on 127.0.0.1.
//   /api   → the local map editor's server (server/app.py, port 8765)
//   /cloud → the cloud engine (server/cloud_app.py, AUTH_MODE=fake, port 8766), path without /cloud
export default defineConfig({
  plugins: [react(), tailwindcss()],
  define: {
    __AUTH_MODE__: JSON.stringify(authMode),
    __ENGINE_ROOT__: JSON.stringify(engineRoot),
  },
  server: {
    host: '127.0.0.1',
    port: 5173,
    strictPort: true,
    // RULER_API_PORT / RULER_CLOUD_PORT: a second, synthetic-only copy can run next to the owner's (tests, screenshots)
    proxy: {
      '/api': { target: `http://127.0.0.1:${process.env.RULER_API_PORT ?? '8765'}`, changeOrigin: false },
      '/cloud': {
        target: `http://127.0.0.1:${process.env.RULER_CLOUD_PORT ?? '8766'}`, changeOrigin: false,
        rewrite: (p) => p.replace(/^\/cloud/, ''),
      },
    },
  },
  preview: { host: '127.0.0.1' },
  test: { include: ['src/**/*.test.ts'] },
});
