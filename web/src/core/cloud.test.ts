import { describe, expect, it } from 'vitest';
import { createCloudClient, EngineError, type CloudHttp, type CloudHttpInit } from './cloud';
import { createCloudEditorApi, EMPTY_MAP } from './cloudEditor';
import { createEditorStore } from './store';

type Call = { url: string; init?: CloudHttpInit };
const res = (status: number, body: unknown) => ({ ok: status < 400, status, json: async () => body });

function fake(reply: (c: Call) => { status: number; body: unknown } | 'down') {
  const calls: Call[] = [];
  const http: CloudHttp = async (url, init) => {
    const c = { url, init };
    calls.push(c);
    const r = reply(c);
    if (r === 'down') throw new Error('network');
    return res(r.status, r.body);
  };
  return { http, calls };
}

const USER = '0b0c7a52-9e0b-4d4e-8f4a-2f0e3f0a1c11';
const client = (http: CloudHttp, token: string | null = `fake:${USER}`) =>
  createCloudClient({ http, root: '/cloud/api/v1', token: async () => token, lang: () => 'he' });

describe('cloud client', () => {
  it('sends the login token and language; health needs no login', async () => {
    const f = fake(() => ({ status: 200, body: [] }));
    await client(f.http).projects();
    expect(f.calls[0]!.url).toBe('/cloud/api/v1/projects');
    expect(f.calls[0]!.init?.headers).toMatchObject({ Authorization: `Bearer fake:${USER}`, 'Accept-Language': 'he' });
    await client(f.http, null).health();
    expect(f.calls[1]!.init?.headers?.Authorization).toBeUndefined();
  });

  it('no token: AUTH_REQUIRED without a request', async () => {
    const f = fake(() => ({ status: 200, body: [] }));
    await expect(client(f.http, null).projects()).rejects.toMatchObject({ reason: 'AUTH_REQUIRED', status: 401 });
    expect(f.calls).toHaveLength(0);
  });

  it('a refusal keeps reason, reset time and public numbers', async () => {
    const f = fake(() => ({ status: 429, body: { reason: 'USER_DAILY', message: 'x', resets_at: '2026-12-16T22:00:00+00:00', params: { limit: 20 } } }));
    const e = await client(f.http).autoMap('p1', 'r1', '2026-12-22').catch((x: unknown) => x);
    expect(e).toBeInstanceOf(EngineError);
    expect(e).toMatchObject({ reason: 'USER_DAILY', status: 429, resetsAt: '2026-12-16T22:00:00+00:00', params: { limit: 20 } });
  });

  it('network failure and a bare 5xx are ENGINE_DOWN', async () => {
    await expect(client(fake(() => 'down').http).projects()).rejects.toMatchObject({ reason: 'ENGINE_DOWN', status: 0 });
    await expect(client(fake(() => ({ status: 502, body: null })).http).projects()).rejects.toMatchObject({ reason: 'ENGINE_DOWN' });
  });

  it('photo-use tick: PATCH on the job, create sends the flag (D-156)', async () => {
    const f = fake(() => ({ status: 200, body: { project_id: 'j1', training_consent: true } }));
    await client(f.http).setTrainingConsent('j1', true);
    expect(f.calls[0]!.url).toBe('/cloud/api/v1/projects/j1');
    expect(f.calls[0]!.init).toMatchObject({ method: 'PATCH', body: JSON.stringify({ training_consent: true }) });
    await client(f.http).createProject('K', false);
    expect(f.calls[1]!.init).toMatchObject({ method: 'POST', body: JSON.stringify({ title: 'K', training_consent: false }) });
  });

  it('upload: raw body, request id and "use it anyway" in the query (no homeowner flag, D-156)', async () => {
    const f = fake(() => ({ status: 201, body: { photo_id: 'p1' } }));
    const bytes = new Uint8Array([1, 2, 3]);
    await client(f.http).uploadPhoto('j1', bytes, 'image/jpeg', { requestId: 'r-1', allowSmall: false });
    expect(f.calls[0]!.url).toBe('/cloud/api/v1/projects/j1/photos?request_id=r-1&allow_small=false');
    expect(f.calls[0]!.init).toMatchObject({ method: 'POST', body: bytes, headers: { 'Content-Type': 'image/jpeg' } });
  });

  it('no map yet = null; other errors still throw', async () => {
    expect(await client(fake(() => ({ status: 404, body: { reason: 'NOT_FOUND' } })).http).getMap('p1')).toBeNull();
    await expect(client(fake(() => ({ status: 503, body: { reason: 'ENGINE_DOWN' } })).http).getMap('p1')).rejects.toMatchObject({ reason: 'ENGINE_DOWN' });
  });
});

describe('the editor on a cloud photo', () => {
  const MAP = {
    lines: { T: [[0, 0], [100, 0]], B: [[0, 50], [100, 50]], L: [[0, 0], [0, 50]], R: [[100, 0], [100, 50]] },
    fronts: [{ id: 'F1', kind: 'door', sides: ['T', 'R', 'B', 'L'] }],
  };

  it('no map yet: an empty map to mark by hand', async () => {
    const api = createCloudEditorApi({ client: client(fake(() => ({ status: 404, body: { reason: 'NOT_FOUND' } })).http), photoUrl: () => 'blob:x', feedback: async () => {} });
    expect(await api.getMap('p1', 'agent', false)).toEqual(EMPTY_MAP);
    expect(api.version('p1')).toBeNull();
  });

  it('opens, edits and saves with the version it started from', async () => {
    const puts: unknown[] = [];
    let version = 3;
    const f = fake((c) => {
      if (c.init?.method === 'PUT') { puts.push(JSON.parse(c.init.body as string)); return { status: 200, body: { photo_id: 'p1', version: ++version, source: 'edit', saved_at: '' } }; }
      return { status: 200, body: { photo_id: 'p1', version, source: 'auto', saved_at: '', map: MAP } };
    });
    const api = createCloudEditorApi({ client: client(f.http), photoUrl: () => 'blob:x', feedback: async () => {} });
    api.photos.push('p1');
    const store = createEditorStore(api, () => 0, { preciseFor: () => false });
    await store.getState().loadKitchens();
    await store.getState().open('p1', 'agent');
    expect(store.getState().map?.fronts.map((x) => x.id)).toEqual(['F1']);
    store.getState().selectFront('F1');
    store.getState().split('v');
    await new Promise((r) => setTimeout(r, 0));
    await new Promise((r) => setTimeout(r, 0));
    expect(puts).toHaveLength(1);
    expect(puts[0]).toMatchObject({ base_version: 3 });
    expect(puts[0]).not.toHaveProperty('openings_signed');              // the map editor never opens the D-159 gate
    expect((puts[0] as { map: { fronts: unknown[] } }).map.fronts).toHaveLength(2);
    expect(api.version('p1')).toBe(4);
    expect(store.getState().saveState).toBe('saved');
  });

  it('D-159: saves say "signed" exactly while the core openings gate is open (the engine checks the same)', async () => {
    const puts: Record<string, unknown>[] = [];
    let signed = false;
    const f = fake((c) => {
      if (c.init?.method === 'PUT') { puts.push(JSON.parse(c.init.body as string)); return { status: 200, body: { photo_id: 'p1', version: 2, source: 'edit', saved_at: '' } }; }
      return { status: 200, body: { photo_id: 'p1', version: 1, source: 'auto', saved_at: '', map: MAP } };
    });
    const api = createCloudEditorApi({ client: client(f.http), photoUrl: () => '', feedback: async () => {}, openingsSigned: () => signed });
    await api.saveMap('p1', 'agent', MAP as never);
    signed = true;
    await api.saveMap('p1', 'agent', MAP as never);
    expect(puts.map((p) => p.openings_signed)).toEqual([undefined, true]);
  });

  it('snap without an engine route leaves the line where the finger left it', async () => {
    const api = createCloudEditorApi({ client: client(fake(() => ({ status: 200, body: {} })).http), photoUrl: () => '', feedback: async () => {} });
    const r = await api.snap('p1', MAP as never, ['T', 'nope'], 8);
    expect(Object.keys(r.lines)).toEqual(['T']);
    expect(r.lines.T!.action).toBeNull();
  });
});
