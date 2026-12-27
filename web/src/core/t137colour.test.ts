// T-137 (d) (CTO go 12-27, Yuval: "twice the marked colour was not the colour in the picture"): the tick always shows
// the picture's colour (or the one being painted); the swatches lock while a render runs; a tap on another swatch
// starts that colour's render (one tap, one result); after a reopen or a photo switch the tick is that photo's
// picture's colour. The rules (core/previews.ts) on their own and on the real shell store's preview action (fake
// engine client, $0).
import { describe, expect, it } from 'vitest';
import type { CloudClient, Job, LatestRender } from './cloud';
import { createShellStore } from './shellStore';
import { seedPreview, swatchState, swatchTap, type PreviewStateOf } from './previews';
// @ts-expect-error -- no Node types in this web project; vitest runs in Node
import { readFileSync } from 'node:fs';

const GREEN = '#4F7A6A', NAVY = '#2F3E4E', CREAM = '#E8E4DA';
const job = (status: Job['status'], id = 'j1'): Job =>
  ({ job_id: id, kind: 'render', status, request_id: 'r', photo_id: 'a', attempts: 0, created_at: '2026-12-27T10:00:00Z', finished_at: status === 'done' ? '2026-12-27T10:00:20Z' : null });
const pv = (color: string, j: Job | null, error: unknown = null): PreviewStateOf<unknown> => ({ color, job: j, error });

describe('a tap during a render', () => {
  it('asked or running: the swatches are locked, the tick is the colour being painted, a tap does nothing', () => {
    for (const st of [swatchState({ pv: pv(GREEN, null), busy: true, chosen: GREEN }),
      swatchState({ pv: pv(GREEN, job('queued')), busy: true, chosen: GREEN }),
      swatchState({ pv: pv(GREEN, job('running')), busy: true, chosen: GREEN })]) {
      expect(st).toMatchObject({ tick: GREEN, making: GREEN, picture: null, locked: true });
      expect(swatchTap(st, NAVY, true)).toBe('none');                         // before T-137 the tick moved to navy
    }
  });
  it('done, picture still loading (busy): still locked, the tick on the picture\'s colour', () => {
    const st = swatchState({ pv: pv(GREEN, job('done')), busy: true, chosen: NAVY });
    expect(st).toMatchObject({ tick: GREEN, picture: GREEN, locked: true });
    expect(swatchTap(st, NAVY, true)).toBe('none');
  });
});

describe('a tap after the result', () => {
  const st = swatchState({ pv: pv(GREEN, job('done')), busy: false, chosen: NAVY });
  it('the tick is the picture\'s colour, whatever was picked before', () => {
    expect(st).toMatchObject({ tick: GREEN, picture: GREEN, making: null, locked: false });
  });
  it('another colour starts its render (one tap, one result); the picture\'s own colour does nothing', () => {
    expect(swatchTap(st, NAVY, true)).toBe('render');
    expect(swatchTap(st, GREEN, true)).toBe('none');
    expect(swatchTap(st, GREEN.toLowerCase(), true)).toBe('none');
  });
  it('a photo that can\'t be painted now (no map, renders off): the tick never leaves the picture', () => {
    expect(swatchTap(st, NAVY, false)).toBe('none');
    const fresh = swatchState({ pv: undefined, busy: false, chosen: GREEN });
    expect(swatchTap(fresh, NAVY, false)).toBe('pick');                       // no picture yet: only the pick
  });
  it('a refused render: no painted picture, the tick back on the carpenter\'s pick', () => {
    expect(swatchState({ pv: pv(NAVY, null, { reason: 'DAILY_LIMIT' }), busy: false, chosen: GREEN }))
      .toMatchObject({ tick: GREEN, picture: null, making: null, locked: false });
  });
});

describe('reopen / switch photo', () => {
  const lr: LatestRender = { job_id: 'old', color: CREAM, finished_at: '2026-12-26T09:00:00Z', map_version: 3 } as LatestRender;
  it('reopen: the engine\'s latest preview is the picture; the tick is its colour, not the job\'s start colour', () => {
    const seeded = seedPreview(undefined, 'a', lr);
    expect(swatchState({ pv: seeded, busy: false, chosen: GREEN })).toMatchObject({ tick: CREAM, picture: CREAM });
  });
  it('switch to a photo with no preview: the tick is that photo\'s start colour, not the other photo\'s pick', () => {
    expect(swatchState({ pv: undefined, busy: false, chosen: GREEN })).toMatchObject({ tick: GREEN, picture: null });
  });
  it('switch to a photo with its own preview: its colour', () => {
    expect(swatchState({ pv: pv(NAVY, job('done', 'b1')), busy: false, chosen: GREEN }).tick).toBe(NAVY);
  });
});

describe('on the shell store: one tap, one result', () => {
  it('a tap during a render changes nothing; the picture comes back in the colour asked; a tap after it paints that colour', async () => {
    let release!: () => void;
    const gate = new Promise<void>((r) => { release = r; });
    const asked: string[] = [];
    const kv = new Map<string, string>();
    const st = createShellStore({
      client: {
        render: async (id: string, rid: string, color: string) => { asked.push(color); if (asked.length === 1) await gate; return job('queued', `j-${rid}`); },
        job: async (jid: string) => job('done', jid),
      } as unknown as CloudClient,
      kv: { get: (k) => kv.get(k) ?? null, set: (k, v) => void kv.set(k, v), del: (k) => void kv.delete(k) },
      uuid: (() => { let n = 0; return () => `r${++n}`; })(), sleep: async () => {}, pollMs: 0,
    });
    const view = (busy: boolean) => swatchState({ pv: st.getState().previews.a, busy, chosen: GREEN });
    const first = st.getState().preview('a', GREEN);
    // during the render: locked, ticked green; the screen sends nothing for a navy tap
    expect(view(true)).toMatchObject({ tick: GREEN, making: GREEN, locked: true });
    expect(swatchTap(view(true), NAVY, true)).toBe('none');
    release();
    await first;
    expect(view(false)).toMatchObject({ tick: GREEN, picture: GREEN, locked: false });   // the picture = the tick
    // after it: a navy tap starts navy's render, and only that one
    expect(swatchTap(view(false), NAVY, true)).toBe('render');
    await st.getState().preview('a', NAVY);
    expect(asked).toEqual([GREEN, NAVY]);
    expect(view(false)).toMatchObject({ tick: NAVY, picture: NAVY });
  });
});

describe('the screen (wiring)', () => {
  const code = (readFileSync(new URL('../ui/shell/Preview.tsx', import.meta.url), 'utf8') as string).replace(/\r\n/g, '\n');
  it('swatches use the rules: locked, ticked by the picture, a tap through swatchTap; the colour is named', () => {
    expect(code).toContain('disabled={sw.locked}');
    expect(code).toContain('const on = sw.tick === c.toUpperCase();');
    expect(code).toContain('onClick={() => tapSwatch(c)}');
    expect(code).toContain("t('shell.preview.pictureColour'");
    expect(code).toContain("t('shell.preview.makingColour'");
    expect(code).toContain('onClick={() => makePreview(sw.tick)}');           // "Make preview" paints the ticked colour
    expect(code).not.toMatch(/s\.preview\(photo, color\)/);                    // never the stale local pick
  });
});
