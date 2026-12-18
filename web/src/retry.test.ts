// T-019 r9 (Vera b): clicking the banner's "Try again" after a "storage full" failure, with the storage working again,
// saves the quote and clears the banner. The banner is called as a plain function (its only hook, the translation,
// is replaced) so the test can press its button without a browser. Synthetic map only.
import { isValidElement, type ReactElement, type ReactNode } from 'react';
import { describe, expect, it, vi } from 'vitest';
import { EngineError, type CloudClient } from './core/cloud';
import type { DefaultTexts, JobQuote, QuoteSettings } from './core/quoteFlow';
import { createQuoteStore, type QuoteBackend } from './core/quoteStore';

vi.mock('react-i18next', async (orig) => ({ ...(await orig<object>()), useTranslation: () => ({ t: (k: string) => k, i18n: { language: 'en' } }) }));
const mem = new Map<string, string>();
Object.assign(globalThis, { localStorage: {
  getItem: (k: string) => mem.get(k) ?? null, setItem: (k: string, v: string) => void mem.set(k, v),
  removeItem: (k: string) => void mem.delete(k), clear: () => mem.clear(), key: () => null, length: 0 } });
const { JobSaveBanner, retryJobSave } = await import('./ui/quote/common');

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

/** Every element of a rendered tree (host elements only; the banner has no child components). */
function elements(n: ReactNode): ReactElement<{ onClick?: () => void; children?: ReactNode }>[] {
  if (Array.isArray(n)) return n.flatMap(elements);
  if (!isValidElement<{ children?: ReactNode }>(n)) return [];
  return [n as ReactElement<{ onClick?: () => void; children?: ReactNode }>, ...elements(n.props.children)];
}

describe('the banner\'s "Try again" (T-019 r9)', () => {
  it('storage full, then storage OK: pressing it saves the quote on screen and the banner goes', async () => {
    const data = new Map<string, unknown>();
    const io = { fail: '' };
    const backend: QuoteBackend = {
      loadSettings: async () => (data.get('s') as QuoteSettings) ?? null,
      saveSettings: async (s) => { data.set('s', s); },
      loadJob: async (j) => (data.get(j) as JobQuote) ?? null,
      saveJob: async (j, q) => { if (io.fail) throw new Error(io.fail); data.set(j, structuredClone(q)); },
      hasPin: async () => false, setPin: async () => {}, checkPin: async () => ({ ok: true }), pinWait: async () => 0,
      clearPin: async () => {}, forgetJobs: async () => {},
    };
    const store = createQuoteStore({ client, backend, country: () => 'US' });
    await store.getState().openJob('j', EN);
    // the screens' update: a failure is shown, not thrown on (common useJobQuote)
    const update = (f: (q: JobQuote) => JobQuote) => store.getState().update(f).catch(() => undefined);
    io.fail = 'STORAGE_FULL';
    await update((q) => ({ ...q, simple: { lines: [{ label: 'Kitchen fronts', amount: 2810 }] } }));
    expect(store.getState().jobSave).toEqual({ job: 'j', state: 'failed', reason: 'STORAGE_FULL' });
    expect(data.get('j')).toBeUndefined();

    const banner = JobSaveBanner({ save: store.getState().jobSave, onRetry: retryJobSave(update) });
    const button = elements(banner).find((e) => e.type === 'button');
    expect(button?.props.children).toBe('quote.jobSave.retry');
    io.fail = '';                                            // the carpenter freed some space
    button!.props.onClick!();
    await vi.waitFor(() => expect(store.getState().jobSave.state).toBe('saved'));
    expect((data.get('j') as JobQuote).simple.lines).toEqual([{ label: 'Kitchen fronts', amount: 2810 }]);
    expect(JobSaveBanner({ save: store.getState().jobSave, onRetry: retryJobSave(update) })).toBeNull();
  });

  it('a window that cannot save shows no "Try again"', () => {
    const banner = JobSaveBanner({ save: { state: 'failed', reason: 'STORAGE_BLOCKED' }, onRetry: () => {} });
    expect(elements(banner).some((e) => e.type === 'button')).toBe(false);
  });
});
