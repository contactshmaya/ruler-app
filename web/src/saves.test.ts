// T-019 r7: (1) two quick saves answered out of order – the last edit wins (Vera r4 note 1); (2) a job save the device
// did not keep is shown on the job screens with its exact reason (Vera r4 note 2, CLAUDE.md §6). Fake engine client and
// in-memory backends whose writes the test resolves by hand; synthetic map only.
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import en from '../messages/en.json';
import he from '../messages/he.json';
import { EngineError, type CloudClient } from './core/cloud';
import { emptySettings, lastWriteWins, saveFailReason, type DefaultTexts, type JobQuote, type QuoteSettings } from './core/quoteFlow';
import { createQuoteStore, type QuoteBackend } from './core/quoteStore';

const EN: DefaultTexts = { taxLabel: 'VAT', salesTaxLabel: 'Sales tax', payments: ['a', 'b', 'c'], exclusions: ['x'] };
const MAP = {
  lines: { T: [[0, 0], [1000, 0]], B: [[0, 400], [1000, 400]], L: [[0, 0], [0, 1000]], R: [[300, 0], [300, 1000]] },
  fronts: [{ id: 'D1', type: 'front', kind: 'door', sides: ['T', 'R', 'B', 'L'] }],
};
const client = {
  project: async (id: string) => ({ project_id: id, job_number: 1, title: '', training_consent: false, created_at: '',
    photos: [{ photo_id: `${id}p`, project_id: id, width: 1800, height: 1200, small_override: false, created_at: '' }] }),
  getMap: async (id: string) => ({ photo_id: id, version: 1, source: 'auto', saved_at: '', map: MAP }),
  elevation: async () => { throw new EngineError('ELEVATION_TOO_FEW', 422); },
} as unknown as CloudClient;

/** A backend whose writes land only when the test resolves them (in any order); `fail` makes the next writes throw. */
function slowSetup() {
  const data = new Map<string, unknown>();
  const pending: { key: string; value: unknown; done: () => void }[] = [];
  const io = { slow: false, fail: '' };
  const write = (key: string, value: unknown) => {
    if (io.fail) return Promise.reject(new Error(io.fail));
    if (!io.slow) { data.set(key, value); return Promise.resolve(); }
    return new Promise<void>((res) => pending.push({ key, value, done: () => { data.set(key, value); res(); } }));
  };
  const backend: QuoteBackend = {
    loadSettings: async () => (data.get('s') as QuoteSettings) ?? null,
    saveSettings: (s) => write('s', structuredClone(s)),
    loadJob: async (j) => (data.get(j) as JobQuote) ?? null,
    saveJob: (j, q) => write(j, structuredClone(q)),
    hasPin: async () => false, setPin: async () => {}, checkPin: async () => ({ ok: true }), pinWait: async () => 0,
    clearPin: async () => {}, forgetJobs: async () => {},
  };
  return { store: createQuoteStore({ client, backend, country: () => 'US' }), data, pending, io };
}
const tick = () => new Promise((r) => setTimeout(r, 0));
/** Resolve every waiting write, newest first, until none is left. */
async function resolveReversed(pending: { done: () => void }[]) {
  for (let i = 0; i < 10; i++) {
    await tick();
    if (!pending.length) return;
    while (pending.length) pending.pop()!.done();
  }
}

describe('two quick saves answered in reverse order: the last edit wins (T-019 r7)', () => {
  it('core lastWriteWins: the newest value lands last, a waiting older one is dropped', async () => {
    const w = lastWriteWins();
    const stored: string[] = [];
    const gates: (() => void)[] = [];
    const slow = (v: string) => () => new Promise<void>((res) => gates.push(() => { stored.push(v); res(); }));
    const a = w(slow('A'));
    await tick();                                        // A is being written
    const b = w(slow('B')), c = w(slow('C'));            // two quick edits while A is out
    await tick();
    expect(gates).toHaveLength(1);                       // one write at a time: only A has started
    gates.pop()!();                                      // A answers
    await a; await tick();
    expect(gates).toHaveLength(1);                       // B was dropped (C is newer); C starts
    gates.pop()!();
    await Promise.all([b, c]);
    expect(stored).toEqual(['A', 'C']);
    // edits asked for in the same moment: only the newest is written
    const d = w(slow('D')), e = w(slow('E'));
    await tick();
    expect(gates).toHaveLength(1);
    gates.pop()!();
    await Promise.all([d, e]);
    expect(stored).toEqual(['A', 'C', 'E']);
  });

  it('settings: two saves fired at once, answered newest first → the stored value is the newest edit', async () => {
    const { store, data, pending, io } = slowSetup();
    await store.getState().loadSettings(EN);
    io.slow = true;
    const s = store.getState().settings!;
    const first = store.getState().saveSettings({ ...s, business: 'Older edit' });
    const second = store.getState().saveSettings({ ...s, business: 'Newer edit' });
    await resolveReversed(pending);
    await Promise.all([first, second]);
    expect((data.get('s') as QuoteSettings).business).toBe('Newer edit');
    expect(store.getState().settings!.business).toBe('Newer edit');
    expect(store.getState().saveState).toBe('saved');
  });

  it('job quote: three quick edits answered in reverse order → the last one is stored', async () => {
    const { store, data, pending, io } = slowSetup();
    await store.getState().openJob('j', EN);
    io.slow = true;
    const runs = [1, 2, 3].map((n) => store.getState().update((q) => ({ ...q, simple: { lines: [{ label: `edit ${n}`, amount: n }] } })));
    await resolveReversed(pending);
    await Promise.all(runs);
    expect((data.get('j') as JobQuote).simple.lines).toEqual([{ label: 'edit 3', amount: 3 }]);
    expect(store.getState().jobSave).toEqual({ state: 'saved', reason: null });
  });
});

describe('a failed job save is shown with its reason (T-019 r7)', () => {
  it('core saveFailReason: the adapter\'s codes, anything else SAVE_FAILED', () => {
    expect(saveFailReason(new Error('STORAGE_FULL'))).toBe('STORAGE_FULL');
    expect(saveFailReason(new Error('STORAGE_BLOCKED'))).toBe('STORAGE_BLOCKED');
    expect(saveFailReason(new Error('boom'))).toBe('SAVE_FAILED');
    expect(saveFailReason('x')).toBe('SAVE_FAILED');
  });

  it('store: failed with the reason; the next good save clears it; another job starts clean', async () => {
    const { store, data, io } = slowSetup();
    await store.getState().openJob('j', EN);
    expect(store.getState().jobSave).toEqual({ state: 'idle', reason: null });
    io.fail = 'STORAGE_FULL';
    await expect(store.getState().update((q) => ({ ...q, simple: { lines: [{ label: 'a', amount: 1 }] } }))).rejects.toThrow('STORAGE_FULL');
    expect(store.getState().jobSave).toEqual({ state: 'failed', reason: 'STORAGE_FULL' });
    expect(store.getState().quote!.simple.lines).toEqual([{ label: 'a', amount: 1 }]);   // the edit stays on screen
    io.fail = '';
    await store.getState().update((q) => ({ ...q, simple: { lines: [{ label: 'b', amount: 2 }] } }));
    expect(store.getState().jobSave).toEqual({ state: 'saved', reason: null });
    expect((data.get('j') as JobQuote).simple.lines).toEqual([{ label: 'b', amount: 2 }]);
    io.fail = 'STORAGE_BLOCKED';
    await expect(store.getState().update((q) => q)).rejects.toThrow();
    expect(store.getState().jobSave.reason).toBe('STORAGE_BLOCKED');
    io.fail = '';
    await store.getState().openJob('k', EN);
    expect(store.getState().jobSave).toEqual({ state: 'idle', reason: null });
  });

  it('the device adapter turns a full or blocked storage into those codes (never silent for quotes)', async () => {
    const failWith = (name: string) => Object.assign(globalThis, { localStorage: {
      getItem: () => null, removeItem: () => {}, setItem: () => { throw Object.assign(new Error('x'), { name }); } } });
    const { deviceKvSave } = await import('./adapters/storage');
    failWith('QuotaExceededError');
    expect(() => deviceKvSave('k', 'v')).toThrow('STORAGE_FULL');
    failWith('SecurityError');
    expect(() => deviceKvSave('k', 'v')).toThrow('STORAGE_BLOCKED');
  });

  it('the banner (rendered): exact reason, what still works, in both languages; nothing while saves go through', async () => {
    const mem = new Map<string, string>();
    Object.assign(globalThis, { localStorage: {
      getItem: (k: string) => mem.get(k) ?? null, setItem: (k: string, v: string) => void mem.set(k, v),
      removeItem: (k: string) => void mem.delete(k), clear: () => mem.clear(), key: () => null, length: 0 } });
    const { default: i18next } = await import('./ui/i18n');
    const { JobSaveBanner } = await import('./ui/quote/common');
    const html = (state: 'failed' | 'saved', reason: 'STORAGE_FULL' | 'STORAGE_BLOCKED' | 'SAVE_FAILED' | null) =>
      renderToStaticMarkup(createElement(JobSaveBanner, { save: { state, reason } }));
    for (const [lang, m] of [['en', en], ['he', he]] as const) {
      await i18next.changeLanguage(lang);
      const full = html('failed', 'STORAGE_FULL');
      expect(full).toContain('role="alert"');
      expect(full).toContain('no-print');
      expect(full).toContain('data-reason="STORAGE_FULL"');
      for (const part of [m.quote.jobSave.title, m.quote.jobSave.reason.STORAGE_FULL, m.quote.jobSave.still])
        expect(full).toContain(part.replace(/'/g, '&#x27;'));
      expect(html('failed', 'STORAGE_BLOCKED')).toContain(m.quote.jobSave.reason.STORAGE_BLOCKED);
      expect(html('failed', null)).toContain(m.quote.jobSave.reason.SAVE_FAILED);
      expect(html('saved', null)).toBe('');
    }
  });
});
