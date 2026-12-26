// T-073: the maker-site simulator's core logic (core/sim.ts) and its texts. The access code here is a fake test value.
import { describe, expect, it } from 'vitest';
import he from '../messages/he.json';
import en from '../messages/en.json';
import { EngineError } from './core/cloud';
import {
  contactKind, createSimClient, headlineKey, inkOn, leadBody, leadProblems, renderKey, shareFileName, sliderAt, waitJob, wantsContact,
  watermarkLines, type SimConfig, type SimJob,
} from './core/sim';

const FAKE_CODE = 'test-only-code';
const cfg: SimConfig = {
  id: 'demo', name: { he: 'מטבחי דוגמה', en: 'Sample Kitchens' }, theme: { primary: '#2F4858', accent: '#C8A96A', background: '#F6F4EF', text: '#1D232A' },
  models: [{ code: 'Q101', name: { he: 'חלקה', en: 'Flat' }, profile: 'flat' }],
  colours: [{ code: 'P110', name: { he: 'לבן', en: 'White' }, hex: '#F2F1EC' }], lead_colour: 'P110',
  services: { auto_map: true, render: true, capped: false }, gallery: false,
};

function fakeHttp(answers: { status: number; body: unknown }[]) {
  const calls: { url: string; init?: { method?: string; headers?: Record<string, string>; body?: string | Uint8Array } }[] = [];
  const http = async (url: string, init?: { method?: string; headers?: Record<string, string>; body?: string | Uint8Array }) => {
    calls.push({ url, init });
    const a = answers.shift() ?? { status: 200, body: {} };
    return { ok: a.status < 400, status: a.status, json: async () => a.body };
  };
  return { http, calls };
}

describe('simulator client', () => {
  it('sends the code and the visitor id on every call, to /sim/<maker>', async () => {
    const { http, calls } = fakeHttp([{ status: 200, body: cfg }]);
    const c = createSimClient({ http, root: '/cloud/api/v1', maker: 'demo', code: () => FAKE_CODE, visitor: () => 'v-1', lang: () => 'he' });
    await c.config();
    expect(calls[0]!.url).toBe('/cloud/api/v1/sim/demo');
    expect(calls[0]!.init?.headers).toMatchObject({ 'X-Sim-Code': FAKE_CODE, 'X-Sim-Visitor': 'v-1', 'Accept-Language': 'he' });
    expect(c.jobImagePath('j1')).toBe('/cloud/api/v1/sim/demo/jobs/j1/image');
  });

  it('T-119: keeps the pass from the config answer and sends it on later calls', async () => {
    const { http, calls } = fakeHttp([{ status: 200, body: { ...cfg, sim_pass: 'demo.1800007200.abc' } }, { status: 200, body: {} }]);
    let kept: string | null = null;
    const c = createSimClient({ http, root: '/r', maker: 'demo', code: () => FAKE_CODE, visitor: () => 'v', lang: () => 'he',
      pass: { get: () => kept, set: (p) => { kept = p; } } });
    await c.config();
    expect(calls[0]!.init?.headers?.['X-Sim-Pass']).toBeUndefined();
    expect(kept).toBe('demo.1800007200.abc');
    await c.job('j1');
    expect(calls[1]!.init?.headers).toMatchObject({ 'X-Sim-Pass': 'demo.1800007200.abc', 'X-Sim-Code': FAKE_CODE });
    expect(c.headers()['X-Sim-Pass']).toBe('demo.1800007200.abc');
  });

  it('the upload carries the provider notice tap; no code = no header', async () => {
    const { http, calls } = fakeHttp([{ status: 201, body: {} }]);
    const c = createSimClient({ http, root: '/r', maker: 'demo', code: () => null, visitor: () => 'v', lang: () => 'en' });
    await c.upload(new Uint8Array([1, 2]), 'rid-1');
    expect(calls[0]!.url).toBe('/r/sim/demo/photos?request_id=rid-1&provider_consent=true');
    expect(calls[0]!.init?.headers?.['X-Sim-Code']).toBeUndefined();
  });

  it('a refusal becomes an EngineError with the reason code', async () => {
    const { http } = fakeHttp([{ status: 429, body: { reason: 'SIM_CAP', resets_at: '2026-12-25T00:00:00+02:00' } }]);
    const c = createSimClient({ http, root: '/r', maker: 'demo', code: () => FAKE_CODE, visitor: () => 'v', lang: () => 'he' });
    await expect(c.startMap('p', 'r')).rejects.toMatchObject({ reason: 'SIM_CAP', status: 429 });
    expect(wantsContact('SIM_CAP')).toBe(true);
    expect(wantsContact('SIM_RENDERS_DAILY')).toBe(false);
  });

  it('waitJob polls until done, and a failed job throws its reason', async () => {
    const running: SimJob = { job_id: 'j', kind: 'auto_map', status: 'running', photo_id: 'p' };
    const { http } = fakeHttp([{ status: 200, body: { ...running, status: 'done', fronts: 7 } }]);
    const c = createSimClient({ http, root: '/r', maker: 'demo', code: () => FAKE_CODE, visitor: () => 'v', lang: () => 'he' });
    const done = await waitJob(c, running, async () => {}, () => 0);
    expect(done.fronts).toBe(7);
    const f = fakeHttp([{ status: 200, body: { ...running, status: 'failed', error: { reason: 'BLUR_FAILED' } } }]);
    const c2 = createSimClient({ http: f.http, root: '/r', maker: 'demo', code: () => FAKE_CODE, visitor: () => 'v', lang: () => 'he' });
    await expect(waitJob(c2, running, async () => {}, () => 0)).rejects.toBeInstanceOf(EngineError);
  });
});

describe('lead form', () => {
  const ok = { firstName: 'Dana', contact: 'dana@example.test', region: 'north' as const, privacy: true, marketing: false };
  it('needs a name, a phone or email, a region and the privacy tick', () => {
    expect(leadProblems(ok)).toEqual([]);
    expect(leadProblems({ ...ok, firstName: '  ' })).toEqual(['firstName']);
    expect(leadProblems({ ...ok, contact: 'hello' })).toEqual(['contact']);
    expect(leadProblems({ ...ok, region: null })).toEqual(['region']);
    expect(leadProblems({ ...ok, privacy: false })).toEqual(['privacy']);
    expect(contactKind('050-1234567')).toBe('phone');
    expect(contactKind('+972 50 123 4567')).toBe('phone');
    expect(contactKind('a@b')).toBeNull();
  });
  it('marketing stays off unless ticked; the body has the codes and photos (max 3)', () => {
    const b = leadBody(ok, { requestId: 'r', photoIds: ['a', 'b', 'c', 'd'], model: 'Q101', colour: 'P110', lang: 'he' });
    expect(b.marketing_opt_in).toBe(false);
    expect(b.privacy_consent).toBe(true);
    expect(b.photo_ids).toEqual(['a', 'b', 'c']);
    expect([b.model_code, b.colour_code, b.region]).toEqual(['Q101', 'P110', 'north']);
  });
});

describe('picture helpers', () => {
  it('watermark: maker name + Latin codes; file name', () => {
    expect(watermarkLines(cfg, 'he', 'Q101', 'P110')).toEqual(['מטבחי דוגמה', 'Q101 · P110']);
    expect(watermarkLines(cfg, 'en', null, 'P110')).toEqual(['Sample Kitchens', 'P110']);
    expect(shareFileName('demo', 'Q101', 'P110')).toBe('demo-Q101-P110.jpg');
  });
  it('a model change keeps the picture (render key = photo + colour)', () => {
    expect(renderKey('p', 'P110')).toBe('p|P110');
  });
  it('ink colour reads on the theme colour; slider clamps', () => {
    expect(inkOn('#2F4858')).toBe('#FFFFFF');
    expect(inkOn('#F6F4EF')).toBe('#111111');
    expect(sliderAt(150, 100, 100)).toBe(50);
    expect(sliderAt(-5, 0, 100)).toBe(0);
    expect(sliderAt(500, 0, 100)).toBe(100);
  });
});

describe('simulator texts', () => {
  const flat = (o: object): string[] => Object.values(o).flatMap((v) => (v && typeof v === 'object' ? flat(v) : [String(v)]));
  it('owner\'s eye F4: the landing title joins «ב» to a Hebrew name; a Latin name gets «ב־» that never breaks', () => {
    expect(headlineKey('פורמקס')).toBe('sim.landing.headline');
    expect(headlineKey('מטבחי דוגמה')).toBe('sim.landing.headline');
    expect(headlineKey('Formex')).toBe('sim.landing.headlineLatin');
    expect(he.sim.landing.headline.replace('{{maker}}', 'פורמקס')).toBe('ראו את המטבח שלכם בפורמקס');
    expect(he.sim.landing.headlineLatin).toBe('ראו את המטבח שלכם ב\u05BE\u2060{{maker}}');   // maqaf + word joiner
  });

  it('owner\'s eye F4 / D-238: the upload notice names what is blurred before sending', () => {
    expect(he.sim.upload.notice.startsWith('לפני השליחה אנחנו מטשטשים פנים, תמונות ממוסגרות, ניירות ומסכים.')).toBe(true);
    expect(en.sim.upload.notice.startsWith('Before sending, we blur faces, framed photos, papers and screens.')).toBe(true);
  });

  it('no price word anywhere in the simulator texts (the maker hides its prices)', () => {
    for (const m of [he, en]) {
      const text = flat((m as { sim: object }).sim).join('\n');
      expect(text).not.toMatch(/price|cost|\u20aa|\$|מחיר|עלות/i);
    }
  });
  it('Hebrew lines carry no Latin words (one language per line)', () => {
    for (const s of flat((he as { sim: object }).sim)) if (s !== 'English') expect(s.replace(/\{\{\w+\}\}/g, ''), s).not.toMatch(/[A-Za-z]/);
  });
  it('the simulator screen uses no price and no hard-coded Hebrew', () => {
    const src = Object.values(import.meta.glob('./ui/sim/*.tsx', { query: '?raw', import: 'default', eager: true }) as Record<string, string>).join('\n');
    const code = src.replace(/\/\/.*$/gm, '');                  // comments may say "no price"; the code may not
    expect(code).not.toMatch(/price|\u20aa/i);
    expect(code).not.toMatch(/[֐-׿]/);
  });
});
