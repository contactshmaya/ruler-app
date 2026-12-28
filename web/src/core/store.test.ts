import { describe, expect, it } from 'vitest';
import type { Api, MapSource } from './api';
import type { MapSpec } from './schema';
import { createEditorStore, whenSaved } from './store';
import { startDrag } from './drag';
import { rowGuess } from './openings';
import { rowCodes } from './quoteFlow';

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
  const logged: object[] = [];
  const api: Api = {
    kitchens: async () => [{ id: 'k1', maps: ['agent'] as MapSource[], edits: [] }],
    photoUrl: () => '',
    getMap: async () => structuredClone(MAP),
    saveMap: async (_k, _b, m) => { saved.push(m); },
    log: async (_k, _b, ev) => { logged.push(...ev); },
    feedback: async (n) => { logged.push(n); },
    history: async () => [],
    getSet: async () => ({ path: 'C:/a', name: 'a', kitchens: 1, recent: [] }),
    openSet: async (path: string) => ({ path, name: 'b', kitchens: 1, recent: [path], made_maps: 2 }),
    browse: async (path: string) => ({ path, parent: null, dirs: [] }),
    // I18: the corrector turns V1 upright, keeps V2 (photo disagrees)
    straighten: async () => ({
      ms: 1, engine: 'T7',
      lines: {
        V1: { line: [[200, 0], [200, 400]], action: 'suggest_unconfirmed', apply: true, shift_px: 0 },
        V2: { line: [[400, 0], [401, 400]], action: 'flag_photo_disagrees', apply: false, shift_px: null },
        V0: { line: [[0, 0], [0, 400]], action: 'ok', apply: true, shift_px: null },
      },
    }),
    // the "photo" says the top edge is at y = 98
    snap: async (_k, _m, names) => ({
      ms: 1, engine: 'T7',
      lines: Object.fromEntries(names.map((n) => [n, { line: [[0, 98], [600, 98]], action: 'moved', shift_px: [0, 0] }])),
    }),
  } as Api;
  return { api, saved, logged };
}

describe('editor store', () => {
  it('drag + snap: map updated, saved, logged with times and px moved; undo restores', async () => {
    let t = 10_000;
    const { api, saved, logged } = fakeApi();
    const s = createEditorStore(api, () => t);
    await s.getState().loadKitchens();
    await s.getState().open('k1', 'agent');
    t += 4000;
    const d = startDrag(s.getState().map!, 'T', 0.5, true)!;
    await s.getState().finishDrag(d, [0, 5]);
    await new Promise((r) => setTimeout(r, 0));
    expect(s.getState().map!.lines.T).toEqual([[0, 98], [600, 98]]);
    expect(saved.length).toBe(1);
    const drag = logged.find((e) => (e as { op: string }).op === 'drag') as Record<string, unknown>;
    expect(drag.dt_ms).toBe(4000);
    expect((drag.moved_px as Record<string, number>).T).toBeCloseTo(2, 6);
    expect((drag.detail as Record<string, unknown>).hand_px).toEqual({ T: 5 });
    s.getState().undo();
    expect(s.getState().map!.lines.T).toEqual([[0, 100], [600, 100]]);
  });

  it('split, type change, join and delete each make one logged edit', async () => {
    const { api, logged } = fakeApi();
    const s = createEditorStore(api, () => 0);
    await s.getState().loadKitchens();
    await s.getState().open('k1', 'agent');
    s.getState().selectFront('U1');
    s.getState().split('h');
    s.getState().setKind('drawer');
    s.getState().joinWith('U1.2');
    s.getState().remove();
    await new Promise((r) => setTimeout(r, 0));
    expect(logged.map((e) => (e as { op: string }).op)).toEqual(['open', 'split', 'type', 'join', 'delete']);
    expect(s.getState().map!.fronts.map((f) => f.id)).toEqual(['U2']);
  });

  it('server down: edits are kept, nothing is lost, and they are sent when it is back', async () => {
    const { api, saved, logged } = fakeApi();
    let down = false;
    const realSave = api.saveMap;
    api.saveMap = async (...a) => { if (down) throw new Error('down'); return realSave(...a); };
    const s = createEditorStore(api, () => 0);
    await s.getState().loadKitchens();
    await s.getState().open('k1', 'agent');
    down = true;
    s.getState().selectFront('U1');
    s.getState().setKind('drawer');
    s.getState().setKind('panel');
    await new Promise((r) => setTimeout(r, 0));
    expect(s.getState().saveState).toBe('error');
    expect(s.getState().unsaved).toBe(2);
    down = false;
    s.getState().retrySave();
    await new Promise((r) => setTimeout(r, 0));
    expect(s.getState().saveState).toBe('saved');
    expect(s.getState().unsaved).toBe(0);
    expect(s.getState().message?.code).toBe('info.saveRecovered');
    expect(saved.map((m) => m.fronts.find((f) => f.id === 'U1')!.kind)).toEqual(['drawer', 'panel']);   // every version, in order
    expect(logged.map((e) => (e as { op: string }).op)).toEqual(['open', 'type', 'type']);       // every event, once
  });

  it('undo goes back many steps, and past a reload (saved versions come back from the server)', async () => {
    const { api } = fakeApi();
    const versions: MapSpec[] = [];
    for (let i = 0; i < 260; i++) {
      const m = structuredClone(MAP);
      m.lines.T = [[0, 100 + i], [600, 100 + i]];
      versions.push(m);
    }
    api.kitchens = async () => [{ id: 'k1', maps: ['agent'], edits: ['agent'] }];
    api.getMap = async () => structuredClone(versions[versions.length - 1]!);
    api.history = async () => structuredClone(versions);
    const s = createEditorStore(api, () => 0);
    await s.getState().loadKitchens();
    await s.getState().open('k1', 'agent');
    expect(s.getState().fromEdit).toBe(true);
    expect(s.getState().past.length).toBe(259);               // the newest version is the map itself
    for (let i = 0; i < 259; i++) s.getState().undo();
    expect(s.getState().map!.lines.T).toEqual([[0, 100], [600, 100]]);
    expect(s.getState().past.length).toBe(0);
  });

  it('finish can be undone: reopen clears the mark and is logged; editing works throughout', async () => {
    const { api, logged } = fakeApi();
    const s = createEditorStore(api, () => 1000);
    await s.getState().loadKitchens();
    await s.getState().open('k1', 'agent');
    s.getState().finish(true);
    expect(s.getState().finished).toBe(true);
    s.getState().selectFront('U1');
    s.getState().setKind('drawer');                                   // still editable after finish
    expect(s.getState().map!.fronts[0]!.kind).toBe('drawer');
    s.getState().reopen();
    expect(s.getState().finished).toBe(false);
    await new Promise((r) => setTimeout(r, 0));
    expect((logged as { op: string }[]).map((e) => e.op)).toContain('reopen');
  });

  it('D-77: the owner check mark is saved with the map and removed by any later edit', async () => {
    const { api, saved } = fakeApi();
    const s = createEditorStore(api, () => Date.UTC(2026, 11, 6));
    await s.getState().loadKitchens();
    await s.getState().open('k1', 'agent');
    s.getState().setOwnerChecked(true);
    expect(s.getState().map!.owner_checked).toBe('2026-12-06T00:00:00.000Z');
    s.getState().selectFront('U1');
    s.getState().setKind('drawer');
    expect(s.getState().map!.owner_checked).toBeUndefined();
    expect(s.getState().message?.code).toBe('info.uncheckedByEdit');
    await new Promise((r) => setTimeout(r, 0));
    expect(saved[saved.length - 1]!.owner_checked).toBeUndefined();
  });

  it('I18: straighten applies the turned lines in one undo step and says how many were kept', async () => {
    const { api } = fakeApi();
    const s = createEditorStore(api, () => 1000);
    await s.getState().loadKitchens();
    await s.getState().open('k1', 'agent');
    const before = s.getState().map!;
    await s.getState().straighten();
    expect(s.getState().map!.lines.V1).toEqual([[200, 0], [200, 400]]);
    expect(s.getState().map!.lines.V2).toEqual(before.lines.V2);
    expect(s.getState().message).toEqual({ code: 'info.straightened', params: { n: 1, kept: 1 } });
    s.getState().undo();
    expect(s.getState().map).toEqual(before);
  });

  it('T-156 r5: while straighten waits it says so; cancel leaves the map unchanged and ignores the late answer', async () => {
    const { api } = fakeApi();
    let answer!: (r: Awaited<ReturnType<typeof api.straighten>>) => void;
    const real = api.straighten;
    api.straighten = (k, m) => new Promise((res) => { answer = res; void k; void m; });
    const s = createEditorStore(api, () => 1000);
    await s.getState().loadKitchens();
    await s.getState().open('k1', 'agent');
    const before = s.getState().map!;
    const pending = s.getState().straighten();
    expect(s.getState().straightening).toBe(true);
    expect(s.getState().busy).toBe(true);
    s.getState().cancelStraighten();
    expect(s.getState()).toMatchObject({ straightening: false, busy: false, message: { code: 'info.straightenCancelled' } });
    answer(await real('k1', before));
    await pending;
    expect(s.getState().map).toBe(before);
    expect(s.getState().past.length).toBe(0);
    expect(s.getState().message).toEqual({ code: 'info.straightenCancelled' });
  });

  it('T-156 r5: a straighten answer for a map that was closed (another one opened) changes nothing', async () => {
    const { api } = fakeApi();
    let answer!: (r: Awaited<ReturnType<typeof api.straighten>>) => void;
    const real = api.straighten;
    api.straighten = () => new Promise((res) => { answer = res; });
    const s = createEditorStore(api, () => 1000);
    await s.getState().loadKitchens();
    await s.getState().open('k1', 'agent');
    const pending = s.getState().straighten();
    await s.getState().open('k1', 'hand');
    const opened = s.getState().map!;
    expect(s.getState().straightening).toBe(false);
    answer(await real('k1', opened));
    await pending;
    expect(s.getState().map).toBe(opened);
    expect(s.getState().past.length).toBe(0);
  });

  it('T-009d: W / B on the guessed row is one saved, logged undo step; the codes follow it, undo brings the guess back', async () => {
    const { api, saved, logged } = fakeApi();
    const s = createEditorStore(api, () => 1000);
    await s.getState().loadKitchens();
    await s.getState().open('k1', 'agent');
    const before = s.getState().map!;
    expect(rowGuess(before)).toEqual({ ids: ['U1', 'U2'], type: 'W', set: false });   // one plain row: guessed W
    expect([...rowCodes(before).values()]).toEqual(['W1', 'W2']);
    s.getState().setRowType('B');
    const m = s.getState().map!;
    expect(m.row_override).toBe('B');
    expect(rowGuess(m)).toEqual({ ids: ['U1', 'U2'], type: 'B', set: true });           // the note goes
    expect([...rowCodes(m).values()]).toEqual(['B1', 'B2']);
    expect(s.getState().past).toHaveLength(1);
    expect(await whenSaved(s)).toBe(true);
    expect(saved[saved.length - 1]!.row_override).toBe('B');                          // kept over a reload
    expect(logged.at(-1)).toMatchObject({ op: 'row', detail: { row_override: 'B', from: null } });
    s.getState().setRowType('B');                                                      // nothing changes: no step
    expect(s.getState().past).toHaveLength(1);
    s.getState().undo();
    expect(s.getState().map).toEqual(before);
    expect(rowGuess(s.getState().map!)!.set).toBe(false);
    await whenSaved(s);
    expect(saved[saved.length - 1]!.row_override).toBeUndefined();
    s.getState().redo();
    expect(s.getState().map!.row_override).toBe('B');
    s.getState().setRowType('W');                                                      // confirming W also sets it
    expect(rowGuess(s.getState().map!)).toEqual({ ids: ['U1', 'U2'], type: 'W', set: true });
    // the measurer's tab has no openings gate for this: it works with openingsBy null too (a code, no money, D-146)
    expect(s.getState().openingsBy).toBeNull();
  });

  it('T-009d: a map with a floor cue or row groups has no guessed row; W / B does nothing there', async () => {
    const { api } = fakeApi();
    api.getMap = async () => ({ ...structuredClone(MAP), fronts: MAP.fronts.map((f) => ({ ...f, group: 'B' })) });
    const s = createEditorStore(api, () => 1000);
    await s.getState().loadKitchens();
    await s.getState().open('k1', 'agent');
    expect(rowGuess(s.getState().map!)).toBeNull();
    s.getState().setRowType('B');
    expect(s.getState().map!.row_override).toBeUndefined();
    expect(s.getState().past).toHaveLength(0);
    const drawer = { ...structuredClone(MAP), fronts: MAP.fronts.map((f, i) => ({ ...f, kind: i ? 'door' : 'drawer' })) };
    expect(rowGuess(drawer)).toBeNull();                                               // a drawer is a floor cue
    expect([...rowCodes(drawer).values()]).toEqual(['B1', 'B2']);
  });

  it('a kitchen with only a hand map opens it, even when the last kind used was agent', async () => {
    const { api } = fakeApi();
    const asked: string[] = [];
    api.kitchens = async () => [{ id: 'own', maps: ['hand'], edits: [] }];
    api.getMap = async (_k, b) => { asked.push(b); return { lines: {}, fronts: [] }; };
    const s = createEditorStore(api, () => 0);
    await s.getState().loadKitchens();
    await s.getState().open('own', 'agent');
    expect(asked).toEqual(['hand']);
    expect(s.getState().base).toBe('hand');
    expect(s.getState().map).toEqual({ lines: {}, fronts: [] });
  });
});

describe('open another folder (D-84)', () => {
  it('opens, closes the map and says how many empty maps were made', async () => {
    const { api } = fakeApi();
    const s = createEditorStore(api, () => 0);
    await s.getState().loadKitchens();
    expect(s.getState().setInfo?.name).toBe('a');
    await s.getState().open('k1', 'agent');
    expect(await s.getState().openSet('C:/b')).toBe(true);
    expect(s.getState().map).toBeNull();
    expect(s.getState().setInfo?.path).toBe('C:/b');
    expect(s.getState().message).toEqual({ code: 'info.setOpened', params: { name: 'b', n: 1, made: 2 } });
  });

  it('refuses while edits are not saved', async () => {
    const { api } = fakeApi();
    api.saveMap = async () => { throw new Error('down'); };
    const s = createEditorStore(api, () => 0);
    await s.getState().loadKitchens();
    await s.getState().open('k1', 'agent');
    s.getState().setKind('drawer');
    s.getState().selectFront('U1');
    s.getState().setKind('drawer');
    expect(await s.getState().openSet('C:/b')).toBe(false);
    expect(s.getState().message?.code).toBe('error.setUnsaved');
    expect(s.getState().setInfo?.path).toBe('C:/a');
  });
});
