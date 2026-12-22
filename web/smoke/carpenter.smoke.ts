// T-031: one carpenter's day, end to end, on the local invite-only engine (scripts/smoke.mjs starts it: INVITES=list,
// fake login, fake map + render providers, in-memory data, $0, synthetic kitchen only). Drives the same core stores
// and clients the screens use (no browser runner is installed; see the T-031 card for the proposed one):
//  1 login → job list   2 new job → photo → map (and a hand map)   3 move a line, save, reload keeps it
//  4 colour render      5 customer PDF   7 NOT_INVITED and UPLOAD_NOT_ALLOWED refusals
//  8 daily limit 5: the 6th map is refused with USER_DAILY and its reset time   6 delete account → all gone, login
// The steps run in order in one file (one login, like a real day).
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';
import { accountDeviceKeys, deleteAccount } from '../src/core/account';
import { fakeToken } from '../src/core/auth';
import { createCloudClient, EngineError, type CloudHttp } from '../src/core/cloud';
import { createCloudEditorApi } from '../src/core/cloudEditor';
import { startDrag } from '../src/core/drag';
import { normal } from '../src/core/geom';
import { loginEnd, reasonText, stopsUploads } from '../src/core/shell';
import { createShellStore, type Kv } from '../src/core/shellStore';
import { createEditorStore } from '../src/core/store';
import { MAP_CONSENT_VERSION } from '../src/core/shell';

const URL_ = process.env.RULER_SMOKE_INVITE_URL!;
const CARPENTER = process.env.RULER_SMOKE_CARPENTER!;      // invited, may upload photos
const NO_UPLOAD = process.env.RULER_SMOKE_NO_UPLOAD!;      // invited, no photo-upload flag (D-196)
const PHOTO = readFileSync(process.env.RULER_SMOKE_PHOTO!);
const CAP = Number(process.env.RULER_SMOKE_CAP ?? '5');

const msgDir = join(dirname(fileURLToPath(import.meta.url)), '..', 'messages');
const MESSAGES = { he: JSON.parse(readFileSync(join(msgDir, 'he.json'), 'utf8')), en: JSON.parse(readFileSync(join(msgDir, 'en.json'), 'utf8')) };
/** The text of a message key in one language (dotted path), or undefined. */
const text = (lang: 'he' | 'en', key: string): unknown => key.split('.').reduce<unknown>((o, k) => (o && typeof o === 'object' ? (o as Record<string, unknown>)[k] : undefined), MESSAGES[lang]);
const hasText = (key: string) => (['he', 'en'] as const).every((l) => typeof text(l, key) === 'string' && (text(l, key) as string).length > 0);

// every request this file sends, per login: method + path + status (ids and timings only, never bodies)
const sent: { user: string; method: string; path: string; status: number }[] = [];
const httpFor = (user: string): CloudHttp => async (url, init) => {
  const r = await fetch(URL_ + url, { method: init?.method, headers: init?.headers, body: init?.body as never });
  sent.push({ user, method: init?.method ?? 'GET', path: url, status: r.status });
  return r;
};
const clientFor = (user: string) => createCloudClient({ http: httpFor(user), root: '/api/v1', token: async () => fakeToken(user), lang: () => 'he' });
const kvData = new Map<string, string>();
const kv: Kv = { get: (k) => kvData.get(k) ?? null, set: (k, v) => void kvData.set(k, v), del: (k) => void kvData.delete(k) };
const shellFor = (client: ReturnType<typeof clientFor>) =>
  createShellStore({ client, kv, uuid: () => crypto.randomUUID(), sleep: (ms) => new Promise((r) => setTimeout(r, ms)), pollMs: 200 });
const waitFor = async (ok: () => boolean, ms = 5000) => { for (let i = 0; i < ms / 50 && !ok(); i++) await new Promise((r) => setTimeout(r, 50)); };

const client = clientFor(CARPENTER);
const shell = shellFor(client);
const st = () => shell.getState();
const editorFor = (photo: string) => {
  const api = createCloudEditorApi({ client, photoUrl: () => '', feedback: async () => {} });
  api.photos.push(photo);
  return { api, ed: createEditorStore(api, () => Date.now(), { preciseFor: () => false }) };
};

let firstJob = '';
let firstPhoto = '';
const jobs: string[] = [];
const photos: string[] = [];
let noUploadJob = '';          // the other invited login's job: it must outlive the carpenter's account delete

describe('T-031 carpenter end to end (invite-only local engine, synthetic kitchen, $0)', () => {
  it('the engine runs as the pilot: invite only, maps and render on (fake providers)', async () => {
    expect(URL_ && CARPENTER && NO_UPLOAD).toBeTruthy();
    const h = await client.health();
    expect(h.auto_map.available).toBe(true);
    expect(h.render.available).toBe(true);
  });

  it('1. login (fake) → the account is read → an empty job list, no refusal', async () => {
    await st().loadLimits();
    expect(st().account).toBe('ready');
    expect(st().userId).toBe(CARPENTER);
    expect(st().limits).toMatchObject({ maps_left_today: CAP, maps_per_day: CAP });
    expect(Date.parse(st().limits!.maps_reset_at)).toBeGreaterThan(Date.now());
    await st().loadProjects();
    expect(st().refusal).toBeNull();
    expect(st().projects).toEqual([]);
  });

  it('2. new job → a synthetic photo → its automatic map appears; the job is in the list', async () => {
    const p = await st().createProject('Synthetic kitchen 1');
    firstJob = p!.project_id;
    expect(await st().upload(PHOTO, 'image/jpeg', { allowSmall: false, longSide: 1800 })).toBe(true);
    firstPhoto = st().project!.photos[0]!.photo_id;
    await st().openProject(firstJob);
    await st().consentToMaps(MAP_CONSENT_VERSION);
    expect(st().refusal).toBeNull();
    expect(st().jobs[firstPhoto]?.status).toBe('done');
    expect(st().maps[firstPhoto]).toBe(1);
    expect(st().limits?.maps_left_today).toBe(CAP - 1);
    const mv = await client.getMap(firstPhoto);
    expect((mv!.map as { fronts: unknown[] }).fronts.length).toBeGreaterThanOrEqual(4);
    await st().loadProjects();
    expect(st().projects!.map((x) => x.project_id)).toEqual([firstJob]);
    expect(st().photoCounts[firstJob]).toBe(1);
    jobs.push(firstJob); photos.push(firstPhoto);
  });

  it('3. map edit: drag a line, it is saved as a new version, and a reload shows it where it was left', async () => {
    const { api, ed } = editorFor(firstPhoto);
    await ed.getState().loadKitchens();
    await ed.getState().open(firstPhoto, 'agent');
    ed.getState().set({ snapOn: false });                     // the finger's position, not the photo snap
    const map = ed.getState().map!;
    const name = map.fronts[0]!.sides[0]!;
    const before = map.lines[name]!;
    const d = startDrag(map, name, 0.5, ed.getState().rowMode, 'shift')!;
    expect(d).not.toBeNull();
    const n = normal(before);
    const v0 = api.version(firstPhoto)!;
    await ed.getState().finishDrag(d, [n[0] * 12, n[1] * 12]);  // 12 px across the line
    const after = ed.getState().map!.lines[name]!;
    expect(after).not.toEqual(before);
    const moved = Math.hypot(after[0][0] - before[0][0], after[0][1] - before[0][1]);
    expect(moved).toBeGreaterThan(10);
    await waitFor(() => ed.getState().saveState === 'saved' && api.version(firstPhoto) !== v0);
    expect(ed.getState().saveState).toBe('saved');
    expect(api.version(firstPhoto)).toBe(v0 + 1);
    // reload: a fresh editor (as after closing the app) opens the saved map with the moved line
    const again = editorFor(firstPhoto);
    await again.ed.getState().loadKitchens();
    await again.ed.getState().open(firstPhoto, 'agent');
    expect(again.ed.getState().map!.lines[name]).toEqual(after);
    expect(again.ed.getState().map!.fronts).toEqual(ed.getState().map!.fronts);
  });

  it('4. colour render of the edited map: the job is done and the image is a JPEG', async () => {
    await st().preview(firstPhoto, '#2F3E4E');
    const pv = st().previews[firstPhoto]!;
    expect(pv.error).toBeNull();
    expect(pv.job?.status).toBe('done');
    const r = await fetch(URL_ + client.jobImagePath(pv.job!.job_id), { headers: await client.authHeaders() });
    expect(r.status).toBe(200);
    const b = new Uint8Array(await r.arrayBuffer());
    expect([b[0], b[1]]).toEqual([0xff, 0xd8]);
  });

  it('5. PDF export: the customer copy (numbered elevation, no mm) of the edited map, he and en', async () => {
    for (const lang of ['he', 'en'] as const) {
      const { path, body } = client.elevationPdf(firstPhoto, lang);
      const r = await fetch(URL_ + path, { method: 'POST', headers: { ...(await client.authHeaders()), 'Content-Type': 'application/json' }, body });
      expect(r.status).toBe(200);
      expect(r.headers.get('content-type')).toContain('application/pdf');
      const b = new Uint8Array(await r.arrayBuffer());
      expect(new TextDecoder().decode(b.slice(0, 5))).toBe('%PDF-');
      expect(b.length).toBeGreaterThan(1000);
    }
    // the order sheet with mm is off on this engine (D-113: the route stays off until the server can check a signed
    // final quote), so even a request that says "signed" with a scale is refused: 501 ELEVATION_MM_OFF, no PDF
    // (T-032, QA T-031 finding 1: one exact status and reason, as test_e2e_carpenter.py)
    const ask = { final_quote_signed: true, scale: { front_id: 'U1', width_mm: 600 }, units: 'mm', measures: {} } as never;
    const { path, body } = client.elevationMmPdf(firstPhoto, 'he', ask);
    const r = await fetch(URL_ + path, { method: 'POST', headers: { ...(await client.authHeaders()), 'Content-Type': 'application/json' }, body });
    expect(r.status).toBe(501);
    expect(r.headers.get('content-type')).not.toContain('application/pdf');
    expect((await r.json()).reason).toBe('ELEVATION_MM_OFF');
  });

  it('7a. NOT_INVITED: a login that is not on the invite list is refused at once and sent back to login, with the reason', async () => {
    const stranger = crypto.randomUUID();
    const sc = clientFor(stranger);
    const s = shellFor(sc);
    await s.getState().loadLimits();
    const r = s.getState().refusal!;
    expect(r).toMatchObject({ at: 'account', reason: 'NOT_INVITED' });
    expect(loginEnd(r.reason)).toEqual({ notice: 'NOT_INVITED' });   // the shell signs out and the login screen says why
    expect(hasText('login.error.NOT_INVITED')).toBe(true);
    expect(hasText(reasonText(r, new Date()).key)).toBe(true);
    // nothing works for that login, and nothing is made for it
    await expect(sc.createProject('x', false)).rejects.toMatchObject({ reason: 'NOT_INVITED', status: 403 });
    await expect(sc.projects()).rejects.toMatchObject({ reason: 'NOT_INVITED', status: 403 });
    expect(sent.filter((x) => x.user === stranger).every((x) => x.status === 403)).toBe(true);
  });

  it('7b. UPLOAD_NOT_ALLOWED: an invited login without the photo flag gets its job, but a photo is refused once, not retried, nothing stored', async () => {
    const c = clientFor(NO_UPLOAD);
    const s = shellFor(c);
    await s.getState().loadLimits();
    expect(s.getState().refusal).toBeNull();
    const p = await s.getState().createProject('Synthetic kitchen (no upload)');
    expect(p).toBeTruthy();
    noUploadJob = p!.project_id;
    const posts = () => sent.filter((x) => x.user === NO_UPLOAD && x.method === 'POST' && x.path.split('?')[0]!.endsWith('/photos'));
    expect(await s.getState().upload(PHOTO, 'image/jpeg', { allowSmall: false, longSide: 1800 })).toBe(false);
    const r = s.getState().refusal!;
    expect(r).toMatchObject({ at: 'upload', reason: 'UPLOAD_NOT_ALLOWED' });
    expect(stopsUploads(r.reason)).toBe(true);                   // the photo batch stops here
    expect(loginEnd(r.reason)).toBeNull();                       // the login stays
    expect(hasText(reasonText(r, new Date()).key)).toBe(true);
    expect(posts().map((x) => x.status)).toEqual([403]);         // one request, no retry
    expect((await c.project(p!.project_id)).photos).toEqual([]);
  });

  it('8. daily limit 5: maps 2–5 on new jobs are made; the 6th map is refused with USER_DAILY and the reset time; that photo opens for a hand map', async () => {
    for (let i = 2; i <= CAP; i++) {
      const p = await st().createProject(`Synthetic kitchen ${i}`);
      expect(await st().upload(PHOTO, 'image/jpeg', { allowSmall: false, longSide: 1800 })).toBe(true);
      const ph = st().project!.photos[0]!.photo_id;
      await st().openProject(p!.project_id);
      await st().consentToMaps(MAP_CONSENT_VERSION);
      expect(st().refusal).toBeNull();
      expect(st().maps[ph]).toBe(1);
      expect(st().limits?.maps_left_today).toBe(CAP - i);
      jobs.push(p!.project_id); photos.push(ph);
    }
    await st().loadLimits();
    expect(st().limits?.maps_left_today).toBe(0);
    const resetAt = st().limits!.maps_reset_at;
    // the 6th map, on a new job
    const p6 = await st().createProject('Synthetic kitchen 6');
    expect(await st().upload(PHOTO, 'image/jpeg', { allowSmall: false, longSide: 1800 })).toBe(true);
    const ph6 = st().project!.photos[0]!.photo_id;
    await st().openProject(p6!.project_id);
    const mapPosts = () => sent.filter((x) => x.user === CARPENTER && x.path.endsWith('/jobs/auto-map'));
    const before = mapPosts().length;
    await st().consentToMaps(MAP_CONSENT_VERSION);
    const r = st().refusal!;
    expect(r).toMatchObject({ at: 'map', photo: ph6, reason: 'USER_DAILY', params: { limit: CAP } });
    expect(mapPosts().slice(before).map((x) => x.status)).toEqual([429]);   // one request, refused, no retry
    expect(st().maps[ph6]).toBeNull();
    expect(st().overLimit).toBeNull();                                      // a new job is not a started one (D-151)
    // the reset time: the same instant /me gives (the account's midnight), in the future, within a day
    expect(Date.parse(r.resetsAt!)).toBe(Date.parse(resetAt));
    const now = new Date();
    expect(Date.parse(r.resetsAt!)).toBeGreaterThan(now.getTime());
    // T-030 item 10: on the account's clock (the engine's default zone, Asia/Jerusalem): the reset is its midnight
    const t = reasonText(r, now, {}, { who: 'IL', tz: 'Asia/Jerusalem', deviceZone: 'Asia/Jerusalem' });
    expect(t.key).toBe('reason.USER_DAILY');
    expect(t.params.time).toBe('00:00');
    expect(hasText(t.key)).toBe(true);
    const mins = Number(t.params.hours) * 60 + Number(t.params.minutes);
    expect(mins).toBeGreaterThanOrEqual(0);
    expect(mins).toBeLessThanOrEqual(24 * 60);
    expect(Math.abs(mins - (Date.parse(resetAt) - now.getTime()) / 60000)).toBeLessThanOrEqual(1);
    // 2 (hand map): the refused photo opens empty in the editor, to mark by hand; a hand-drawn front is saved
    const { api, ed } = editorFor(ph6);
    await ed.getState().loadKitchens();
    await ed.getState().open(ph6, 'agent');
    expect(ed.getState().map).toMatchObject({ lines: {}, fronts: [] });
    ed.getState().add([300, 200], [700, 600]);
    expect(ed.getState().map!.fronts).toHaveLength(1);
    await waitFor(() => ed.getState().saveState === 'saved' && api.version(ph6) !== null);
    expect(api.version(ph6)).toBe(1);
    const saved = await client.getMap(ph6);
    expect((saved!.map as { fronts: unknown[] }).fronts).toHaveLength(1);
    expect((await client.me()).limits.maps_left_today).toBe(0);              // a hand map costs nothing
    jobs.push(p6!.project_id); photos.push(ph6);
  });

  it('6. delete account: the engine deletes everything, then this device, then the login; the old login is refused → back at login', async () => {
    expect(jobs).toHaveLength(CAP + 1);
    kvData.set(`ruler.quote.${CARPENTER}.job.${firstJob}`, '{}');
    let signedOut = false;
    const r = await deleteAccount({
      client,
      clearDevice: async () => { accountDeviceKeys([...kvData.keys()], CARPENTER).forEach((k) => kvData.delete(k)); },
      signOut: async () => { signedOut = true; },
    });
    expect(r).toEqual({ ok: true, deviceCleared: true });
    expect(signedOut).toBe(true);
    expect([...kvData.keys()].filter((k) => k.startsWith('ruler.'))).toEqual([]);
    // the old token is refused everywhere (the account is gone), so the shell ends the login
    await st().loadProjects();
    expect(st().refusal).toMatchObject({ at: 'jobs', reason: 'AUTH_INVALID' });
    expect(loginEnd(st().refusal!.reason)).toEqual({ notice: null });
    for (const ph of photos) {
      const img = await fetch(URL_ + client.photoImagePath(ph), { headers: await client.authHeaders() });
      expect(img.status).toBe(401);
    }
    await expect(client.me()).rejects.toBeInstanceOf(EngineError);
    await expect(client.me()).rejects.toMatchObject({ reason: 'AUTH_INVALID', status: 401 });
    // deleting again is safe (a half-finished delete can be finished)
    await expect(client.deleteMe()).resolves.toBeUndefined();
    await expect(client.me()).rejects.toMatchObject({ reason: 'AUTH_INVALID', status: 401 });
    // T-032 (QA T-031 finding 3): the other invited login is untouched – still invited, its job still there
    const other = clientFor(NO_UPLOAD);
    expect((await other.projects()).map((x) => x.project_id)).toEqual([noUploadJob]);
    expect((await other.me()).user_id).toBe(NO_UPLOAD);
  });

  // T-032 (QA T-031 finding 3): what the Python test checks after a delete, seen from the web side. The invite-only
  // engine refuses the old token (above), so the rows are checked on the open local engine (INVITES=off, the same code
  // path): there the old token still passes the login check, so every read shows what is left of the account.
  it('6b. delete account (open engine): photos, maps, renders and jobs gone; billing kept; other login kept; a second delete is safe', async () => {
    const OPEN = process.env.RULER_SMOKE_URL!;
    const user = crypto.randomUUID(), otherUser = crypto.randomUUID();
    const openFor = (u: string) => createCloudClient({ root: '/api/v1', token: async () => fakeToken(u), lang: () => 'en',
      http: async (url, init) => fetch(OPEN + url, { method: init?.method, headers: init?.headers, body: init?.body as never }) });
    const c = openFor(user);
    const s = createShellStore({ client: c, kv, uuid: () => crypto.randomUUID(), sleep: (ms) => new Promise((r) => setTimeout(r, ms)), pollMs: 200 });
    const st6 = () => s.getState();
    await st6().loadLimits();
    const p = await st6().createProject('Synthetic kitchen (delete)');
    expect(await st6().upload(PHOTO, 'image/jpeg', { allowSmall: false, longSide: 1800 })).toBe(true);
    const ph = st6().project!.photos[0]!.photo_id;
    await st6().openProject(p!.project_id);
    await st6().consentToMaps(MAP_CONSENT_VERSION);
    expect(st6().maps[ph]).toBe(1);
    await st6().preview(ph, '#2F3E4E');
    const render = st6().previews[ph]!.job!;
    expect(render.status).toBe('done');
    const get = async (path: string) => (await fetch(OPEN + path, { headers: await c.authHeaders() })).status;
    expect([await get(c.photoImagePath(ph)), await get(c.jobImagePath(render.job_id))]).toEqual([200, 200]);
    const otherJob = (await openFor(otherUser).createProject('Synthetic kitchen (other login)', false)).project_id;
    kvData.set(`ruler.quote.${user}.job.${p!.project_id}`, '{}');

    const r = await deleteAccount({
      client: c,
      clearDevice: async () => { accountDeviceKeys([...kvData.keys()], user).forEach((k) => kvData.delete(k)); },
      signOut: async () => {},
    });
    expect(r).toEqual({ ok: true, deviceCleared: true });
    expect([...kvData.keys()].filter((k) => k.includes(user))).toEqual([]);
    const gone = async () => {
      expect(await c.projects()).toEqual([]);                                             // jobs
      await expect(c.project(p!.project_id)).rejects.toMatchObject({ reason: 'NOT_FOUND', status: 404 });
      expect(await get(c.photoImagePath(ph))).toBe(404);                                    // photo file + row
      expect(await c.getMap(ph)).toBeNull();                                                // maps
      expect(await get(c.jobImagePath(render.job_id))).toBe(404);                           // render file + job row
    };
    await gone();
    // billing records stay (no user data): today's map still counts against the daily cap
    expect((await c.me()).limits.maps_left_today).toBe(CAP - 1);
    // the other login is untouched
    expect((await openFor(otherUser).projects()).map((x) => x.project_id)).toEqual([otherJob]);
    // a second delete (a retry after a half-finished one) is safe and leaves nothing behind
    await expect(c.deleteMe()).resolves.toBeUndefined();
    await gone();
  });
});
