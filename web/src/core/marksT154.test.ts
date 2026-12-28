// T-154 (rulebook a2): the owner's mark (`owner_checked`, D-77) and the carpenter's (`carpenter_checked`, D-177) are
// cleared by every change of the map, not only by `commit`: a drag, an undo and a redo too. Those paths also keep the
// owner's 12-12 rule "a plinth is always behind the fronts over it". Undo / redo of the check itself still works.
// Synthetic maps only.
import { describe, expect, it } from 'vitest';
import type { Api, MapSource } from './api';
import type { MapSpec } from './schema';
import { startDrag } from './drag';
import { createEditorStore } from './store';

// two doors (rows T..B), a plinth strip under them that does not touch them yet (PT..PB)
const MAP: MapSpec = {
  lines: {
    T: [[0, 100], [600, 100]], B: [[0, 300], [600, 300]],
    V0: [[0, 0], [0, 400]], V1: [[200, 0], [200, 400]], V2: [[400, 0], [400, 400]],
    PT: [[0, 320], [600, 320]], PB: [[0, 360], [600, 360]],
  },
  fronts: [
    { id: 'U1', type: 'front', kind: 'door', sides: ['T', 'V1', 'B', 'V0'] },
    { id: 'U2', type: 'front', kind: 'door', sides: ['T', 'V2', 'B', 'V1'] },
    { id: 'P1', type: 'plinth', kind: 'plinth', sides: ['PT', 'V2', 'PB', 'V0'] },
  ],
};
const OWNER = '2026-12-06T00:00:00.000Z';
const CARP = '2026-12-06T00:05:00.000Z';

function fakeApi(current: MapSpec = MAP, history: MapSpec[] = []) {
  const saved: MapSpec[] = [];
  const logged: { op: string; detail?: Record<string, unknown> }[] = [];
  const api = {
    kitchens: async () => [{ id: 'k1', maps: ['hand'] as MapSource[], edits: history.length ? ['hand'] : [] }],
    photoUrl: () => '',
    getMap: async () => structuredClone(current),
    saveMap: async (_k: string, _b: string, m: MapSpec) => { saved.push(structuredClone(m)); },
    log: async (_k: string, _b: string, ev: { op: string }[]) => { logged.push(...ev); },
    feedback: async () => {},
    history: async () => structuredClone(history),
    getSet: async () => null,
  } as unknown as Api;
  return { api, saved, logged };
}

const tick = () => new Promise((r) => setTimeout(r, 0));
const marked = (m: MapSpec): MapSpec => ({ ...structuredClone(m), owner_checked: OWNER, carpenter_checked: CARP });
const plinthBehind = (m: MapSpec) => m.fronts.find((f) => f.id === 'P1')!.behind ?? [];

async function opened(current: MapSpec = MAP, history: MapSpec[] = []) {
  const f = fakeApi(current, history);
  const s = createEditorStore(f.api, () => Date.UTC(2026, 11, 6));
  await s.getState().loadKitchens();
  await s.getState().open('k1', 'hand');
  s.getState().set({ snapOn: false });               // the hand drag as it is, no photo snap
  return { s, ...f };
}

describe('T-154: every change of the map clears the checked marks', () => {
  it('a drag after the marks clears both, says so, and saves the map without them', async () => {
    const { s, saved } = await opened(marked(MAP));
    expect(s.getState().map!.owner_checked).toBe(OWNER);
    const d = startDrag(s.getState().map!, 'T', 0.5, true)!;
    await s.getState().finishDrag(d, [0, 4]);
    await tick();
    const m = s.getState().map!;
    expect(m.lines.T!.map((p) => p[1])).toEqual([104, 104]);
    expect(m.owner_checked).toBeUndefined();
    expect(m.carpenter_checked).toBeUndefined();
    expect(s.getState().message?.code).toBe('info.uncheckedByEdit');
    expect(saved[saved.length - 1]!.owner_checked).toBeUndefined();
    expect(saved[saved.length - 1]!.carpenter_checked).toBeUndefined();
  });

  it('a drag applies the plinth-behind rule (doors dragged over the plinth: the plinth goes behind them)', async () => {
    const { s, saved, logged } = await opened();
    expect(plinthBehind(s.getState().map!)).toEqual([]);
    const d = startDrag(s.getState().map!, 'B', 0.5, true)!;
    await s.getState().finishDrag(d, [0, 30]);              // B to y 330: both doors now cover the plinth's top
    await tick();
    expect(plinthBehind(s.getState().map!)).toEqual(['U1', 'U2']);
    expect(plinthBehind(saved[saved.length - 1]!)).toEqual(['U1', 'U2']);
    const drag = logged.find((e) => e.op === 'drag')!;
    expect(drag.detail!.plinth_behind).toEqual(['P1<U1', 'P1<U2']);
  });

  it('undo of a drag made after the check does not bring the mark back on other geometry', async () => {
    const { s, saved } = await opened();
    s.getState().setOwnerChecked(true);
    s.getState().finish(true);
    const d = startDrag(s.getState().map!, 'T', 0.5, true)!;
    await s.getState().finishDrag(d, [0, 4]);
    s.getState().undo();                                     // back to the checked lines, but the map changed twice
    await tick();
    const m = s.getState().map!;
    expect(m.lines.T).toEqual([[0, 100], [600, 100]]);
    expect(m.owner_checked).toBeUndefined();
    expect(m.carpenter_checked).toBeUndefined();
    expect(saved[saved.length - 1]!.owner_checked).toBeUndefined();
  });

  it('undo after a reload onto a marked older version (the sh07 / hp04 case) comes back unmarked', async () => {
    const older = marked(MAP);
    const now = structuredClone(MAP);
    now.lines.T = [[0, 104], [600, 104]];
    const { s, saved } = await opened(now, [older, now]);
    expect(s.getState().past.length).toBe(1);
    s.getState().undo();
    await tick();
    expect(s.getState().map!.lines.T).toEqual([[0, 100], [600, 100]]);
    expect(s.getState().map!.owner_checked).toBeUndefined();
    expect(s.getState().map!.carpenter_checked).toBeUndefined();
    expect(saved[saved.length - 1]!.owner_checked).toBeUndefined();
  });

  it('redo onto a marked version with other geometry comes back unmarked', async () => {
    const older = structuredClone(MAP);
    const now = marked(MAP);
    now.lines.T = [[0, 104], [600, 104]];
    const { s, saved } = await opened(now, [older, now]);
    s.getState().undo();
    s.getState().redo();
    await tick();
    expect(s.getState().map!.lines.T).toEqual([[0, 104], [600, 104]]);
    expect(s.getState().map!.owner_checked).toBeUndefined();
    expect(s.getState().map!.carpenter_checked).toBeUndefined();
    expect(saved[saved.length - 1]!.owner_checked).toBeUndefined();
  });

  it('undo / redo apply the plinth-behind rule to the version they bring back', async () => {
    const older = structuredClone(MAP);
    older.lines.B = [[0, 330], [600, 330]];                 // doors over the plinth, but no behind mark (an old file)
    const { s, saved } = await opened(MAP, [older, MAP]);
    s.getState().undo();
    await tick();
    expect(plinthBehind(s.getState().map!)).toEqual(['U1', 'U2']);
    expect(plinthBehind(saved[saved.length - 1]!)).toEqual(['U1', 'U2']);
  });

  it('undo / redo of the check itself still work (only the mark changes, so it is kept)', async () => {
    const { s, saved } = await opened();
    s.getState().setOwnerChecked(true);
    s.getState().undo();
    expect(s.getState().map!.owner_checked).toBeUndefined();
    s.getState().redo();
    await tick();
    expect(s.getState().map!.owner_checked).toBe(OWNER);
    expect(saved[saved.length - 1]!.owner_checked).toBe(OWNER);
  });
});
