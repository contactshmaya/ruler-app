// T-023 r2 (D-177): the carpenter's "finish" is stored on the map as `carpenter_checked` (ISO time) and cleared by any
// edit, like the owner's mark; either mark lets "align fronts" run (core/straighten.ts mapCheckOf, server stub).
import { describe, expect, it } from 'vitest';
import type { Api, MapSource } from './api';
import { MapSchema, type MapSpec } from './schema';
import { createEditorStore, finishedNow } from './store';
import { mapCheckOf } from './straighten';

const MAP: MapSpec = {
  lines: {
    T: [[0, 100], [600, 100]], B: [[0, 300], [600, 300]],
    V0: [[0, 0], [0, 400]], V1: [[200, 0], [200, 400]], V2: [[400, 0], [400, 400]],
  },
  fronts: [
    { id: 'U1', type: 'front', kind: 'door', sides: ['T', 'V1', 'B', 'V0'] },
    { id: 'U2', type: 'front', kind: 'door', sides: ['T', 'V2', 'B', 'V1'] },
  ],
};

function fakeApi(start: MapSpec = MAP) {
  const saved: MapSpec[] = [];
  const logged: { op: string }[] = [];
  const api = {
    kitchens: async () => [{ id: 'k1', maps: ['agent'] as MapSource[], edits: [] }],
    photoUrl: () => '',
    getMap: async () => structuredClone(start),
    saveMap: async (_k: string, _b: string, m: MapSpec) => { saved.push(structuredClone(m)); },
    log: async (_k: string, _b: string, ev: { op: string }[]) => { logged.push(...ev); },
    feedback: async () => {},
    history: async () => [],
  } as unknown as Api;
  return { api, saved, logged };
}

const T0 = Date.UTC(2026, 11, 19, 10);
const tick = () => new Promise((r) => setTimeout(r, 0));

describe('carpenter_checked (D-177, T-023 r2)', () => {
  it('finish stores the mark on the map and saves it (no undo step); the map still passes the schema', async () => {
    const { api, saved, logged } = fakeApi();
    const s = createEditorStore(api, () => T0);
    await s.getState().loadKitchens();
    await s.getState().open('k1', 'agent');
    const past = s.getState().past.length;
    s.getState().finish(true);                                          // forced (returns the parts still open)
    expect(s.getState().map!.carpenter_checked).toBe('2026-12-19T10:00:00.000Z');
    expect(finishedNow(s.getState())).toBe(true);
    expect(s.getState().past.length).toBe(past);
    await tick();
    expect(saved[saved.length - 1]!.carpenter_checked).toBe('2026-12-19T10:00:00.000Z');
    expect(logged.map((e) => e.op)).toContain('finish');
    expect(MapSchema.safeParse(s.getState().map).success).toBe(true);
    expect(mapCheckOf({ version: 2, map: s.getState().map })).toEqual({ version: 2, checked: true });
  });

  it('any edit clears the mark (saved without it); "finished" is shown only while the mark is there; finish again', async () => {
    const { api, saved } = fakeApi();
    const s = createEditorStore(api, () => T0);
    await s.getState().loadKitchens();
    await s.getState().open('k1', 'agent');
    s.getState().finish(true);
    s.getState().selectFront('U1');
    s.getState().setKind('drawer');
    expect(s.getState().map!.carpenter_checked).toBeUndefined();
    expect(finishedNow(s.getState())).toBe(false);
    await tick();
    expect(saved[saved.length - 1]!.carpenter_checked).toBeUndefined();
    expect(mapCheckOf({ version: 3, map: s.getState().map })).toEqual({ version: 3, checked: false });
    s.getState().finish(true);
    expect(s.getState().map!.carpenter_checked).toBeTruthy();
  });

  it('reopen clears the mark and saves the map without it', async () => {
    const { api, saved, logged } = fakeApi();
    const s = createEditorStore(api, () => T0);
    await s.getState().loadKitchens();
    await s.getState().open('k1', 'agent');
    s.getState().finish(true);
    s.getState().reopen();
    expect(s.getState().finished).toBe(false);
    expect(s.getState().map!.carpenter_checked).toBeUndefined();
    await tick();
    expect(saved[saved.length - 1]!.carpenter_checked).toBeUndefined();
    expect(logged.map((e) => e.op)).toContain('reopen');
  });

  it('a map opened with the mark opens as finished', async () => {
    const { api } = fakeApi({ ...MAP, carpenter_checked: '2026-12-18T09:00:00.000Z' });
    const s = createEditorStore(api, () => T0);
    await s.getState().loadKitchens();
    await s.getState().open('k1', 'agent');
    expect(finishedNow(s.getState())).toBe(true);
  });

  it('the owner\'s mark and the carpenter\'s are independent; either one counts as checked for aligning', () => {
    expect(mapCheckOf({ version: 1, map: { ...MAP, carpenter_checked: 't' } }).checked).toBe(true);
    expect(mapCheckOf({ version: 1, map: { ...MAP, owner_checked: 't' } }).checked).toBe(true);
    expect(mapCheckOf({ version: 1, map: MAP }).checked).toBe(false);
  });
});
