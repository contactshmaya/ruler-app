// T-045 (Vera): `npm run e2e` stops with a clear error when its engine or app port is taken, instead of running the
// browser tests against whatever answers there (scripts/ports.mjs, scripts/e2e.mjs step 1).
import { afterEach, describe, expect, it } from 'vitest';
import { e2eWithAppPortTaken } from '../scripts/e2e-port-guard.mjs';
import { holdPort, portTaken, takenPorts } from '../scripts/ports.mjs';

const held: { close: () => Promise<void> }[] = [];
afterEach(async () => { await Promise.all(held.splice(0).map((h) => h.close())); });

describe('e2e ports (T-045)', () => {
  it('a port something listens on is taken, on 127.0.0.1 and on 0.0.0.0', async () => {
    for (const host of ['127.0.0.1', '0.0.0.0']) {
      const h = await holdPort(host); held.push(h);
      expect(await portTaken(h.port), host).not.toBeNull();
    }
  });
  it('a free port is free; takenPorts names the taken one', async () => {
    const h = await holdPort('127.0.0.1');
    await h.close();
    expect(await portTaken(h.port)).toBeNull();
    const busy = await holdPort('0.0.0.0'); held.push(busy);
    expect(await takenPorts({ engine: h.port, app: busy.port })).toEqual([{ name: 'app', port: busy.port, why: expect.any(String) }]);
  });
  it('npm run e2e stops at once (exit 1, the app port named) when the app port is taken', async () => {
    const r = await e2eWithAppPortTaken();
    expect(r.status, r.stderr).toBe(1);
    expect(r.stderr).toContain(`the app port ${r.app} is taken`);
  }, 40_000);
});
