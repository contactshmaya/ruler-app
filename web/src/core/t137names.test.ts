// T-137 (b) (CTO go 12-27, Yuval: "the same front has a different name on the map, in the kitchen view and in the
// quote"): the kitchen number is the ONE name of a front everywhere, from one photo up; the W/B code is no part of a
// name; a plinth takes no W/B code and no longer pushes the base doors' numbers; split, merge, delete and add never
// change an untouched front's number; the numbers the app saves (what the engine's PDF prints) equal the app's after a
// later edit. Synthetic maps only, $0.
import { describe, expect, it } from 'vitest';
import type { MapSpec } from './schema';
import { editorNumbers, emptyKitchen, numbersBySighting, syncKitchen, withKitchenNumbers, type KitchenDoc } from './kitchen';
import { frontLabels, jobFronts, type PhotoMap } from './quoteFlow';
import { addFront, deleteFront, joinFronts, splitFront } from './ops';
import { EngineError, type CloudClient, type Photo, type Project } from './cloud';
import { createQuoteStore, type QuoteBackend } from './quoteStore';
import { featuresOf } from './edition';

type R = [id: string, x0: number, y0: number, x1: number, y1: number, extra?: Record<string, unknown>];
function mk(rects: R[]): MapSpec {
  const lines: MapSpec['lines'] = {};
  const fronts = rects.map(([id, x0, y0, x1, y1, extra]) => {
    lines[`${id}t`] = [[x0, y0], [x1, y0]]; lines[`${id}b`] = [[x0, y1], [x1, y1]];
    lines[`${id}l`] = [[x0, y0], [x0, y1]]; lines[`${id}r`] = [[x1, y0], [x1, y1]];
    return { id, type: 'front', kind: 'door', sides: [`${id}t`, `${id}r`, `${id}b`, `${id}l`], ...(extra ?? {}) };
  });
  return { lines, fronts } as MapSpec;
}
// the card's demo wall: 2 upper doors, 3 base doors, 1 plinth under them (map ids U1, U2, F1-F3, P1)
const PLINTH = { type: 'plinth', kind: 'plinth' };
const demo = (): MapSpec => mk([
  ['U1', 100, 50, 400, 300, { group: 'U' }], ['U2', 400, 50, 700, 300, { group: 'U' }],
  ['F1', 100, 400, 300, 700], ['F2', 300, 400, 500, 700], ['F3', 500, 400, 700, 700],
  ['P1', 100, 700, 700, 760, PLINTH]]);
const pmOf = (photo: string, map: MapSpec): PhotoMap => ({ photo, map, w: 1000, h: 800 });
const SCALE = (front: string) => ({ frontId: front, widthMm: 600 });

describe('one name per front, from one photo up', () => {
  it('editor, kitchen view, quote and the saved kitchen (the PDF\'s numbers) give a front the same number', () => {
    const pm = pmOf('a', demo());
    const doc = syncKitchen(emptyKitchen(), [pm], ['a']);
    const kitchenView = numbersBySighting(doc);                                   // Kitchen.tsx shows these
    const editor = editorNumbers(pm.map, 'a', doc);                               // the editor's canvas and buttons
    const editorNoJob = editorNumbers(pm.map, 'a');                               // local editor / review Fix step
    const [quoted] = withKitchenNumbers([pm], doc);
    const quote = jobFronts([quoted!], { a: SCALE('F1') });                       // quote, measure sheet, scale, drawing
    for (const f of quote.fronts) {
      const n = f.label!.gid!;
      expect(String(n)).toBe(editor.get(f.id));
      expect(String(n)).toBe(editorNoJob.get(f.id));
      expect(n).toBe(kitchenView.get(`a/${f.id}`));
    }
    expect(quote.fronts.length).toBe(6);
    // base left to right, then upper, then the plinth (core/kitchen.ts numbering order)
    expect(Object.fromEntries(quote.fronts.map((f) => [f.id, f.label!.gid]))).toEqual({ F1: 1, F2: 2, F3: 3, U1: 4, U2: 5, P1: 6 });
  });

  it('a one-photo job whose kitchen could not be read still shows numbers, never a W/B name', () => {
    const [m] = withKitchenNumbers([pmOf('a', demo())], null);
    expect(Object.values(m!.gids!).sort()).toEqual([1, 2, 3, 4, 5, 6]);
  });

  it('a second photo taken first: the numbers run across the kitchen and the editor shows the kitchen\'s', () => {
    const a = pmOf('a', demo()), b = pmOf('b', mk([['F1', 100, 400, 400, 700], ['F2', 400, 400, 700, 700]]));
    const doc = syncKitchen(emptyKitchen(), [a, b], ['b', 'a']);
    const ed = editorNumbers(a.map, 'a', doc);
    expect(ed.get('F1')).toBe('3');
    expect(withKitchenNumbers([a, b], doc)[0]!.gids!.F1).toBe(3);
  });
});

describe('who sees numbers (moved from frontIds.test.ts; displayIds is gone, the editor uses editorNumbers)', () => {
  it('only the carpenter version hides map ids', () => {
    expect(featuresOf('carpenter').numberIds).toBe(true);
    expect(featuresOf('internal').numberIds).toBe(false);
  });
});

describe('plinths: kitchen number yes, W/B code no', () => {
  it('the plinth has no code and the base doors are B1, B2, B3 as without it', () => {
    const l = frontLabels(demo());
    expect(l.get('P1')).toEqual({ kind: 'plinth', code: '' });
    expect(['F1', 'F2', 'F3'].map((id) => l.get(id)!.code)).toEqual(['B1', 'B2', 'B3']);
    // an older engine that still sends a B code for the plinth: still none
    expect(frontLabels(demo(), { P1: 'B2', F1: 'B1', F2: 'B3', F3: 'B4' }).get('P1')!.code).toBe('');
    const [m] = withKitchenNumbers([pmOf('a', demo())], null);
    expect(frontLabels(m!.map, null, m!.gids).get('P1')!.gid).toBe(6);
  });
});

describe('split, merge, delete and add never change an untouched front\'s number', () => {
  const start = () => { const pm = pmOf('a', demo()); return { pm, doc: syncKitchen(emptyKitchen(), [pm], ['a']) }; };
  const after = (doc: KitchenDoc, map: MapSpec) => syncKitchen(doc, [pmOf('a', map)], ['a']);
  const nums = (doc: KitchenDoc, map: MapSpec) => editorNumbers(map, 'a', doc);
  function untouched(before: Map<string, string>, now: Map<string, string>, touched: string[]) {
    for (const [id, n] of before) if (!touched.includes(id)) expect(now.get(id), id).toBe(n);
  }

  it('split: the two halves get new numbers, every other front keeps its own', () => {
    const { pm, doc } = start();
    const r = splitFront(pm.map, 'F2', 'v')!;
    const d2 = after(doc, r.map);
    untouched(nums(doc, pm.map), nums(d2, r.map), ['F2']);
    expect(r.ids.map((id) => Number(nums(d2, r.map).get(id)))).toEqual([7, 8]);   // the next free numbers
  });

  it('merge: the kept front keeps its number, the others keep theirs', () => {
    const { pm, doc } = start();
    const joined = joinFronts(pm.map, 'F1', 'F2')!;
    expect(joined).not.toBeNull();
    const d2 = after(doc, joined);
    untouched(nums(doc, pm.map), nums(d2, joined), ['F2']);
    expect(nums(d2, joined).get('F1')).toBe('1');
  });

  it('delete: nobody moves up into the gap', () => {
    const { pm, doc } = start();
    const m2 = deleteFront(pm.map, 'F1');
    const d2 = after(doc, m2);
    untouched(nums(doc, pm.map), nums(d2, m2), ['F1']);
    expect(nums(d2, m2).has('F1')).toBe(false);
  });

  it('add: the new front gets the next free number, even when drawn left of the others', () => {
    const { pm, doc } = start();
    const r = addFront(pm.map, [10, 400], [90, 700]);
    const d2 = after(doc, r.map);
    untouched(nums(doc, pm.map), nums(d2, r.map), []);
    expect(nums(d2, r.map).get(r.id)).toBe('7');
  });
});

// ------------------------------------------------------------------ the saved kitchen = what the quote and PDF print

const photo = (id: string, t: string): Photo => ({ photo_id: id, project_id: 'j1', width: 1000, height: 800, small_override: false, created_at: t });
function setup(o: { saved?: KitchenDoc | null; kitchenDown?: boolean } = {}) {
  const project: Project = { project_id: 'j1', job_number: 1, title: 'K', training_consent: false, created_at: '', photos: [photo('a', '2026-12-27T00:00:01Z')] };
  const puts: { doc: KitchenDoc; base: number }[] = [];
  let version = o.saved ? 1 : 0;
  let saved: KitchenDoc | null = o.saved ?? null;
  const client = {
    project: async () => project,
    getMap: async () => ({ photo_id: 'a', version: 1, source: 'auto', saved_at: '', map: demo() }),
    elevation: async () => { throw new EngineError('ELEVATION_TOO_FEW', 422); },
    kitchen: async () => { if (o.kitchenDown) throw new EngineError('ENGINE_DOWN', 0); return { project_id: 'j1', version, saved_at: null, doc: saved }; },
    putKitchen: async (_j: string, doc: KitchenDoc, base: number) => {
      puts.push({ doc, base }); version += 1; saved = doc;
      return { project_id: 'j1', version, saved_at: '', doc };
    },
  } as unknown as CloudClient;
  const backend: QuoteBackend = {
    loadSettings: async () => null, saveSettings: async () => {}, loadJob: async () => null, saveJob: async () => {},
    hasPin: async () => false, setPin: async () => {}, checkPin: async () => ({ ok: false, waitMs: 0 }), pinWait: async () => 0,
    clearPin: async () => {}, forgetJobs: async () => {},
  };
  return { store: createQuoteStore({ client, backend }), puts };
}
const TEXTS = { taxLabel: 'VAT', payments: ['a', 'b', 'c'] as [string, string, string], exclusions: ['x'] };
/** What the engine's PDF names a photo's fronts by: the saved kitchen's sightings (server/cloud/kitchen.py photo_numbers). */
const pdfNumbers = (doc: KitchenDoc, p: string) =>
  Object.fromEntries(doc.fronts.flatMap((f) => f.sightings.filter((s) => s.photo === p).map((s) => [s.front, f.gid] as const)));
const appNumbers = (store: ReturnType<typeof setup>['store']) =>
  Object.fromEntries(withKitchenNumbers(store.getState().maps, store.getState().kitchen)
    .flatMap((m) => [...frontLabels(m.map, m.codes, m.gids)].map(([id, l]) => [id, l.gid] as const)));

describe('a job without a kitchen gets one on open; the saved numbers equal the app\'s after a later edit', () => {
  it('ensureKitchen saves the first kitchen once, with the numbers the screens show', async () => {
    const { store, puts } = setup();
    await store.getState().openJob('j1', TEXTS);
    expect(store.getState().kitchenDirty).toBe(true);
    await store.getState().ensureKitchen();
    await store.getState().ensureKitchen();                                       // nothing changed: no second save
    expect(puts.map((p) => p.base)).toEqual([0]);
    expect(pdfNumbers(puts[0]!.doc, 'a')).toEqual(appNumbers(store));
  });

  it('after a later edit (front deleted, front drawn) the saved kitchen = the app\'s names; untouched fronts unchanged', async () => {
    const first = syncKitchen(emptyKitchen(), [pmOf('a', demo())], ['a']);
    const { store, puts } = setup({ saved: first });
    await store.getState().openJob('j1', TEXTS);
    expect(store.getState().kitchenDirty).toBe(false);
    const sent = pdfNumbers(first, 'a');                                          // the quote / PDF already sent
    let m = deleteFront(store.getState().maps[0]!.map, 'F2');
    m = addFront(m, [10, 400], [90, 700]).map;
    store.getState().setMap('a', m);
    await store.getState().ensureKitchen();
    expect(puts.length).toBe(1);
    const now = pdfNumbers(puts[0]!.doc, 'a');
    expect(now).toEqual(appNumbers(store));                                       // the new PDF = the app
    for (const [id, n] of Object.entries(sent)) if (id !== 'F2') expect(now[id], id).toBe(n);   // and = the sent one
    expect(now.N1).toBe(7);
  });

  it('a conflict or an unread kitchen is never written over', async () => {
    const down = setup({ kitchenDown: true });
    await down.store.getState().openJob('j1', TEXTS);
    await down.store.getState().ensureKitchen();
    expect(down.puts.length).toBe(0);
  });
});
