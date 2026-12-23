// T-045 (Vera), tests only: run scripts/e2e.mjs with its app port (RULER_E2E_PORT + 1) held by another server and a
// bare environment; e2e.mjs must stop at once (before any build or server) with exit 1, naming the app port.
import { spawnSync } from 'node:child_process';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { holdPort } from './ports.mjs';

export async function e2eWithAppPortTaken() {
  const held = await holdPort('0.0.0.0');
  try {
    const web = join(dirname(fileURLToPath(import.meta.url)), '..');
    const r = spawnSync(process.execPath, [join(web, 'scripts', 'e2e.mjs')], {
      cwd: web, encoding: 'utf8', timeout: 30_000,
      env: { PATH: process.env.PATH ?? '', SYSTEMROOT: process.env.SYSTEMROOT ?? '', RULER_E2E_PORT: String(held.port - 1) },
    });
    return { app: held.port, status: r.status, stderr: r.stderr ?? '' };
  } finally {
    await held.close();
  }
}
