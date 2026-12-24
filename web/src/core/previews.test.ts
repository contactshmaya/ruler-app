// T-041b: a finished preview shows after a reload and on another device (the engine's latest_render seeds the store).
import { describe, expect, it } from 'vitest';
import type { CloudClient, Job, LatestRender, Photo, Project } from './cloud';
import { previewFitHeight, previewPhase, renderJobOf, seedPreview, seedPreviews, shownPreviewJob } from './previews';
import { createShellStore, type Kv } from './shellStore';

const lr = (job_id: string, finished_at: string, color = '#4F7A6A'): LatestRender => ({ job_id, color, finished_at, map_version: 1 });
const done = (job_id: string, finished_at: string): Job =>
  ({ job_id, kind: 'render', status: 'done', request_id: 'r', photo_id: 'p1', attempts: 1, created_at: finished_at, finished_at });
const T1 = '2026-12-22T10:00:00+00:00';
const T2 = '2026-12-22T11:00:00+00:00';

describe('preview rules', () => {
  it('nothing in memory: the engine\'s latest one, as a done render job', () => {
    const s = seedPreview(undefined, 'p1', lr('j1', T1, '#2F3E4E'));
    expect(s).toEqual({ color: '#2F3E4E', job: renderJobOf('p1', lr('j1', T1, '#2F3E4E')), error: null });
    expect(s?.job).toMatchObject({ job_id: 'j1', kind: 'render', status: 'done', photo_id: 'p1', result: { color: '#2F3E4E', map_version: 1 } });
  });

  it('no latest render: nothing changes', () => {
    expect(seedPreview(undefined, 'p1', null)).toBeUndefined();
    expect(seedPreview(undefined, 'p1', undefined)).toBeUndefined();
    const cur = { color: '#4F7A6A', job: done('j0', T1), error: null };
    expect(seedPreview(cur, 'p1', null)).toBe(cur);
  });

  it('a newer one in memory, or one on its way, or a refusal is kept', () => {
    const mine = { color: '#4F7A6A', job: done('j2', T2), error: null };
    expect(seedPreview(mine, 'p1', lr('j1', T1))).toBe(mine);
    const asked = { color: '#4F7A6A', job: null, error: null };
    expect(seedPreview(asked, 'p1', lr('j1', T1))).toBe(asked);
    const running = { color: '#4F7A6A', job: { ...done('j3', T2), status: 'running' as const, finished_at: null }, error: null };
    expect(seedPreview(running, 'p1', lr('j1', T1))).toBe(running);
    const refused = { color: '#4F7A6A', job: null, error: { reason: 'RENDER_OFF' } };
    expect(seedPreview(refused, 'p1', lr('j1', T1))).toBe(refused);
  });

  it('the engine has a newer one (another device): it replaces the older one in memory', () => {
    const old = { color: '#4F7A6A', job: done('j1', T1), error: null };
    expect(seedPreview(old, 'p1', lr('j2', T2, '#2F3E4E'))?.job?.job_id).toBe('j2');
    expect(seedPreview(old, 'p1', lr('j2', T2, '#2F3E4E'))?.color).toBe('#2F3E4E');
  });

  it('seedPreviews: only photos with a latest render; same object when nothing changes', () => {
    const photos: Photo[] = [
      { photo_id: 'p1', project_id: 'j', width: 1, height: 1, small_override: false, created_at: '', latest_render: lr('j1', T1) },
      { photo_id: 'p2', project_id: 'j', width: 1, height: 1, small_override: false, created_at: '', latest_render: null },
      { photo_id: 'p3', project_id: 'j', width: 1, height: 1, small_override: false, created_at: '' },
    ];
    const out = seedPreviews({}, photos);
    expect(Object.keys(out)).toEqual(['p1']);
    expect(seedPreviews(out, photos)).toBe(out);
  });

  it('shownPreviewJob: the newer of memory and engine; null when neither', () => {
    expect(shownPreviewJob(undefined, null)).toBeNull();
    expect(shownPreviewJob(undefined, lr('j1', T1))).toBe('j1');
    expect(shownPreviewJob({ color: '', job: done('j2', T2), error: null }, lr('j1', T1))).toBe('j2');
    expect(shownPreviewJob({ color: '', job: done('j1', T1), error: null }, lr('j2', T2))).toBe('j2');
    expect(shownPreviewJob({ color: '', job: done('j2', T2), error: null }, null)).toBe('j2');
    // a new preview on its way: the last finished one stays shown on the customer's page
    expect(shownPreviewJob({ color: '', job: null, error: null }, lr('j1', T1))).toBe('j1');
  });
});

describe('shell store: previews after a reload (a fresh store)', () => {
  function engine() {
    // the engine's side: the photo's newest finished render, as GET /projects/{id} returns it
    let latest: LatestRender | null = null;
    const photo = (): Photo => ({ photo_id: 'p1', project_id: 'j1', width: 1800, height: 1200, small_override: false, created_at: '', latest_render: latest });
    const project = (): Project => ({ project_id: 'j1', job_number: 1, title: '', training_consent: false, created_at: '', photos: [photo()] });
    let n = 0;
    const client = {
      project: async () => project(),
      getMap: async (id: string) => ({ photo_id: id, version: 1, source: 'auto', saved_at: '' }),
      render: async (id: string, rid: string) => ({ ...done(`job${++n}`, ''), status: 'queued' as const, photo_id: id, request_id: rid, finished_at: null }),
      job: async (jid: string) => { const j = { ...done(jid, T2), photo_id: 'p1' }; latest = lr(jid, T2); return j; },
    } as unknown as CloudClient;
    return Object.assign(client, { setLatest: (x: LatestRender | null) => { latest = x; } });
  }
  const kv = (): Kv => { const m = new Map<string, string>(); return { get: (k) => m.get(k) ?? null, set: (k, v) => void m.set(k, v), del: (k) => void m.delete(k) }; };
  const store = (client: CloudClient) => createShellStore({ client, kv: kv(), uuid: () => 'u', sleep: async () => {}, pollMs: 0 });

  it('render, reload: the preview is still there (same device and another one)', async () => {
    const client = engine();
    const first = store(client);
    await first.getState().openProject('j1');
    expect(first.getState().previews.p1).toBeUndefined();                 // nothing made yet
    await first.getState().preview('p1', '#4F7A6A');
    const made = first.getState().previews.p1?.job;
    expect(made?.status).toBe('done');

    const again = store(client);                                         // a reload or another device: empty memory
    expect(again.getState().previews.p1).toBeUndefined();
    await again.getState().openProject('j1');
    expect(again.getState().previews.p1?.job).toMatchObject({ job_id: made!.job_id, status: 'done' });
    expect(again.getState().previews.p1?.error).toBeNull();
  });

  it('opening the job again keeps a newer preview made in this session', async () => {
    const client = engine();
    client.setLatest(lr('old', T1));
    const s = store(client);
    await s.getState().openProject('j1');
    expect(s.getState().previews.p1?.job?.job_id).toBe('old');
    s.setState({ previews: { p1: { color: '#2F3E4E', job: { ...done('mine', T2), photo_id: 'p1' }, error: null } } });
    await s.getState().openProject('j1');
    expect(s.getState().previews.p1?.job?.job_id).toBe('mine');
  });
});

describe('T-053 the preview button waits for the picture', () => {
  const base = { running: false, status: null, shownJob: null, imageUrl: null, imageFailed: false, loadedUrl: null } as const;
  it('asked or queued → queued; running on the server → painting', () => {
    expect(previewPhase({ ...base, running: true })).toBe('queued');
    expect(previewPhase({ ...base, running: true, status: 'queued' })).toBe('queued');
    expect(previewPhase({ ...base, running: true, status: 'running' })).toBe('painting');
  });
  it('the job is done but its picture is still downloading or decoding → loading (the button stays busy)', () => {
    expect(previewPhase({ ...base, status: 'done', shownJob: 'j1' })).toBe('loading');
    expect(previewPhase({ ...base, status: 'done', shownJob: 'j1', imageUrl: 'blob:new' })).toBe('loading');
    expect(previewPhase({ ...base, status: 'done', shownJob: 'j1', imageUrl: 'blob:new', loadedUrl: 'blob:old' })).toBe('loading');
  });
  it('the new picture has loaded → idle; a failed download or no preview → idle (never stuck)', () => {
    expect(previewPhase({ ...base, status: 'done', shownJob: 'j1', imageUrl: 'blob:new', loadedUrl: 'blob:new' })).toBe('idle');
    expect(previewPhase({ ...base, status: 'done', shownJob: 'j1', imageFailed: true })).toBe('idle');
    expect(previewPhase(base)).toBe('idle');
    expect(previewPhase({ ...base, status: 'failed' })).toBe('idle');
  });
});

describe('T-067 the preview picture on a sideways phone', () => {
  it('takes the room between the bars and the screen bottom, less its own bands and the gap; whole px, capped', () => {
    // e.g. 740 × 360: bars + content padding 112.5 px above the stage, a 60 px label band, 8 px kept under it
    expect(previewFitHeight({ view: 360, top: 112.5, padTop: 60, padBottom: 0, gap: 8 })).toBe(179);
    expect(previewFitHeight({ view: 375, top: 112, padTop: 60, padBottom: 0, gap: 8 })).toBe(195);
    for (const o of [{ view: 360, top: 112.5 }, { view: 390, top: 113.2 }, { view: 375, top: 100 }]) {
      const h = previewFitHeight({ ...o, padTop: 60, padBottom: 0, gap: 8 });
      expect(o.top + 60 + h + 8).toBeLessThanOrEqual(o.view);   // the whole stage and the gap fit on the screen
    }
    expect(previewFitHeight({ view: 2000, top: 100, padTop: 60, padBottom: 60, gap: 8 })).toBe(640);
    expect(previewFitHeight({ view: 300, top: 250, padTop: 60, padBottom: 0, gap: 8 })).toBe(120);   // too little room: the floor, the page scrolls
  });
});
