// T-009d round 2 (Vera): the Openings tab and the Drawing tab's W / B share one editor store per photo, refreshed from
// the engine before use, so no tab saves an old copy of the map over another's edits. Fake engine, synthetic map.
import { describe, expect, it } from 'vitest';
import type { Api, MapSource } from './api';
import { createEditorRegistry } from './editorRegistry';
import type { MapSpec } from './schema';
import { createEditorStore, whenSaved } from './store';

const MAP: MapSpec = {   // one plain row of two doors, no row groups: the row is guessed
  lines: { T: [[0, 100], [600, 100]], B: [[0, 300], [600, 300]], V0: [[0, 0], [0, 400]], V1: [[200, 0], [200, 400]], V2: [[400, 0], [400, 400]] },
  fronts: [
    { id: 'U1', type: 'front', kind: 'door', sides: ['T', 'V1', 'B', 'V0'] },
    { id: 'U2', type: 'front', kind: 'door', sides: ['T', 'V2', 'B', 'V1'] },
  ],
};

function engine() {
  const db = { map: structuredClone(MAP) as MapSpec, saves: 0, reads: 0 };
  const api = {
    kitchens: async () => [{ id: 'p1', maps: ['agent'] as MapSource[], edits: [] }],
    photoUrl: () => '',
    getMap: async () => { db.reads += 1; return structuredClone(db.map); },
    saveMap: async (_k: string, _b: MapSource, m: MapSpec) => { db.saves += 1; db.map = structuredClone(m); },
    log: async () => {}, history: async () => [], feedback: async () => {},
    getSet: async () => { throw new Error('none'); },
  } as unknown as Api;
  return { db, api };
}

describe('editor registry (one store per photo for the quote tabs)', () => {
  it('edit in Openings, then W / B on the Drawing tab: both changes survive on the engine', async () => {
    const { db, api } = engine();
    const reg = createEditorRegistry(() => createEditorStore(api));
    const op = await reg.open('p1');                       // the Openings tab
    op.getState().startOpenings('carpenter', true);
    op.getState().selectFront('U1');
    op.getState().setOpening('hinge_right');
    const dr = await reg.open('p1');                       // the Drawing tab's tap: same store, refreshed after the save
    expect(dr).toBe(op);
    dr.getState().setRowType('B');
    expect(await whenSaved(dr)).toBe(true);
    expect(db.map.row_override).toBe('B');
    expect(db.map.fronts.find((f) => f.id === 'U1')).toMatchObject({ opening: 'hinge_right', opening_src: 'set' });
    const back = await reg.open('p1');                     // back on Openings: the override is there too
    expect(back.getState().map!.row_override).toBe('B');
    expect(back.getState().map!.fronts.find((f) => f.id === 'U1')!.opening).toBe('hinge_right');
  });

  it('a change made elsewhere (the map editor) is read before the W / B tap writes, never overwritten', async () => {
    const { db, api } = engine();
    const reg = createEditorRegistry(() => createEditorStore(api));
    await reg.open('p1');                                  // opened once (Openings visited)
    db.map = { ...db.map, no_plinth: true };               // the map editor saved meanwhile
    const st = await reg.open('p1');
    st.getState().setRowType('B');
    await whenSaved(st);
    expect(db.map).toMatchObject({ no_plinth: true, row_override: 'B' });
  });

  it('r3 (Vera): a tab change keeps the store and its undo when the engine has no newer version; W / B can be undone', async () => {
    const { db, api } = engine();
    let ext = false;                                       // a save made somewhere else (the map editor)
    const reg = createEditorRegistry(() => createEditorStore(api), async () => !ext);
    const dr = await reg.open('p1');                       // the Drawing tab's tap
    dr.getState().setRowType('B');
    await whenSaved(dr);
    const reads = db.reads;
    const op = await reg.open('p1');                       // over to Openings: nothing newer, nothing read again
    expect(db.reads).toBe(reads);
    expect(op.getState().past).toHaveLength(1);
    op.getState().undo();
    await whenSaved(op);
    expect(op.getState().map!.row_override).toBeUndefined();
    expect(db.map.row_override).toBeUndefined();
    op.getState().setRowType('B');
    await whenSaved(op);
    ext = true; db.map = { ...db.map, no_plinth: true };   // newer on the engine: read again (undo starts afresh)
    const again = await reg.open('p1');
    expect(db.reads).toBeGreaterThan(reads);
    expect(again.getState().map).toMatchObject({ no_plinth: true, row_override: 'B' });
  });

  it('a map that does not load is not kept; logout drops every store', async () => {
    const { api } = engine();
    let fail = true;
    const get = api.getMap;
    api.getMap = async (...a) => { if (fail) throw new Error('down'); return get(...a); };
    let made = 0;
    const reg = createEditorRegistry(() => { made += 1; return createEditorStore(api); });
    expect((await reg.open('p1')).getState().map).toBeNull();
    fail = false;
    expect((await reg.open('p1')).getState().map).not.toBeNull();
    expect(made).toBe(2);
    reg.clear();
    await reg.open('p1');
    expect(made).toBe(3);
  });
});
