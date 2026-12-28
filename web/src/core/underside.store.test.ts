// T-149: the editor's underside cover actions (mark, depth, lighting, "Which doors?", "Mark it on the photo"): saved,
// logged as op 'underside', undoable. Synthetic map only (one row of two wall doors: the row is guessed W).
import { describe, expect, it } from 'vitest';
import type { Api, MapSource } from './api';
import type { MapSpec } from './schema';
import { createEditorStore, whenSaved } from './store';
import { stripPainted } from './underside';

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

function fakeApi() {
  const saved: MapSpec[] = [];
  const logged: { op?: string }[] = [];
  const api = {
    kitchens: async () => [{ id: 'k1', maps: ['agent'] as MapSource[], edits: [] }],
    photoUrl: () => '',
    getMap: async () => structuredClone(MAP),
    saveMap: async (_k: string, _b: string, m: MapSpec) => { saved.push(m); },
    log: async (_k: string, _b: string, ev: object[]) => { logged.push(...ev); },
    feedback: async () => undefined,
    history: async () => [],
  } as unknown as Api;
  return { api, saved, logged };
}

describe('T-149 editor: underside cover', () => {
  it('mark on, depth, lighting; a strip on the photo; "Which doors?"; undo – each saved and logged', async () => {
    const { api, saved, logged } = fakeApi();
    const s = createEditorStore(api, () => 1000);
    await s.getState().loadKitchens();
    await s.getState().open('k1', 'agent');
    s.getState().selectFront('U1');
    s.getState().setCover({ cover: true });
    expect(s.getState().map!.underside_covers).toEqual([{ fronts: ['U1', 'U2'], cover: true }]);
    s.getState().setCover({ depth_mm: 330, extra_work: true });
    expect(s.getState().map!.underside_covers).toEqual([{ fronts: ['U1', 'U2'], cover: true, depth_mm: 330, extra_work: true }]);
    s.getState().addUndersideStrip();
    const st = s.getState();
    const strip = st.selectedFront!;
    expect(st.map!.fronts.find((f) => f.id === strip)).toMatchObject({ type: 'underside', sides: ['B', 'V2', expect.any(String), 'V0'] });
    expect(st.map!.underside_covers![0]!.strip).toBe(strip);
    expect(stripPainted(st.map!, strip)).toBe(true);
    s.getState().setTool('doors');
    s.getState().toggleCoverFront('U2');                  // U2 leaves the cabinet (U1 stays)
    expect(s.getState().map!.underside_covers![0]!.fronts).toEqual(['U1']);
    s.getState().toggleCoverFront('U1');                  // never the last door
    expect(s.getState().map!.underside_covers![0]!.fronts).toEqual(['U1']);
    s.getState().undo();
    expect(s.getState().map!.underside_covers![0]!.fronts).toEqual(['U1', 'U2']);
    await whenSaved(s);
    expect(saved.length).toBeGreaterThan(0);
    expect(logged.filter((e) => e.op === 'underside').length).toBe(4);
  });

  it('a base-row or unknown part carries no mark', async () => {
    const { api } = fakeApi();
    const s = createEditorStore(api, () => 1000);
    await s.getState().loadKitchens();
    await s.getState().open('k1', 'agent');
    s.getState().selectFront(null);
    s.getState().setCover({ cover: true });
    expect(s.getState().map!.underside_covers).toBeUndefined();
  });
});
