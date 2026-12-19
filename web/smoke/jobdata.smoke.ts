// T-025 smoke on the local cloud engine ($0, synthetic kitchen only, its own login): close a job and open it again,
// delete one photo (its image is gone, the other stays), delete the job (gone from the list), another login can
// delete nothing of it.
import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
import { createCloudClient, EngineError, type CloudHttp } from '../src/core/cloud';
import { createShellStore, type Kv } from '../src/core/shellStore';
import { fakeToken } from '../src/core/auth';

const URL_ = process.env.RULER_SMOKE_URL!;
const PHOTO = readFileSync(process.env.RULER_SMOKE_PHOTO!);
const http: CloudHttp = (url, init) => fetch(URL_ + url, { method: init?.method, headers: init?.headers, body: init?.body as never });
const mk = (user: string) => createCloudClient({ http, root: '/api/v1', token: async () => fakeToken(user), lang: () => 'en' });
const client = mk(crypto.randomUUID());
const stranger = mk(crypto.randomUUID());
const kvData = new Map<string, string>();
const kv: Kv = { get: (k) => kvData.get(k) ?? null, set: (k, v) => void kvData.set(k, v), del: (k) => void kvData.delete(k) };
const shell = createShellStore({ client, kv, uuid: () => crypto.randomUUID(), sleep: (ms) => new Promise((r) => setTimeout(r, ms)), pollMs: 200 });
const st = () => shell.getState();

describe('job data smoke (T-025: close, delete photo, delete job)', () => {
  let job = '';
  let photos: string[] = [];

  it('a job with two photos; close it and open it again', async () => {
    job = (await st().createProject('Synthetic kitchen'))!.project_id;
    for (let i = 0; i < 2; i++) expect(await st().upload(PHOTO, 'image/jpeg', { allowSmall: false, longSide: 1800 })).toBe(true);
    photos = st().project!.photos.map((p) => p.photo_id);
    expect(await st().setClosed(true)).toBe(true);
    expect(st().project?.closed_at).toBeTruthy();
    const days = (Date.parse(st().project!.photos_delete_at!) - Date.parse(st().project!.closed_at!)) / 86_400_000;
    expect(days).toBe(90);
    expect((await client.project(job)).closed_at).toBe(st().project?.closed_at);
    expect(await st().setClosed(false)).toBe(true);
    expect((await client.project(job)).closed_at).toBeNull();
  });

  it('another login deletes nothing of it', async () => {
    for (const f of [() => stranger.deletePhoto(photos[0]!), () => stranger.deleteProject(job), () => stranger.setClosed(job, true)]) {
      const e = await f().catch((x: unknown) => x);
      expect(e).toBeInstanceOf(EngineError);
      expect((e as EngineError).reason).toBe('NOT_FOUND');
    }
    expect((await client.project(job)).photos).toHaveLength(2);
  });

  it('delete one photo: its image is gone, the other stays', async () => {
    expect(await st().deletePhoto(photos[0]!)).toBe(true);
    expect(st().project?.photos.map((p) => p.photo_id)).toEqual([photos[1]]);
    const r = await fetch(URL_ + client.photoImagePath(photos[0]!), { headers: await client.authHeaders() });
    expect(r.status).toBe(404);
    const kept = await fetch(URL_ + client.photoImagePath(photos[1]!), { headers: await client.authHeaders() });
    expect(kept.status).toBe(200);
  });

  it('delete the job: gone from the list and the engine', async () => {
    await st().loadProjects();
    expect(await st().deleteProject(job)).toEqual([photos[1]]);
    expect(st().project).toBeNull();
    expect((await client.projects()).map((p) => p.project_id)).not.toContain(job);
    const r = await fetch(URL_ + client.photoImagePath(photos[1]!), { headers: await client.authHeaders() });
    expect(r.status).toBe(404);
  });
});
