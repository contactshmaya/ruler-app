import { describe, expect, it } from 'vitest';
import { createCloudClient, type CloudHttp } from './cloud';
import { asIsKeyOf, straightenKey } from './straighten';

// T-163: the engine now stores its report-only visibility numbers as `result.visibility` on a finished render job.
// The app keeps job results as free-form JSON (no strict schema): the extra key must be accepted and change nothing.
const RESULT = {
  map_version: 3, color: '#3B536B', painted_px: 1234, bleed_pct: 0,
  visibility: { pass: false, fronts: 4, worst_cov_pct: 97.5, worst_rim_pt: 2.1, ms: 640 },
};

describe('T-163 job result with result.visibility', () => {
  it('the client returns the job with the extra key, unchanged', async () => {
    const http: CloudHttp = async () => ({
      ok: true, status: 200,
      json: async () => ({ job_id: 'j1', kind: 'render', status: 'done', photo_id: 'p1', result: RESULT, error: null }),
    });
    const c = createCloudClient({ http, root: '/cloud/api/v1', token: async () => 'fake:u', lang: () => 'he' });
    const j = await c.job('j1');
    expect(j.status).toBe('done');
    expect(j.result).toEqual(RESULT);
    expect(asIsKeyOf('p1', j)).toBe(straightenKey('p1', '#3B536B', 3));
  });

  it('a busy-skipped report is accepted too', () => {
    const job = { job_id: 'j2', kind: 'render', status: 'done', photo_id: 'p1',
      result: { map_version: 1, color: '#FFFFFF', visibility: { skipped: 'busy' } } } as const;
    expect(asIsKeyOf('p1', job as never)).toBe(straightenKey('p1', '#FFFFFF', 1));
  });
});
