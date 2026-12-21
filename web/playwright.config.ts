// Playwright (T-032, D-198): real-browser tests of the built app (build:local, fake login) against the local engine.
// Run only through `npm run e2e` (scripts/e2e.mjs starts the engine and the app, then this runner). Not in
// `npm run check`, the smoke run or any build. Chromium only. Screenshots / traces on failure only, in e2e-results/
// (git-ignored; they show synthetic data only, never a customer photo).
import { defineConfig } from '@playwright/test';

export default defineConfig({
  testDir: 'e2e',
  testMatch: '*.e2e.ts',
  outputDir: 'e2e-results',
  fullyParallel: false,
  workers: 1,
  retries: 0,
  forbidOnly: true,
  timeout: 120_000,
  expect: { timeout: 15_000 },
  reporter: [['list']],
  use: {
    baseURL: process.env.RULER_E2E_URL,
    browserName: 'chromium',
    viewport: { width: 1366, height: 1024 },          // tablet landscape (app-CLAUDE §6)
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
    video: 'off',
  },
});
