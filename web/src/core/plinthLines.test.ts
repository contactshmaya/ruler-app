// T-029: maps with the engine's plinth lines (server/engine/plinth.py T9e: PLn_t / PLn_b / PLn_l / PLn_r and one shared
// corner line, named after the plinth that made it) load, render and save with every name intact. Synthetic map only.
import { describe, expect, it } from 'vitest';
import js from '../../../schema/map.schema.json';
import type { Api, MapSource } from './api';
import { quads, usedLines } from './geom';
import { isPlinthRuleLine, plinthRuleLines } from './plinthLines';
import { joinCollinear } from './rows';
import { parseMap, type MapSpec } from './schema';
import { createEditorStore } from './store';

// two base doors on wall A; plinth PL1 under them, PL2 on wall B; the corner line PL1_r is PL2's left side too
const MAP: MapSpec = {
  lines: {
    T: [[0, 100], [400, 100]], B: [[0, 300], [400, 300]],
    V0: [[0, 0], [0, 400]], V1: [[200, 0], [200, 400]], V2: [[400, 0], [400, 400]],
    PL1_t: [[0, 300.5], [400, 300.5]], PL1_b: [[0, 330], [400, 330]],
    PL1_l: [[0, 300], [0, 330]], PL1_r: [[400, 300.5], [404, 331]],
    PL2_t: [[400, 300.5], [600, 290]], PL2_b: [[404, 331], [600, 318]], PL2_r: [[600, 290], [600, 318]],
  },
  fronts: [
    { id: 'F1', type: 'front', kind: 'door', group: 'B', sides: ['T', 'V1', 'B', 'V0'] },
    { id: 'F2', type: 'front', kind: 'door', group: 'B', sides: ['T', 'V2', 'B', 'V1'] },
    { id: 'PL1', type: 'plinth', kind: 'plinth', plinth: 'auto', group: 'B', run: 'PL1',
      sides: ['PL1_t', 'PL1_r', 'PL1_b', 'PL1_l'], source: 'plinth_rule T9e' },
    { id: 'PL2', type: 'plinth', kind: 'plinth', plinth: 'auto', group: 'B', run: 'PL2',
      sides: ['PL2_t', 'PL2_r', 'PL2_b', 'PL1_r'], source: 'plinth_rule T9e' },
  ],
} as MapSpec;
const PL_LINES = ['PL1_b', 'PL1_l', 'PL1_r', 'PL1_t', 'PL2_b', 'PL2_r', 'PL2_t'];

function fakeApi(base: MapSource) {
  const saved: MapSpec[] = [];
  const api = {
    kitchens: async () => [{ id: 'k1', maps: [base], edits: [] }],
    photoUrl: () => '',
    getMap: async () => structuredClone(MAP),
    saveMap: async (_k: string, _b: MapSource, m: MapSpec) => { saved.push(structuredClone(m)); },
    log: async () => {},
    feedback: async () => {},
    history: async () => [],
    getSet: async () => ({ path: 'C:/a', name: 'a', kitchens: 1, recent: [] }),
  } as unknown as Api;
  return { api, saved };
}

function keptIntact(m: MapSpec) {
  for (const n of PL_LINES) expect(m.lines[n], n).toEqual(MAP.lines[n]);
  for (const id of ['PL1', 'PL2']) {
    const want = MAP.fronts.find((f) => f.id === id)!;
    const got = m.fronts.find((f) => f.id === id)!;
    expect(got.sides).toEqual(want.sides);
    for (const k of ['type', 'kind', 'plinth', 'run', 'source', 'group'] as const)
      expect((got as Record<string, unknown>)[k], `${id}.${k}`).toEqual((want as Record<string, unknown>)[k]);
  }
}

describe('engine plinth lines (T-029)', () => {
  it('names: PLn_t / _b / _l / _r only', () => {
    for (const n of PL_LINES) expect(isPlinthRuleLine(n)).toBe(true);
    for (const n of ['PL1', 'PL_t', 'PL1_x', 'E1', 'xPL1_t', 'PL1_tt', 'B']) expect(isPlinthRuleLine(n)).toBe(false);
    expect(plinthRuleLines(MAP)).toEqual(PL_LINES);
  });

  it('the map checks (Zod and the JSON Schema) take them, extra engine fields kept', () => {
    const r = parseMap(structuredClone(MAP));
    expect(r.ok).toBe(true);
    if (r.ok) expect(r.map).toEqual(MAP);
    // line names are free in the JSON Schema (no name pattern); fronts allow the engine's own keys (plinth, run, source)
    expect((js.properties.lines as Record<string, unknown>).propertyNames).toBeUndefined();
    expect((js.properties.fronts.items as Record<string, unknown>).additionalProperties).toBeUndefined();
  });

  it('they render: both plinths get a closed quad, the corner line is shared, every line is drawn', () => {
    const qs = quads(MAP);
    for (const id of ['PL1', 'PL2']) {
      const q = qs.get(id)!;
      expect(q).toHaveLength(4);
      for (const [x, y] of q) expect(Number.isFinite(x) && Number.isFinite(y)).toBe(true);
    }
    // PL1's top-right corner is PL2's top-left corner (one corner line)
    const a = qs.get('PL1')![1]!, b = qs.get('PL2')![0]!;
    expect(Math.hypot(a[0] - b[0], a[1] - b[1])).toBeLessThan(1e-6);
    expect(usedLines(MAP).filter(isPlinthRuleLine).sort()).toEqual(PL_LINES);   // what draw.ts draws
  });

  it('agent map: edit another part, save – the plinth lines and parts are kept as they were', async () => {
    const { api, saved } = fakeApi('agent');
    const s = createEditorStore(api, () => 0);
    await s.getState().loadKitchens();
    await s.getState().open('k1', 'agent');
    keptIntact(s.getState().map!);
    s.getState().selectFront('F1');
    s.getState().setKind('drawer');
    await new Promise((r) => setTimeout(r, 0));
    expect(saved.length).toBe(1);
    expect(saved[0]!.fronts.find((f) => f.id === 'F1')!.kind).toBe('drawer');
    keptIntact(saved[0]!);
  });

  it('"best" map: joining collinear sides on open never swallows a plinth line', async () => {
    // PL1_t lies 0.5 px from the doors' bottom line B: joinCollinear would join them without the T-029 rule
    expect(joinCollinear(MAP).map.lines.PL1_t).toEqual(MAP.lines.PL1_t);
    const { api, saved } = fakeApi('best');
    const s = createEditorStore(api, () => 0);
    await s.getState().loadKitchens();
    await s.getState().open('k1', 'best');
    s.getState().selectFront('F2');
    s.getState().setKind('drawer');
    await new Promise((r) => setTimeout(r, 0));
    expect(saved.length).toBe(1);
    keptIntact(saved[0]!);
  });
});
