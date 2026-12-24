import { execFileSync } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { defineConfig, loadEnv } from 'vite';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';
import { buildAuthMode } from './src/core/auth.ts';
import { buildFlags } from './src/core/flags.ts';
import { metaCsp } from './src/core/csp.ts';
import { productionHeaders, simPageHeaders } from './scripts/vercel-headers.mjs';

// Build-time app settings (not secrets; app-CLAUDE §2: only VITE_SUPABASE_URL / VITE_SUPABASE_ANON_KEY carry VITE_).
//   AUTH_MODE    fake (default for dev and local builds, D-105) | supabase. A production build (`npm run build`)
//                defaults to supabase and fails without its two public settings; it never ships the fake login
//                (__FAKE_LOGIN__ false: the code is removed, `npm run check:prodbundle` proves it).
//                Local build with the test login: `npm run build:local`.
//   ENGINE_ROOT  cloud engine API v1 root as the browser sees it (default: the dev proxy below)
//   RULER_FLAGS  feature flags for dev / local builds (comma list; core/flags.ts). Production: all off. The local test
//                build (mode localtest) has `straighten` on (T-023).
const engineRoot = process.env.ENGINE_ROOT || '/cloud/api/v1';

/** T-057: the app version every feedback note carries: package.json version + the build's short git sha (hosting:
 * VERCEL_GIT_COMMIT_SHA; local: `git rev-parse`; neither: `nogit`). Only a version number and hex digits, never an
 * environment value of any other kind. At most 32 characters (the engine's limit). */
function appVersionOf(): string {
  const pkg = (JSON.parse(readFileSync(new URL('./package.json', import.meta.url), 'utf8')) as { version?: string }).version ?? '0.0.0';
  let sha = process.env.VERCEL_GIT_COMMIT_SHA ?? '';
  if (!sha) {
    try { sha = execFileSync('git', ['rev-parse', '--short=7', 'HEAD'], { encoding: 'utf8', stdio: ['ignore', 'pipe', 'ignore'] }).trim(); } catch { sha = ''; }
  }
  sha = /^[0-9a-f]{7,40}$/i.test(sha) ? sha.slice(0, 7).toLowerCase() : 'nogit';
  const version = /^[0-9A-Za-z.-]{1,20}$/.test(pkg) ? pkg : '0.0.0';
  return `${version}+${sha}`;
}

// Local dev mode only: everything on 127.0.0.1.
//   /api   → the local map editor's server (server/app.py, port 8765)
//   /cloud → the cloud engine (server/cloud_app.py, RULER_ENV=development, AUTH_MODE=fake, port 8766), path without /cloud
export default defineConfig(({ command, mode }) => {
  // only whether the two public settings exist is read here; their values are never printed.
  // RULER_ENV_DIR (checks only): read env files from that folder instead of web/ (the production-bundle check points
  // it at an empty folder and passes placeholder settings on the command line, so no real setting is ever loaded)
  const envDir = process.env.RULER_ENV_DIR || process.cwd();
  const env = { ...loadEnv(mode, envDir, 'VITE_SUPABASE_'), ...process.env };
  let auth: ReturnType<typeof buildAuthMode>;
  try {
    auth = buildAuthMode({ authMode: process.env.AUTH_MODE, command, mode,
      hasUrl: !!env.VITE_SUPABASE_URL, hasAnonKey: !!env.VITE_SUPABASE_ANON_KEY });
  } catch (e) {
    // a plain, short reason instead of a config stack trace (the text names variables only, never values)
    console.error(`\n  ${(e as Error).message}\n`);
    process.exit(1);
  }
  // T-030 item 9: every build carries its own CSP meta tag (core/csp.ts layer 2: connect-src = this build's Supabase
  // project + engine origin); the hosted headers (web/vercel.json, layer 1) are also sent by `vite preview`, so the
  // e2e run proves the app works under both. Not in dev: the dev server needs inline scripts for hot reload.
  let csp: string;
  try {
    csp = metaCsp({ supabaseUrl: env.VITE_SUPABASE_URL, engineRoot });
  } catch (e) {
    console.error(`\n  ${(e as Error).message}\n`);   // names the setting, never its value
    process.exit(1);
  }
  return {
  plugins: [react(), tailwindcss(), {
    // T-073: `vite preview` sends vercel.json's simulator rule too (X-Robots-Tag noindex on /s/…), as the host does
    name: 'ruler-sim-noindex',
    configurePreviewServer(server) {
      const extra = simPageHeaders();
      server.middlewares.use((req, res, next) => {
        if (req.url?.startsWith('/s/')) for (const [k, v] of Object.entries(extra)) res.setHeader(k, v);
        next();
      });
    },
  }, {
    name: 'ruler-csp-meta',
    apply: 'build',
    transformIndexHtml: () => [{ tag: 'meta', attrs: { 'http-equiv': 'Content-Security-Policy', content: csp }, injectTo: 'head-prepend' }],
  }],
  envDir,
  define: {
    __AUTH_MODE__: JSON.stringify(auth.authMode),
    __PRODUCTION_BUILD__: JSON.stringify(auth.production),
    // the fake login is only in dev and local builds; false here makes it dead code the bundler removes
    __FAKE_LOGIN__: JSON.stringify(!auth.production),
    __ENGINE_ROOT__: JSON.stringify(engineRoot),
    __FLAGS__: JSON.stringify(buildFlags({ production: auth.production, mode, list: process.env.RULER_FLAGS })),
    // T-024 feature flag `glass` (D-178 glass fronts): on everywhere (CTO 2026-12-19: D-178 is decided, D-179 no wait)
    __GLASS_FLAG__: JSON.stringify(true),
    // T-057: feedback notes say which build wrote them (package version + short git sha; not a secret)
    __APP_VERSION__: JSON.stringify(appVersionOf()),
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
  preview: { host: '127.0.0.1', headers: productionHeaders() },
  test: { include: ['src/**/*.test.ts'] },
  };
});
