// T-030 smoke on the local cloud engine ($0, synthetic kitchen only, its own login): "Delete account and all data"
// through core/account.ts deletes the jobs and photos on the engine, then this device's keys, then signs out; another
// login's data stays.
import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
import { accountDeviceKeys, deleteAccount } from '../src/core/account';
import { createCloudClient, type CloudHttp } from '../src/core/cloud';
import { createShellStore, type Kv } from '../src/core/shellStore';
import { fakeToken } from '../src/core/auth';

const URL_ = process.env.RULER_SMOKE_URL!;
const PHOTO = readFileSync(process.env.RULER_SMOKE_PHOTO!);
const http: CloudHttp = (url, init) => fetch(URL_ + url, { method: init?.method, headers: init?.headers, body: init?.body as never });
const me = crypto.randomUUID();
const other = crypto.randomUUID();
const mk = (user: string) => createCloudClient({ http, root: '/api/v1', token: async () => fakeToken(user), lang: () => 'en' });
const client = mk(me);
const kvData = new Map<string, string>();
const kv: Kv = { get: (k) => kvData.get(k) ?? null, set: (k, v) => void kvData.set(k, v), del: (k) => void kvData.delete(k) };
const shell = (c: typeof client) => createShellStore({ client: c, kv, uuid: () => crypto.randomUUID(), sleep: async () => {}, pollMs: 200 });

describe('account delete smoke (T-030)', () => {
  it('deletes the jobs and photos on the engine, then the device keys, then the login; another login keeps its job', async () => {
    const st = shell(client);
    const job = (await st.getState().createProject('Synthetic kitchen'))!.project_id;
    expect(await st.getState().upload(PHOTO, 'image/jpeg', { allowSmall: false, longSide: 1800 })).toBe(true);
    const photo = st.getState().project!.photos[0]!.photo_id;
    const os = shell(mk(other));
    const otherJob = (await os.getState().createProject('Other kitchen'))!.project_id;
    kvData.set(`ruler.quote.${me}.job.${job}`, '{}');
    kvData.set(`ruler.quote.${other}.job.${otherJob}`, '{}');

    let signedOut = false;
    const r = await deleteAccount({
      client,
      clearDevice: async () => { accountDeviceKeys([...kvData.keys()], me).forEach((k) => kvData.delete(k)); },
      signOut: async () => { signedOut = true; },
    });
    expect(r).toEqual({ ok: true, deviceCleared: true });
    expect(signedOut).toBe(true);

    const img = await fetch(URL_ + client.photoImagePath(photo), { headers: await client.authHeaders() });
    expect(img.status).toBe(404);
    // the same token afterwards: no job of the account (or, once the engine refuses deleted logins, a refusal)
    const after = await client.projects().catch((e: unknown) => e);
    if (Array.isArray(after)) expect(after.map((p) => p.project_id)).not.toContain(job);
    else expect(after).toMatchObject({ status: expect.any(Number) });
    expect([...kvData.keys()].some((k) => k.includes(me))).toBe(false);
    expect(kvData.has(`ruler.quote.${other}.job.${otherJob}`)).toBe(true);
    expect((await mk(other).projects()).map((p) => p.project_id)).toContain(otherJob);
  });
});
