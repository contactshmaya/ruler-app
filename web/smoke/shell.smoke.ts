// End-to-end smoke of the app shell's core on the local cloud engine (no browser, no new packages):
// fake login → new job → 8 synthetic photos (one under 1600 px: refused, then "use it anyway") → automatic maps up
// to the user's daily limit, then past it for this started job (D-151); a new job refused with USER_DAILY (reason +
// reset) → open a map in the editor store,
// edit, save a new version → colour preview render → the render image is a JPEG.
import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
import { createCloudClient, type CloudHttp } from '../src/core/cloud';
import { createCloudEditorApi } from '../src/core/cloudEditor';
import { createShellStore, type Kv } from '../src/core/shellStore';
import { createEditorStore } from '../src/core/store';
import { reasonText } from '../src/core/shell';
import { fakeToken } from '../src/core/auth';

const URL_ = process.env.RULER_SMOKE_URL!;
const PHOTO = readFileSync(process.env.RULER_SMOKE_PHOTO!);
const SMALL = readFileSync(process.env.RULER_SMOKE_SMALL!);
const CAP = Number(process.env.RULER_SMOKE_CAP ?? '5');

const http: CloudHttp = (url, init) => fetch(URL_ + url, { method: init?.method, headers: init?.headers, body: init?.body as never });
const user = crypto.randomUUID();
const client = createCloudClient({ http, root: '/api/v1', token: async () => fakeToken(user), lang: () => 'en' });
const kvData = new Map<string, string>();
const kv: Kv = { get: (k) => kvData.get(k) ?? null, set: (k, v) => void kvData.set(k, v), del: (k) => void kvData.delete(k) };
const shell = createShellStore({ client, kv, uuid: () => crypto.randomUUID(), sleep: (ms) => new Promise((r) => setTimeout(r, ms)), pollMs: 200 });
const st = () => shell.getState();

describe('app shell smoke (local cloud engine, synthetic kitchen)', () => {
  it('health: maps and render switched on (fake providers)', async () => {
    const h = await client.health();
    expect(h.auto_map.available).toBe(true);
    expect(h.render.available).toBe(true);
  });

  it('D-149: the daily quota from /me; at 5 left the notice shows once, then not after it is acknowledged', async () => {
    await st().loadLimits();
    expect(st().userId).toBe(user);
    expect(st().limits?.maps_left_today).toBe(CAP);                     // smoke cap = 5: the notice is due at once
    expect(st().limitWarn).toMatchObject({ left: CAP });
    st().ackLimitWarning();
    await st().loadLimits();
    expect(st().limitWarn).toBeNull();
  });

  it('new job, photos, the small-photo rule', async () => {
    const p = await st().createProject('Synthetic kitchen');
    expect(p?.project_id).toBeTruthy();
    for (let i = 0; i < 6; i++) expect(await st().upload(PHOTO, 'image/jpeg', { homeownerConsent: true, allowSmall: false, longSide: 1800 })).toBe(true);
    // D-133: without the homeowner's agreement the engine refuses the upload, with its reason; the optional D-156
    // quality tick is no substitute
    expect(await st().upload(PHOTO, 'image/jpeg', { homeownerConsent: false, allowSmall: false, longSide: 1800 })).toBe(false);
    expect(st().refusal?.reason).toBe('CONSENT_REQUIRED');
    expect(reasonText(st().refusal!, new Date()).key).toBe('reason.CONSENT_REQUIRED');
    // D-156: photo use is unticked on a new job (opt-in); the tick is stored on the job by the engine, per job
    expect(st().project?.training_consent).toBe(false);
    expect(await st().setTrainingConsent(true)).toBe(true);
    await st().openProject(p!.project_id);
    expect(st().project?.training_consent).toBe(true);
    expect(await st().setTrainingConsent(false)).toBe(true);           // un-tick (withdraw)
    await st().openProject(p!.project_id);
    expect(st().project?.training_consent).toBe(false);
    // under 1600 px: refused, then accepted with "use it anyway"
    expect(await st().upload(SMALL, 'image/jpeg', { homeownerConsent: true, allowSmall: false, longSide: 1000 })).toBe(false);
    expect(st().refusal).toMatchObject({ reason: 'PHOTO_TOO_SMALL' });
    expect(reasonText(st().refusal!, new Date(), st().refusal!.extra).key).toBe('reason.PHOTO_TOO_SMALL');
    expect(await st().upload(SMALL, 'image/jpeg', { homeownerConsent: true, allowSmall: true, longSide: 1000 })).toBe(true);
    expect(await st().upload(PHOTO, 'image/jpeg', { homeownerConsent: true, allowSmall: false, longSide: 1800 })).toBe(true);
    expect(st().project?.photos).toHaveLength(8);
    expect(await st().upload(PHOTO, 'image/jpeg', { homeownerConsent: true, allowSmall: false, longSide: 1800 })).toBe(false);
    expect(st().refusal).toMatchObject({ reason: 'PHOTO_LIMIT' });
    await st().loadProjects();
    expect(st().projects?.[0]?.project_id).toBe(p!.project_id);
    expect(st().photoCounts[p!.project_id]).toBe(8);          // known from this session: no extra read needed
  });

  let unmapped = '';
  it('daily limit: a started job finishes past it (D-151, up to 8 photos, told once); a new job is refused with reason and reset', async () => {
    const job = st().project!.project_id;
    await st().openProject(job);
    await st().startMaps();
    const mapped = Object.values(st().maps).filter((v) => v != null).length;
    expect(mapped).toBe(8);                                              // CAP (5) within the limit + 3 past it
    expect(st().refusal).toBeNull();
    expect(st().overLimit).toMatchObject({ job });
    st().ackOverLimit();
    expect(st().overLimit).toBeNull();
    // a NEW job waits for the next day: the USER_DAILY hard stop, with its reset time
    const fresh = createShellStore({ client, kv, uuid: () => crypto.randomUUID(), sleep: (ms) => new Promise((r) => setTimeout(r, ms)), pollMs: 200 });
    const p2 = await fresh.getState().createProject('Synthetic kitchen 2');
    expect(await fresh.getState().upload(PHOTO, 'image/jpeg', { homeownerConsent: true, allowSmall: false, longSide: 1800 })).toBe(true);
    await fresh.getState().openProject(p2!.project_id);
    await fresh.getState().startMaps();
    unmapped = fresh.getState().project!.photos[0]!.photo_id;
    expect(fresh.getState().overLimit).toBeNull();
    const r = fresh.getState().refusal!;
    expect(r).toMatchObject({ at: 'map', reason: 'USER_DAILY', params: { limit: CAP } });
    expect(r.resetsAt).toBeTruthy();
    const txt = reasonText(r, new Date());
    expect(txt.key).toBe('reason.USER_DAILY');
    expect(Number(txt.params.hours) * 60 + Number(txt.params.minutes)).toBeLessThanOrEqual(24 * 60);
    // asking again for the same photos re-uses their request ids: no new job, no new charge
    const before = new Map(kvData);
    await fresh.getState().startMaps();
    await st().startMaps();
    expect(new Map(kvData)).toEqual(before);
  });

  it('a map opens in the editor store, is edited and saved as a new version', async () => {
    const photo = Object.entries(st().maps).find(([, v]) => v != null)![0];
    const api = createCloudEditorApi({ client, photoUrl: () => '', feedback: async () => {} });
    api.photos.push(photo);
    const ed = createEditorStore(api, () => Date.now(), { preciseFor: () => false });
    await ed.getState().loadKitchens();
    await ed.getState().open(photo, 'agent');
    const fronts = ed.getState().map!.fronts.length;
    expect(fronts).toBeGreaterThanOrEqual(4);
    const v0 = api.version(photo)!;
    ed.getState().selectFront(ed.getState().map!.fronts[0]!.id);
    ed.getState().split('v');
    for (let i = 0; i < 50 && ed.getState().saveState !== 'saved'; i++) await new Promise((r) => setTimeout(r, 100));
    for (let i = 0; i < 50 && api.version(photo) === v0; i++) await new Promise((r) => setTimeout(r, 100));
    expect(ed.getState().saveState).toBe('saved');
    expect(api.version(photo)).toBe(v0 + 1);
    const mv = await client.getMap(photo);
    expect((mv!.map as { fronts: unknown[] }).fronts).toHaveLength(fronts + 1);
  });

  it('a photo without an automatic map opens empty, to mark by hand', async () => {
    const photo = unmapped;                                              // the new job's photo (refused today)
    const api = createCloudEditorApi({ client, photoUrl: () => '', feedback: async () => {} });
    api.photos.push(photo);
    const ed = createEditorStore(api, () => Date.now(), { preciseFor: () => false });
    await ed.getState().loadKitchens();
    await ed.getState().open(photo, 'agent');
    expect(ed.getState().map).toMatchObject({ lines: {}, fronts: [] });
  });

  it('colour preview: render job done, image is a JPEG', async () => {
    const photo = Object.entries(st().maps).find(([, v]) => v != null)![0];
    await st().preview(photo, '#2F3E4E');
    const pv = st().previews[photo]!;
    expect(pv.error).toBeNull();
    expect(pv.job?.status).toBe('done');
    const r = await fetch(URL_ + client.jobImagePath(pv.job!.job_id), { headers: await client.authHeaders() });
    expect(r.status).toBe(200);
    const b = new Uint8Array(await r.arrayBuffer());
    expect([b[0], b[1]]).toEqual([0xff, 0xd8]);
  });

  it('colour preview: two fast taps make one render job (same request id)', async () => {
    const photo = Object.entries(st().maps).find(([, v]) => v != null)![0];
    await Promise.all([st().preview(photo, '#4F7A6A'), st().preview(photo, '#4F7A6A')]);
    const pv = st().previews[photo]!;
    expect(pv.error).toBeNull();
    expect(pv.job?.status).toBe('done');
    // the engine knows that id as exactly one job: sending it again returns the same job, not a new render
    const again = await client.render(photo, pv.job!.request_id, '#4F7A6A');
    expect(again.job_id).toBe(pv.job!.job_id);
  });

  it('another user sees none of it', async () => {
    const other = createCloudClient({ http, root: '/api/v1', token: async () => fakeToken(crypto.randomUUID()), lang: () => 'en' });
    expect(await other.projects()).toEqual([]);
    await expect(other.project(st().project!.project_id)).rejects.toMatchObject({ reason: 'NOT_FOUND' });
  });
});
