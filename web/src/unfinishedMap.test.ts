// T-094: an automatic map the agent did not finish (job result finished: false, reason 'deadline' | 'turns') is kept,
// and the processing screen tells the carpenter it needs checking, in Hebrew and English. Synthetic job objects only.
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it, vi } from 'vitest';
import type { Job } from './core/cloud';
import { mapUnfinished, photoStage } from './core/shell';

const mem = new Map<string, string>();
vi.stubGlobal('localStorage', {
  get length() { return mem.size; },
  key: (i: number) => [...mem.keys()][i] ?? null,
  getItem: (k: string) => mem.get(k) ?? null,
  setItem: (k: string, v: string) => void mem.set(k, v),
  removeItem: (k: string) => void mem.delete(k),
  clear: () => mem.clear(),
});
const { default: i18next } = await import('./ui/i18n');
const { UnfinishedMapNote } = await import('./ui/shell/parts');

const job = (x: Partial<Job>): Job => ({ job_id: 'j1', kind: 'auto_map', status: 'done', request_id: 'r1', photo_id: 'p1',
  attempts: 1, created_at: '2026-12-25T10:00:00Z', ...x });

describe('mapUnfinished (core)', () => {
  it('reads the engine\'s finished: false and its reason', () => {
    expect(mapUnfinished(job({ result: { map_version: 1, fronts: 8, finished: false, reason: 'deadline' } }))).toBe('deadline');
    expect(mapUnfinished(job({ result: { map_version: 1, fronts: 8, finished: false, reason: 'turns' } }))).toBe('turns');
    expect(mapUnfinished(job({ result: { map_version: 1, fronts: 8, finished: false, reason: 'other' } }))).toBe('turns');
  });

  it('a finished map, an open or failed job, a render job or no job: no notice', () => {
    expect(mapUnfinished(job({ result: { map_version: 1, fronts: 8 } }))).toBeNull();
    expect(mapUnfinished(job({ status: 'running', result: { finished: false, reason: 'deadline' } }))).toBeNull();
    expect(mapUnfinished(job({ status: 'failed', result: null }))).toBeNull();
    expect(mapUnfinished(job({ kind: 'render', result: { finished: false } }))).toBeNull();
    expect(mapUnfinished(undefined)).toBeNull();
  });

  it('the photo still counts as mapped (it can be opened and checked)', () => {
    expect(photoStage(false, job({ result: { finished: false, reason: 'deadline' } }))).toBe('mapped');
  });
});

describe('UnfinishedMapNote (ui) in both languages', () => {
  for (const lang of ['he', 'en'] as const) {
    for (const why of ['deadline', 'turns'] as const) {
      it(`${lang} / ${why}: title + the reason text from the message files, as a status banner`, async () => {
        await i18next.changeLanguage(lang);
        const html = renderToStaticMarkup(createElement(UnfinishedMapNote, { why }));
        expect(html).toContain(`data-map-unfinished="${why}"`);
        expect(html).toContain('role="status"');
        expect(html).toContain('banner-warn');
        const title = i18next.t('shell.unfinished.title'), text = i18next.t(`shell.unfinished.${why}`);
        expect(title).not.toBe('shell.unfinished.title');
        expect(text).not.toBe(`shell.unfinished.${why}`);
        expect(html).toContain(title);
        expect(html).toContain(text);
      });
    }
  }

  it('Hebrew and English texts differ and the chip text exists in both', async () => {
    await i18next.changeLanguage('he');
    const he = [i18next.t('shell.unfinished.chip'), i18next.t('shell.unfinished.deadline')];
    await i18next.changeLanguage('en');
    const en = [i18next.t('shell.unfinished.chip'), i18next.t('shell.unfinished.deadline')];
    expect(he[0]).not.toBe(en[0]);
    expect(he[1]).not.toBe(en[1]);
    expect(en[0]).toBe('Needs checking');
    expect(/[֐-׿]/.test(he[1]!)).toBe(true);
  });
});

// ---------------------------------------------------------------- T-094 r2: the flag persists (engine) until marked checked
import { createCloudClient, EngineError, type CloudClient, type CloudHttp, type Photo, type Project } from './core/cloud';
import { createShellStore, type Kv } from './core/shellStore';

describe('the unfinished flag in the shell store (r2)', () => {
  const photo = (id: string, unf: Photo['map_unfinished']): Photo =>
    ({ photo_id: id, project_id: 'j1', width: 1800, height: 1200, small_override: false, created_at: '', map_unfinished: unf });
  function setup(flags: Record<string, Photo['map_unfinished']>, mark?: (id: string) => Promise<unknown>) {
    const project: Project = { project_id: 'j1', job_number: 1, title: '', training_consent: false, created_at: '',
      photos: Object.entries(flags).map(([id, u]) => photo(id, u)) };
    const marked: string[] = [];
    const client = {
      project: async () => project,
      getMap: async (id: string) => ({ photo_id: id, version: 2, source: 'edit', saved_at: '' }),
      markMapChecked: mark ?? (async (id: string) => { marked.push(id); return { photo_id: id, map_unfinished: null }; }),
    } as unknown as CloudClient;
    const kv: Kv = { get: () => null, set: () => {}, del: () => {} };
    const store = createShellStore({ client, kv, uuid: () => 'u', sleep: async () => {}, pollMs: 0 });
    return { store, marked };
  }

  it('a reload reads the engine\'s flags (also after an edit: version 2 still flagged)', async () => {
    const { store } = setup({ p1: 'deadline', p2: null, p3: 'turns' });
    await store.getState().openProject('j1');
    expect(store.getState().unfinished).toEqual({ p1: 'deadline', p2: null, p3: 'turns' });
  });

  it('"Mark as checked" goes to the engine first, then clears only that photo', async () => {
    const { store, marked } = setup({ p1: 'deadline', p3: 'turns' });
    await store.getState().openProject('j1');
    expect(await store.getState().markMapChecked('p1')).toBe(true);
    expect(marked).toEqual(['p1']);
    expect(store.getState().unfinished).toEqual({ p1: null, p3: 'turns' });
  });

  it('a refused mark keeps the flag and shows the reason', async () => {
    const { store } = setup({ p1: 'deadline' }, async () => { throw new EngineError('NOT_FOUND', 404); });
    await store.getState().openProject('j1');
    expect(await store.getState().markMapChecked('p1')).toBe(false);
    expect(store.getState().unfinished.p1).toBe('deadline');
    expect(store.getState().refusal?.reason).toBe('NOT_FOUND');
  });

  it('the client posts to the mark route', async () => {
    const calls: { url: string; method?: string }[] = [];
    const http: CloudHttp = async (url, init) => {
      calls.push({ url, method: init?.method });
      return { ok: true, status: 200, json: async () => ({ photo_id: 'p1', map_unfinished: null }) };
    };
    await createCloudClient({ http, root: '/api/v1', token: async () => 'fake:u', lang: () => 'he' }).markMapChecked('p1');
    expect(calls).toEqual([{ url: '/api/v1/photos/p1/map/checked', method: 'POST' }]);
  });
});

describe('the note\'s "Mark as checked" button (r2)', () => {
  for (const lang of ['he', 'en'] as const) {
    it(`${lang}: shown only with onChecked, text from the message files`, async () => {
      await i18next.changeLanguage(lang);
      const without = renderToStaticMarkup(createElement(UnfinishedMapNote, { why: 'deadline' }));
      expect(without).not.toContain('data-map-checked');
      const html = renderToStaticMarkup(createElement(UnfinishedMapNote, { why: 'deadline', onChecked: () => {}, className: 'job-note' }));
      expect(html).toContain('data-map-checked');
      expect(html).toContain('job-note');
      const label = i18next.t('shell.unfinished.markChecked');
      expect(label).not.toBe('shell.unfinished.markChecked');
      expect(html).toContain(label);
    });
  }

  it('the texts tie the check to the quote (owner\'s eye FIX)', async () => {
    await i18next.changeLanguage('en');
    expect(i18next.t('shell.unfinished.deadline')).toMatch(/before you make the quote\.$/);
    await i18next.changeLanguage('he');
    expect(i18next.t('shell.unfinished.deadline')).toMatch(/^המיפוי האוטומטי נעצר כי נגמר הזמן\./);
    expect(i18next.t('shell.unfinished.deadline')).toMatch(/לפני שמכינים הצעת מחיר\.$/);
  });
});
