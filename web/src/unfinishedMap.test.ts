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
