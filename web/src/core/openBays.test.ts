// T-160 (D-245, D-69 I23; rulebook a5): an open bay the plinth rule carried the plinth under is a hint to confirm
// ("missing front?"), never a part. Answering changes only the hint's answer (no geometry); the answer is saved on the
// map, so it stays after a reload. Synthetic maps only.
import { describe, expect, it } from 'vitest';
import en from '../../messages/en.json';
import he from '../../messages/he.json';
import js from '../../../schema/map.schema.json';
import type { Api, MapSource } from './api';
import { openBayNear, openBayQuad, openBaysToCheck, setOpenBayAnswer } from './openBays';
import { parseMap, type MapSpec } from './schema';
import { createEditorStore, whenSaved } from './store';

const QUAD: [number, number][] = [[100, 200], [160, 200], [160, 300], [100, 300]];
const MAP: MapSpec = {
  lines: { T: [[0, 0], [900, 0]], B: [[0, 300], [900, 300]], L: [[0, 0], [0, 300]], C: [[100, 0], [100, 300]],
    P: [[0, 340], [900, 340]], R: [[900, 0], [900, 300]] },
  fronts: [
    { id: 'D', type: 'front', kind: 'door', sides: ['T', 'C', 'B', 'L'] },
    { id: 'PL1', type: 'plinth', kind: 'plinth', sides: ['B', 'R', 'P', 'L'] },
  ],
  open_bay_hints: [{ id: 'OB1', plinth: 'PL1', kind: 'end', quad: QUAD }, { id: 'OB2', quad: QUAD.map(([x, y]) => [x + 300, y] as [number, number]) }],
};

function fakeApi(map: MapSpec) {
  const saved: MapSpec[] = [];
  const logged: { op: string; detail?: Record<string, unknown> }[] = [];
  let current = structuredClone(map);
  const api = {
    kitchens: async () => [{ id: 'k1', maps: ['agent'] as MapSource[], edits: [] }],
    photoUrl: () => '',
    getMap: async () => structuredClone(current),
    saveMap: async (_k: string, _b: string, m: MapSpec) => { saved.push(m); current = structuredClone(m); },
    log: async (_k: string, _b: string, ev: { op: string; detail?: Record<string, unknown> }[]) => { logged.push(...ev); },
    feedback: async () => {},
    history: async () => [],
  } as unknown as Api;
  return { api, saved, logged };
}

async function opened(f = fakeApi(MAP)) {
  const s = createEditorStore(f.api);
  await s.getState().loadKitchens();
  await s.getState().open('k1', 'agent');
  return { s, ...f };
}

const geometry = (m: MapSpec) => ({ lines: m.lines, fronts: m.fronts });

describe('T-160 open bays', () => {
  it('lists unanswered hints; an answer changes only that hint, never geometry', () => {
    expect(openBaysToCheck(MAP).map((h) => h.id)).toEqual(['OB1', 'OB2']);
    const a = setOpenBayAnswer(MAP, 'OB1', 'open');
    expect(openBaysToCheck(a).map((h) => h.id)).toEqual(['OB2']);
    expect(geometry(a)).toEqual(geometry(MAP));
    expect(a.open_bay_hints![0]).toEqual({ ...MAP.open_bay_hints![0], answer: 'open' });
    expect(a.open_bay_hints![1]).toBe(MAP.open_bay_hints![1]);
    expect(setOpenBayAnswer(a, 'OB1', 'open')).toBe(a);                      // same answer: nothing
    expect(setOpenBayAnswer(MAP, 'nope', 'open')).toBe(MAP);
    expect(openBaysToCheck(setOpenBayAnswer(a, 'OB1', null)).map((h) => h.id)).toEqual(['OB1', 'OB2']);
    expect(openBayQuad(MAP.open_bay_hints![0]!)).toEqual(QUAD);
    expect(openBaysToCheck({ lines: {}, fronts: [] })).toEqual([]);         // old maps: nothing to ask
  });

  it('schema: JSON Schema and Zod take the hint; a bad answer or quad is refused', () => {
    expect(js.properties.open_bay_hints.items.properties.answer.enum).toEqual(['front', 'open']);
    expect(parseMap(setOpenBayAnswer(MAP, 'OB1', 'front')).ok).toBe(true);
    expect(parseMap({ ...MAP, open_bay_hints: [{ id: 'OB1', quad: QUAD, answer: 'maybe' }] }).ok).toBe(false);
    expect(parseMap({ ...MAP, open_bay_hints: [{ id: 'OB1', quad: QUAD.slice(0, 3) }] }).ok).toBe(false);
  });

  it('"Leave it" is one undo step, saved and logged, and stays after a reload', async () => {
    const f = fakeApi(MAP);
    const { s, saved, logged } = await opened(f);
    const past = s.getState().past.length;
    s.getState().answerOpenBay('OB1', 'open');
    expect(s.getState().past.length).toBe(past + 1);
    expect(geometry(s.getState().map!)).toEqual(geometry(MAP));
    await whenSaved(s);
    expect(saved.at(-1)!.open_bay_hints![0]!.answer).toBe('open');
    expect(logged.at(-1)).toMatchObject({ op: 'open_bay', detail: { open_bay: 'open' } });
    const again = await opened(f);                                          // reload: the answer is on the map
    expect(openBaysToCheck(again.s.getState().map!).map((h) => h.id)).toEqual(['OB2']);
    s.getState().undo();
    expect(openBaysToCheck(s.getState().map!).map((h) => h.id)).toEqual(['OB1', 'OB2']);
  });

  it('"Missing front" opens the add tool so the carpenter draws it; no front is added for him', async () => {
    const { s } = await opened();
    s.getState().answerOpenBay('OB2', 'front');
    expect(s.getState().tool).toBe('add');
    expect(s.getState().map!.fronts).toEqual(MAP.fronts);
    expect(s.getState().map!.open_bay_hints![1]!.answer).toBe('front');
  });

  it('r2: each item names its place by the neighbouring front; picking one is not a map edit', async () => {
    expect(openBayNear(MAP, MAP.open_bay_hints![0]!)).toBe('D');            // D (x 0-100) is level with OB1 (x 100-160)
    const two: MapSpec = { ...MAP, lines: { ...MAP.lines, E: [[500, 0], [500, 300]], F: [[600, 0], [600, 300]] },
      fronts: [...MAP.fronts, { id: 'E', type: 'front', kind: 'drawer', sides: ['T', 'F', 'B', 'E'] }] };
    expect(openBayNear(two, two.open_bay_hints![1]!)).toBe('E');            // OB2 (x 400-460) is nearer E than D
    expect(openBayNear({ lines: {}, fronts: [] }, MAP.open_bay_hints![0]!)).toBeNull();
    const { s, saved } = await opened();
    const past = s.getState().past.length;
    s.getState().pickOpenBay('OB2');
    expect(s.getState().selectedOpenBay).toBe('OB2');
    expect(s.getState().past.length).toBe(past);
    s.getState().selectFront('D');
    expect(s.getState().selectedOpenBay).toBeNull();
    s.getState().pickOpenBay('OB1');
    expect(s.getState().selectedFront).toBeNull();
    s.getState().answerOpenBay('OB1', 'open');
    expect(s.getState().selectedOpenBay).toBeNull();
    await whenSaved(s);
    expect(saved).toHaveLength(1);                                           // only the answer was saved
  });

  it('approved wording (CTO 12-29), he + en', () => {
    const k = (m: typeof en) => [m.check.openBay, m.openBay.front, m.openBay.open, m.openBay.note, m.openBay.place];
    expect(k(en)).toEqual([
      'Open space with a toe kick under it: missing front?', "Missing front: I'll draw it", 'Open on purpose: leave it',
      'Preview: in the photo the toe kick runs on under this space, so a front may be missing here. Not a measurement.',
      'next to front {{name}}',
    ]);
    expect(k(he)).toEqual([
      'חלל פתוח עם צוקל מתחתיו: חסרה חזית?', 'חסרה חזית: אסמן אותה', 'פתוח בכוונה: להשאיר',
      'תצוגה מקדימה: בתמונה הצוקל ממשיך מתחת לחלל הזה, אז אולי חסרה כאן חזית. זו לא מדידה.',
      'ליד חזית {{name}}',
    ]);
  });
});
