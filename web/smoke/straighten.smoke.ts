// T-023 smoke, flag `straighten` on ($0, synthetic kitchen, engine STRAIGHTEN_PREVIEW=stub): as-is colour preview →
// "align fronts" waits for a checked map → the map is checked (owner_checked, D-77) → a new as-is preview of that
// version → the aligned (stub) job → its image is a JPEG and differs from the as-is one; toggle state; edit = stale.
import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
import { createCloudClient, type CloudHttp } from '../src/core/cloud';
import { createShellStore, type Kv } from '../src/core/shellStore';
import { createStraightenStore, straightenKey, straightenScreen } from '../src/core/straighten';
import { buildFlags } from '../src/core/flags';
import { fakeToken } from '../src/core/auth';
import { MAP_CONSENT_VERSION } from '../src/core/shell';

const URL_ = process.env.RULER_SMOKE_URL!;
const PHOTO = readFileSync(process.env.RULER_SMOKE_PHOTO!);
const http: CloudHttp = (url, init) => fetch(URL_ + url, { method: init?.method, headers: init?.headers, body: init?.body as never });
const user = crypto.randomUUID();
const client = createCloudClient({ http, root: '/api/v1', token: async () => fakeToken(user), lang: () => 'en' });
const kvData = new Map<string, string>();
const kv: Kv = { get: (k) => kvData.get(k) ?? null, set: (k, v) => void kvData.set(k, v), del: (k) => void kvData.delete(k) };
const deps = { client, kv, uuid: () => crypto.randomUUID(), sleep: (ms: number) => new Promise<void>((r) => setTimeout(r, ms)), pollMs: 200 };
const shell = createShellStore(deps);
const str = createStraightenStore(deps);
const flag = buildFlags({ production: false, mode: 'localtest' }).straighten;
const COLOR = '#4F7A6A';

const screen = async (photo: string) => {
  const s = str.getState();
  const v = s.maps[photo]!.version!;
  const k = straightenKey(photo, COLOR, v);
  return { k, out: straightenScreen({ flag, server: (await client.health()).straighten, map: s.maps[photo], asIs: s.asIs[k], aligned: s.aligned[k], view: s.view[k] }) };
};
const image = async (jobId: string) => {
  const r = await fetch(URL_ + client.jobImagePath(jobId), { headers: await client.authHeaders() });
  expect(r.status).toBe(200);
  return new Uint8Array(await r.arrayBuffer());
};

describe('align fronts (T-023, flag on, stub engine)', () => {
  let photo = '';
  it('flag on in the local test build; the engine offers the step', async () => {
    expect(flag).toBe(true);
    expect((await client.health()).straighten).toMatchObject({ available: true });
  });

  it('as-is preview on an unchecked map: disabled, "check the map first"; the engine refuses too', async () => {
    const p = await shell.getState().createProject('Synthetic kitchen – align');
    expect(await shell.getState().upload(PHOTO, 'image/jpeg', { allowSmall: false, longSide: 1800 })).toBe(true);
    await shell.getState().openProject(p!.project_id);
    await shell.getState().consentToMaps(MAP_CONSENT_VERSION);
    photo = shell.getState().project!.photos[0]!.photo_id;
    await str.getState().loadMap(photo);
    expect((await screen(photo)).out).toMatchObject({ show: true, enabled: false, why: 'needPreview' });
    await shell.getState().preview(photo, COLOR);
    str.getState().noteAsIs(photo, shell.getState().previews[photo]!.job);
    expect((await screen(photo)).out).toMatchObject({ enabled: false, why: 'needCheck' });
    const v = str.getState().maps[photo]!.version!;
    await expect(client.straighten(photo, crypto.randomUUID(), COLOR, v)).rejects.toMatchObject({ reason: 'MAP_NOT_CHECKED' });
  });

  it('checked map → a new as-is preview of that version → aligned (stub) image, toggle at "aligned"', async () => {
    const mv = (await client.getMap(photo))!;
    await client.putMap(photo, { ...(mv.map as object), owner_checked: new Date().toISOString() }, mv.version);
    await str.getState().loadMap(photo);
    expect((await screen(photo)).out).toMatchObject({ enabled: false, why: 'needPreview' });   // the old preview is stale
    await shell.getState().preview(photo, COLOR);
    str.getState().noteAsIs(photo, shell.getState().previews[photo]!.job);
    expect((await screen(photo)).out).toMatchObject({ enabled: true, why: null });
    await str.getState().straighten(photo, COLOR);
    const { k, out } = await screen(photo);
    expect(out).toMatchObject({ toggle: true, shown: 'aligned', error: null });
    const aligned = str.getState().aligned[k]!.job!;
    expect(aligned.result).toMatchObject({ mode: 'straighten', stub: true, map_version: mv.version + 1 });
    const a = await image(str.getState().asIs[k]!.job_id);
    const b = await image(aligned.job_id);
    expect([b[0], b[1]]).toEqual([0xff, 0xd8]);
    expect(b.length === a.length && b.every((x, i) => x === a[i])).toBe(false);
    str.getState().setView(k, 'asIs');
    expect((await screen(photo)).out.shown).toBe('asIs');
  });

  it('a map edit makes the aligned image stale (new version, no toggle, needs a new as-is preview)', async () => {
    const mv = (await client.getMap(photo))!;
    const { owner_checked: _drop, ...rest } = mv.map as Record<string, unknown>;
    await client.putMap(photo, rest, mv.version);
    await str.getState().loadMap(photo);
    expect((await screen(photo)).out).toMatchObject({ toggle: false, shown: 'asIs', enabled: false, why: 'needPreview' });
  });
});
