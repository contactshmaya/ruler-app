// T-025 (D-181 item 3): delete a photo / a job and close a job – the engine routes, the shell store, and the device
// copies (request ids, notice ack, quote, editor stores). No DOM.
import { describe, expect, it } from 'vitest';
import he from '../../messages/he.json';
import en from '../../messages/en.json';
import { createCloudClient, EngineError, type CloudClient, type CloudHttp, type CloudHttpInit, type Photo, type Project } from './cloud';
import { createEditorRegistry } from './editorRegistry';
import { createQuoteStore, type QuoteBackend } from './quoteStore';
import { jobsOpenFirst, overLimitAckKey } from './shell';
import { createShellStore, photoDeviceKeys, requestKey, type Kv } from './shellStore';
import type { Api, MapSource } from './api';
import type { MapSpec } from './schema';
import { createEditorStore } from './store';

const photo = (id: string): Photo => ({ photo_id: id, project_id: 'j1', width: 1800, height: 1200, small_override: false, created_at: '2026-12-19T00:00:00Z' });

describe('cloud client routes (T-025)', () => {
  const calls: { url: string; init?: CloudHttpInit }[] = [];
  const http: CloudHttp = async (url, init) => { calls.push({ url, init }); return { ok: true, status: url.includes('/photos/') || init?.method === 'DELETE' ? 204 : 200, json: async () => ({}) }; };
  const c = createCloudClient({ http, root: '/api/v1', token: async () => 'fake:u', lang: () => 'en' });

  it('delete photo, delete job, close and open again', async () => {
    await c.deletePhoto('p/1');
    await c.deleteProject('j1');
    await c.setClosed('j1', true);
    await c.setClosed('j1', false);
    expect(calls.map((x) => [x.init?.method, x.url, x.init?.body ?? null])).toEqual([
      ['DELETE', '/api/v1/photos/p%2F1', null],
      ['DELETE', '/api/v1/projects/j1', null],
      ['PATCH', '/api/v1/projects/j1', JSON.stringify({ closed: true })],
      ['PATCH', '/api/v1/projects/j1', JSON.stringify({ closed: false })],
    ]);
    expect(calls[0]!.init?.headers).toMatchObject({ Authorization: 'Bearer fake:u' });
  });
});

function setup(o: { deleteFails?: string; photos?: number } = {}) {
  const photos = Array.from({ length: o.photos ?? 3 }, (_, i) => photo(`p${i + 1}`));
  const project: Project = { project_id: 'j1', job_number: 1, title: '', training_consent: false, created_at: '', photos };
  const other: Project = { ...project, project_id: 'j2', job_number: 2, photos: [] };
  const sent: string[] = [];
  const fail = () => { if (o.deleteFails) throw new EngineError(o.deleteFails, o.deleteFails === 'NOT_FOUND' ? 404 : 503); };
  const client = {
    project: async (id: string) => (id === 'j1' ? project : other),
    projects: async () => [{ ...other }, { ...project, photos: [] }],
    getMap: async () => null,
    deletePhoto: async (id: string) => { sent.push(`photo ${id}`); fail(); },
    deleteProject: async (id: string) => { sent.push(`job ${id}`); fail(); },
    setClosed: async (id: string, closed: boolean) => {
      sent.push(`close ${id} ${closed}`);
      if (o.deleteFails === 'ENGINE_DOWN') throw new EngineError('ENGINE_DOWN', 0);
      return { ...project, closed_at: closed ? '2026-12-19T10:00:00+00:00' : null,
        photos_delete_at: closed ? '2027-03-19T10:00:00+00:00' : null, photos: [] };
    },
  } as unknown as CloudClient;
  const kvData = new Map<string, string>();
  const kv: Kv = { get: (k) => kvData.get(k) ?? null, set: (k, v) => void kvData.set(k, v), del: (k) => void kvData.delete(k) };
  const store = createShellStore({ client, kv, uuid: () => 'u', sleep: async () => {}, pollMs: 0 });
  // device copies of every photo (map + preview request ids) and the job's over-limit ack
  for (const p of photos) for (const k of photoDeviceKeys(p.photo_id)) kvData.set(k, 'rid');
  kvData.set(requestKey('auto_map', 'elsewhere'), 'rid');
  return { store, sent, kvData };
}

describe('delete a photo (T-025)', () => {
  it('engine first, then the copies here: request ids, state, count', async () => {
    const { store, sent, kvData } = setup();
    await store.getState().openProject('j1');
    store.setState({ jobs: { p2: { job_id: 'x' } as never }, previews: { p2: { color: '#000000', job: null, error: null } }, maps: { p1: 1, p2: 1, p3: null } });
    expect(await store.getState().deletePhoto('p2')).toBe(true);
    expect(sent).toEqual(['photo p2']);
    expect(store.getState().project?.photos.map((p) => p.photo_id)).toEqual(['p1', 'p3']);
    expect(Object.keys(store.getState().maps)).toEqual(['p1', 'p3']);
    expect(store.getState().jobs).toEqual({});
    expect(store.getState().previews).toEqual({});
    expect(store.getState().photoCounts.j1).toBe(2);
    for (const k of photoDeviceKeys('p2')) expect(kvData.has(k)).toBe(false);
    for (const k of photoDeviceKeys('p1')) expect(kvData.has(k)).toBe(true);       // the other photos keep theirs
  });

  it('a refusal keeps everything and shows the reason', async () => {
    const { store, kvData } = setup({ deleteFails: 'ENGINE_DOWN' });
    await store.getState().openProject('j1');
    expect(await store.getState().deletePhoto('p2')).toBe(false);
    expect(store.getState().project?.photos).toHaveLength(3);
    expect(store.getState().refusal).toMatchObject({ at: 'delete', reason: 'ENGINE_DOWN', photo: 'p2' });
    for (const k of photoDeviceKeys('p2')) expect(kvData.has(k)).toBe(true);
    expect(store.getState().busy).toBe(false);
  });

  it('already gone on the engine (other device): the copies here go too', async () => {
    const { store, kvData } = setup({ deleteFails: 'NOT_FOUND' });
    await store.getState().openProject('j1');
    expect(await store.getState().deletePhoto('p2')).toBe(true);
    expect(store.getState().refusal).toBeNull();
    for (const k of photoDeviceKeys('p2')) expect(kvData.has(k)).toBe(false);
  });
});

describe('delete a job (T-025)', () => {
  it('the open job: engine first, then its photos\' request ids, the notice ack, list and state', async () => {
    const { store, sent, kvData } = setup();
    await store.getState().loadProjects();
    await store.getState().openProject('j1');
    store.setState({ userId: 'u1', overLimit: { job: 'j1', day: '2026-12-19' } });
    kvData.set(overLimitAckKey('u1', 'j1'), '2026-12-19');
    kvData.set(overLimitAckKey('u1', 'j2'), '2026-12-19');
    expect(await store.getState().deleteProject('j1')).toEqual(['p1', 'p2', 'p3']);
    expect(sent).toEqual(['job j1']);
    expect(store.getState().project).toBeNull();
    expect(store.getState().projects?.map((p) => p.project_id)).toEqual(['j2']);
    expect(store.getState().photoCounts.j1).toBeUndefined();
    expect(store.getState().overLimit).toBeNull();
    for (const p of ['p1', 'p2', 'p3']) for (const k of photoDeviceKeys(p)) expect(kvData.has(k)).toBe(false);
    expect(kvData.has(overLimitAckKey('u1', 'j1'))).toBe(false);
    expect(kvData.has(overLimitAckKey('u1', 'j2'))).toBe(true);
    expect(kvData.has(requestKey('auto_map', 'elsewhere'))).toBe(true);
  });

  it('from the list (job not open): its photos are read first, so their copies go too', async () => {
    const { store, kvData } = setup();
    await store.getState().loadProjects();
    expect(await store.getState().deleteProject('j1')).toEqual(['p1', 'p2', 'p3']);
    for (const k of photoDeviceKeys('p1')) expect(kvData.has(k)).toBe(false);
  });

  it('a refusal keeps the job and its copies', async () => {
    const { store, kvData } = setup({ deleteFails: 'ENGINE_DOWN' });
    await store.getState().openProject('j1');
    expect(await store.getState().deleteProject('j1')).toBeNull();
    expect(store.getState().project?.project_id).toBe('j1');
    expect(store.getState().refusal).toMatchObject({ at: 'delete', reason: 'ENGINE_DOWN' });
    for (const k of photoDeviceKeys('p1')) expect(kvData.has(k)).toBe(true);
  });
});

describe('close a job (T-025)', () => {
  it('close and open again: the engine\'s dates are shown, in the list too', async () => {
    const { store, sent } = setup();
    await store.getState().loadProjects();
    await store.getState().openProject('j1');
    expect(await store.getState().setClosed(true)).toBe(true);
    expect(store.getState().project).toMatchObject({ closed_at: '2026-12-19T10:00:00+00:00', photos_delete_at: '2027-03-19T10:00:00+00:00' });
    expect(store.getState().project?.photos).toHaveLength(3);
    expect(store.getState().projects?.find((p) => p.project_id === 'j1')?.closed_at).toBe('2026-12-19T10:00:00+00:00');
    expect(await store.getState().setClosed(false)).toBe(true);
    expect(store.getState().project).toMatchObject({ closed_at: null, photos_delete_at: null });
    expect(sent).toEqual(['close j1 true', 'close j1 false']);
  });

  it('a refusal changes nothing', async () => {
    const { store } = setup({ deleteFails: 'ENGINE_DOWN' });
    await store.getState().openProject('j1');
    expect(await store.getState().setClosed(true)).toBe(false);
    expect(store.getState().project?.closed_at).toBeUndefined();
    expect(store.getState().refusal).toMatchObject({ at: 'project', reason: 'ENGINE_DOWN' });
  });
});

describe('other device copies (T-025)', () => {
  it('the quote store forgets a deleted job (memory + backend), not the others', async () => {
    const forgotten: string[] = [];
    const backend = { forgetJob: async (j: string) => void forgotten.push(j), forgetJobs: async () => {} } as unknown as QuoteBackend;
    const qs = createQuoteStore({ client: {} as CloudClient, backend });
    qs.setState({ job: 'j1', title: 'K', quote: {} as never });
    await qs.getState().forgetJob('j2');
    expect(qs.getState().job).toBe('j1');
    await qs.getState().forgetJob('j1');
    expect(qs.getState()).toMatchObject({ job: null, quote: null, title: '' });
    expect(forgotten).toEqual(['j2', 'j1']);
  });

  it('the editor registry drops a deleted photo\'s store: the next open makes a new one', async () => {
    const MAP: MapSpec = { lines: { T: [[0, 0], [100, 0]], B: [[0, 50], [100, 50]], L: [[0, 0], [0, 50]], R: [[100, 0], [100, 50]] },
      fronts: [{ id: 'F1', type: 'front', kind: 'door', sides: ['T', 'R', 'B', 'L'] }] };
    const api = {
      kitchens: async () => [{ id: 'p1', maps: ['agent'] as MapSource[], edits: [] }], photoUrl: () => '',
      getMap: async () => structuredClone(MAP), saveMap: async () => {}, log: async () => {}, history: async () => [],
      feedback: async () => {}, getSet: async () => { throw new Error('none'); },
    } as unknown as Api;
    let made = 0;
    const reg = createEditorRegistry(() => { made += 1; return createEditorStore(api); });
    const first = await reg.open('p1');
    expect(await reg.open('p1')).toBe(first);                 // kept while the photo exists
    reg.drop('p1');
    const next = await reg.open('p1');
    expect(next).not.toBe(first);
    expect(made).toBe(2);
  });
});

describe('job list order (T-025 r2, owner-eye #5)', () => {
  it('open jobs first, archived after, each group in its own order', () => {
    const j = (id: string, closed: string | null = null) => ({ project_id: id, closed_at: closed });
    const list = [j('n1'), j('c1', '2026-12-01'), j('n2'), j('c2', '2026-11-01'), j('n3', null)];
    expect(jobsOpenFirst(list).map((x) => x.project_id)).toEqual(['n1', 'n2', 'n3', 'c1', 'c2']);
    expect(jobsOpenFirst([{ project_id: 'old' } as { project_id: string; closed_at?: string | null }]).map((x) => x.project_id)).toEqual(['old']);
  });
});

describe('owner-eye r1 wording (T-025 r2)', () => {
  const d = (m: object) => (m as { jobData: { photo: Record<string, string>; job: Record<string, string>; close: Record<string, string>; jobs: Record<string, string> } }).jobData;
  it('Hebrew: archive, restore, הדמיות; the job title names the job', () => {
    expect(d(he).close.close).toBe('העברה לארכיון');
    expect(d(he).close.reopen).toBe('החזרה מהארכיון');
    expect(d(he).close.closed).toBe('העבודה בארכיון מ-{{date}}. התמונות שלה יימחקו ב-{{deleteDate}}, אלא אם תחזירו אותה מהארכיון.');
    expect(d(he).photo.confirmText).toBe('התמונה, המפה שלה וההדמיות שלה יימחקו מהענן ומהמכשיר הזה. אי אפשר לשחזר אותן.');
    expect(d(he).job.confirmText).toBe('העבודה, {{n}} התמונות שלה, המפות, ההדמיות וההצעה יימחקו מהענן ומהמכשיר הזה. אי אפשר לשחזר אותן.');
    expect(d(he).job.confirmTitle).toBe('למחוק את העבודה „{{name}}"?');
    expect(d(he).jobs.archived).toBe('בארכיון');
    expect(JSON.stringify(d(he))).not.toContain('לבטל');            // next to «ביטול» it read as "can't cancel"
    expect(JSON.stringify(d(he))).not.toContain('תצוגות מקדימות');
  });
  it('English', () => {
    expect(d(en).job.confirmTitle).toBe('Delete job "{{name}}"?');
    expect(d(en).job.confirmTitleNoName).toBe('Delete this job?');
    expect(d(en).photo.confirmText).toContain("They can't be brought back.");
    expect(d(en).jobs.archived).toBe('Closed');
    expect(d(en).close.close).toBe('Close job');
  });
});

describe('texts (T-025)', () => {
  const g = (m: object) => (m as { jobData: Record<string, unknown> }).jobData;
  it('both languages, same keys; numbers and dates kept as placeholders', () => {
    const flat = (o: object, p = ''): string[] => Object.entries(o).flatMap(([k, v]) => (v && typeof v === 'object' ? flat(v, `${p}${k}.`) : [`${p}${k}`]));
    expect(flat(g(he)).sort()).toEqual(flat(g(en)).sort());
    for (const m of [he, en]) {
      const d = g(m) as { photo: Record<string, string>; job: Record<string, string>; close: Record<string, string> };
      expect(d.photo.confirmTitle).toContain('{{n}}');
      expect(d.job.confirmText).toContain('{{n}}');
      expect(d.close.closed).toContain('{{date}}');
      expect(d.close.closed).toContain('{{deleteDate}}');
      expect(d.close.deleted).toContain('{{date}}');
    }
    // no English left in the Hebrew texts (placeholders aside)
    const texts = (o: object): string[] => Object.values(o).flatMap((v) => (v && typeof v === 'object' ? texts(v) : [String(v)]));
    for (const x of texts(g(he))) expect(x.replace(/\{\{[a-zA-Z]+\}\}/g, ''), x).not.toMatch(/[A-Za-z]/);
  });
});
