// Smoke run only (npm run smoke): the app shell's core against a real local cloud engine (fake login, fake map and
// render providers, synthetic kitchen, $0). Started by scripts/smoke.mjs, which also starts and stops the engine.
import { defineConfig } from 'vitest/config';

export default defineConfig({
  test: { include: ['smoke/**/*.smoke.ts'], testTimeout: 120_000 },
});
