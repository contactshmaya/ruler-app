// T-030 items 5 + 6: the engine's request-limit refusals have their own he/en texts, say when they end (minutes) and
// what still works; a batch of photos stops at the upload rate limit.
import { describe, expect, it } from 'vitest';
import he from '../messages/he.json';
import en from '../messages/en.json';
import serverEn from '../../server/cloud/messages/en.json';
import serverHe from '../../server/cloud/messages/he.json';
import { REASONS, reasonText, stopsUploads } from './core/shell';

const CODES = ['REQUEST_TOO_LARGE', 'PHOTO_PIXELS', 'UPLOADS_BUSY', 'RATE_UPLOAD', 'RATE_RENDER', 'RATE_STRAIGHTEN',
  'RATE_PDF', 'JOBS_BUSY', 'QUEUE_FULL', 'RATE_FEEDBACK'];   // T-047: RATE_FEEDBACK
const RATES = ['RATE_UPLOAD', 'RATE_RENDER', 'RATE_STRAIGHTEN', 'RATE_PDF', 'RATE_FEEDBACK'];
const reasons = (m: object) => (m as { reason: Record<string, string> }).reason;

describe('request limits (T-030 items 5 + 6)', () => {
  it('every limit code is an engine code with web and server texts in both languages', () => {
    for (const c of CODES) {
      expect((REASONS as readonly string[]).includes(c), c).toBe(true);
      for (const m of [serverEn, serverHe]) expect((m as Record<string, string>)[c], c).toBeTruthy();
      for (const m of [he, en]) expect(reasons(m)[c], c).toBeTruthy();
    }
  });

  it('a rate refusal says in how many minutes it ends; without the number the short text is used', () => {
    const now = new Date('2026-12-21T10:00:00Z');
    for (const c of RATES) {
      expect(reasonText({ reason: c, resetsAt: '2026-12-21T10:05:00Z', params: { minutes: 5 } }, now))
        .toEqual({ key: `reason.${c}`, params: { minutes: 5 } });
      expect(reasonText({ reason: c }, now).key).toBe(`reason.${c}_short`);
      expect(reasons(en)[c]).toContain('{{minutes}} min');
      expect(reasons(he)[c]).toContain('{{minutes}}');
    }
    expect(reasonText({ reason: 'UPLOADS_BUSY', params: { max: 2 } }, now)).toEqual({ key: 'reason.UPLOADS_BUSY', params: { max: 2 } });
    expect(reasonText({ reason: 'QUEUE_FULL' }, now).key).toBe('reason.QUEUE_FULL');
  });

  it('each text says what still works or that nothing changed', () => {
    for (const c of CODES) expect(reasons(en)[c], c).toMatch(/still work|unchanged/);
    for (const c of CODES) expect(reasons(he)[c], c).toMatch(/עדיין עוב|לא השתנ/);
  });

  it('a batch of photos stops at the upload rate limit, not at a busy moment', () => {
    expect(stopsUploads('RATE_UPLOAD')).toBe(true);
    for (const r of ['UPLOADS_BUSY', 'QUEUE_FULL', 'PHOTO_PIXELS', 'RATE_RENDER']) expect(stopsUploads(r), r).toBe(false);
  });
});
