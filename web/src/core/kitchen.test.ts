// T-042 P1 (D-211, D-212): one kitchen from all the photos – numbering, links, checks, size photo, quote once.
// Synthetic maps only (rectangles in photo pixels); a fake engine client for the store.
import { describe, expect, it } from 'vitest';
import type { MapSpec } from './schema';
import {
  autoSighting, bestSighting, quotePlan, confirmAll, confirmPair, emptyKitchen, link, linkRefusal, mainSighting, movePhoto, numbersBySighting, photoFronts,
  quoteSkips, renumber, sameKitchen, setQuoteFrom, split, syncKitchen, unchecked, type KitchenDoc,
} from './kitchen';
import { jobFronts, mapCounts, type PhotoMap, type PhotoScale } from './quoteFlow';
import { EngineError, type CloudClient, type Photo, type Project } from './cloud';
import { createQuoteStore, type KitchenDraft, type QuoteBackend } from './quoteStore';
import { parseRoute, routeHash, stepOf } from './shell';

type R = [id: string, x0: number, y0: number, x1: number, y1: number, extra?: Record<string, unknown>];
/** A map of upright rectangles (one set of lines per front). */
function mk(rects: R[]): MapSpec {
  const lines: MapSpec['lines'] = {};
  const fronts = rects.map(([id, x0, y0, x1, y1, extra]) => {
    lines[`${id}t`] = [[0, y0], [10, y0]]; lines[`${id}b`] = [[0, y1], [10, y1]];
    lines[`${id}l`] = [[x0, 0], [x0, 10]]; lines[`${id}r`] = [[x1, 0], [x1, 10]];
    return { id, type: 'front', kind: 'door', sides: [`${id}t`, `${id}r`, `${id}b`, `${id}l`], ...(extra ?? {}) };
  });
  return { lines, fronts } as MapSpec;
}
// each photo: two base doors side by side (A left, B right) and one upper door over them (U)
const three = (): PhotoMap[] => ['p1', 'p2', 'p3'].map((photo) => ({
  photo, w: 1000, h: 800,
  map: mk([['B', 500, 400, 800, 750], ['A', 100, 400, 400, 750], ['U', 100, 50, 400, 300, { group: 'U' }]]),
}));
const IDS = ['p1', 'p2', 'p3'];
const gidOf = (doc: KitchenDoc, photo: string, front: string) => numbersBySighting(doc).get(`${photo}/${front}`);

describe('one numbering across the kitchen (D-212 answer 1)', () => {
  it('starts at the first photo, on the left: base fronts left to right, then the upper ones, photo after photo', () => {
    const maps = three();
    expect(photoFronts(maps[0]!).map((f) => [f.id, f.row])).toEqual([['A', 0], ['B', 0], ['U', 1]]);
    const doc = syncKitchen(emptyKitchen(), maps, IDS);
    expect(doc.order).toEqual(IDS);
    expect(IDS.flatMap((p) => ['A', 'B', 'U'].map((f) => gidOf(doc, p, f)))).toEqual([1, 2, 3, 4, 5, 6, 7, 8, 9]);
  });

  it('a photo moved to the left keeps every number (Q4); "Renumber" follows the new order; newer photos go last', () => {
    const maps = three();
    const doc = movePhoto(syncKitchen(emptyKitchen(), maps, IDS), 'p3', -1);
    expect(doc.order).toEqual(['p1', 'p3', 'p2']);
    expect(['A', 'B', 'U'].map((f) => gidOf(doc, 'p3', f))).toEqual([7, 8, 9]);   // stable
    expect(['A', 'B', 'U'].map((f) => gidOf(renumber(doc, maps), 'p3', f))).toEqual([4, 5, 6]);
    expect(movePhoto(doc, 'p1', -1)).toBe(doc);                              // already the first: nothing
    expect(syncKitchen(doc, maps, [...IDS, 'p4']).order).toEqual(['p1', 'p3', 'p2', 'p4']);
    expect(syncKitchen({ ...doc, order: ['gone', ...doc.order] }, maps, IDS).order).toEqual(['p1', 'p3', 'p2']);
  });

  it('fronts that show up later get the next free number; nothing else is renumbered (D-212 answer 3)', () => {
    const maps = three();
    let doc = syncKitchen(emptyKitchen(), maps, IDS);
    // photo 1 gets a new base front on its far left, photo 2 loses its upper door
    const later = maps.map((m) => m.photo === 'p1' ? { ...m, map: mk([['N', 0, 400, 90, 750], ['B', 500, 400, 800, 750], ['A', 100, 400, 400, 750], ['U', 100, 50, 400, 300, { group: 'U' }]]) }
      : m.photo === 'p2' ? { ...m, map: mk([['B', 500, 400, 800, 750], ['A', 100, 400, 400, 750]]) } : m);
    doc = syncKitchen(doc, later, IDS);
    expect(gidOf(doc, 'p1', 'N')).toBe(10);
    expect(gidOf(doc, 'p1', 'A')).toBe(1);
    expect(gidOf(doc, 'p2', 'U')).toBeUndefined();                           // gone: its number stays free
    expect(doc.fronts.map((f) => f.gid)).toEqual([1, 2, 3, 4, 5, 7, 8, 9, 10]);
    // "Renumber" closes the gap and starts at the first photo, on the left again
    const r = renumber(doc, later);
    expect(['N', 'A', 'B', 'U'].map((f) => gidOf(r, 'p1', f))).toEqual([1, 2, 3, 4]);
    expect(r.fronts.map((f) => f.gid)).toEqual([1, 2, 3, 4, 5, 6, 7, 8, 9]);
  });

  it('appliances and openings get no number', () => {
    const m = mk([['A', 100, 400, 400, 750], ['X', 500, 400, 800, 750, { type: 'appliance' }]]);
    expect(photoFronts({ map: m }).map((f) => f.id)).toEqual(['A']);
  });
});

describe('fronts seen in two photos (linked by hand)', () => {
  it('"same front as": one number (the lower), no other front renumbered (Q4), a confirmed pair (Q3)', () => {
    const maps = three();
    let doc = syncKitchen(emptyKitchen(), maps, IDS);
    doc = link(doc, { photo: 'p1', front: 'B' }, { photo: 'p2', front: 'A' });
    expect(gidOf(doc, 'p1', 'B')).toBe(2);
    expect(gidOf(doc, 'p2', 'A')).toBe(2);
    expect(doc.fronts.map((f) => f.gid)).toEqual([1, 2, 3, 5, 6, 7, 8, 9]);  // 9 sightings, 8 kitchen fronts; 4 free
    expect(['B', 'U'].map((f) => gidOf(doc, 'p2', f))).toEqual([5, 6]);
    expect(doc.pairs).toEqual([{ a: { photo: 'p1', front: 'B' }, b: { photo: 'p2', front: 'A' }, status: 'confirmed', source: 'carpenter' }]);
    expect(unchecked(doc)).toBe(0);
    // a chain: photo 3's A is the same front too – still one number, two pairs
    doc = link(doc, { photo: 'p2', front: 'A' }, { photo: 'p3', front: 'A' });
    expect(gidOf(doc, 'p3', 'A')).toBe(2);
    expect(doc.fronts.find((f) => f.gid === 2)!.sightings).toHaveLength(3);
    // "Renumber" closes the gaps (4 and 7), first photo on the left first
    expect(renumber(doc, maps).fronts.map((f) => f.gid)).toEqual([1, 2, 3, 4, 5, 6, 7]);
    expect(gidOf(renumber(doc, maps), 'p2', 'B')).toBe(4);
  });

  it('refused: two fronts of one photo, or a front already linked', () => {
    const maps = three();
    let doc = syncKitchen(emptyKitchen(), maps, IDS);
    expect(linkRefusal(doc, { photo: 'p1', front: 'A' }, { photo: 'p1', front: 'B' })).toBe('samePhoto');
    doc = link(doc, { photo: 'p1', front: 'B' }, { photo: 'p2', front: 'A' });
    expect(linkRefusal(doc, { photo: 'p2', front: 'A' }, { photo: 'p1', front: 'B' })).toBe('already');
    // p2's B can't join front 2: front 2 is already seen in p2 (as A)
    expect(linkRefusal(doc, { photo: 'p1', front: 'B' }, { photo: 'p2', front: 'B' })).toBe('samePhoto');
    expect(link(doc, { photo: 'p1', front: 'A' }, { photo: 'p1', front: 'B' })).toBe(doc);
  });

  it('automatic pairs (P2) start unchecked: check one, "Confirm all" (D-212 answer 5); split gives the next free number', () => {
    const maps = three();
    let doc = syncKitchen(emptyKitchen(), maps, IDS);
    doc = link(doc, { photo: 'p1', front: 'B' }, { photo: 'p2', front: 'A' });
    doc = link(doc, { photo: 'p2', front: 'B' }, { photo: 'p3', front: 'A' });
    doc = { ...doc, pairs: doc.pairs.map((p) => ({ ...p, status: 'proposed' as const, source: 'auto' as const })) };   // as P2 will
    expect(unchecked(doc)).toBe(2);
    expect(unchecked(confirmPair(doc, 0))).toBe(1);
    const all = confirmAll(doc);
    expect(unchecked(all)).toBe(0);
    expect(all.pairs.map((p) => p.status)).toEqual(['confirmed', 'confirmed']);
    const back = split(all, 0);
    expect(back.pairs).toHaveLength(1);
    expect(gidOf(back, 'p1', 'B')).toBe(2);                                    // the pair's first side keeps its number
    expect(gidOf(back, 'p2', 'A')).toBe(10);                                   // split off: the next free number
    expect(gidOf(back, 'p2', 'B')).toBe(5);                                    // nothing else moved
    expect(back.fronts).toHaveLength(8);
    // a chain split in the middle keeps the other link
    let c = syncKitchen(emptyKitchen(), maps, IDS);
    c = link(c, { photo: 'p1', front: 'B' }, { photo: 'p2', front: 'A' });
    c = link(c, { photo: 'p2', front: 'A' }, { photo: 'p3', front: 'A' });
    c = split(c, 0);
    expect(gidOf(c, 'p2', 'A')).toBe(gidOf(c, 'p3', 'A'));
    expect(gidOf(c, 'p1', 'B')).not.toBe(gidOf(c, 'p2', 'A'));
  });

  it('finding 1: a photo of the job whose map is not loaded keeps its sightings, links and pick (never dropped by a save)', () => {
    const maps = three();
    let doc = syncKitchen(emptyKitchen(), maps, IDS);
    doc = link(doc, { photo: 'p1', front: 'B' }, { photo: 'p2', front: 'A' });
    doc = setQuoteFrom(doc, gidOf(doc, 'p2', 'A')!, { photo: 'p2', front: 'A' });
    const without = syncKitchen(doc, maps.filter((m) => m.photo !== 'p2'), IDS);   // p2's map not read (yet)
    expect(without).toEqual(doc);
    expect(syncKitchen(without, maps, IDS)).toEqual(doc);                          // loaded again: as it was
    // a photo that left the job does take its sightings with it
    expect(syncKitchen(doc, maps.filter((m) => m.photo !== 'p2'), ['p1', 'p3']).pairs).toEqual([]);
    // the quote never sizes from a sighting without a loaded map when another one is loaded
    const f = doc.fronts.find((x) => x.gid === 2)!;
    expect(quoteSkips({ ...doc, fronts: [{ ...f, quote_from: undefined }] }, maps.filter((m) => m.photo !== 'p2'))).toEqual(new Set(['p2/A']));
  });

  it('a sighting that is gone takes its pair (and the pick of the size photo) with it', () => {
    const maps = three();
    let doc = syncKitchen(emptyKitchen(), maps, IDS);
    doc = link(doc, { photo: 'p1', front: 'B' }, { photo: 'p2', front: 'A' });
    doc = setQuoteFrom(doc, 2, { photo: 'p2', front: 'A' });
    const later = maps.map((m) => (m.photo === 'p2' ? { ...m, map: mk([['B', 500, 400, 800, 750]]) } : m));
    const s = syncKitchen(doc, later, IDS);
    expect(s.pairs).toEqual([]);
    expect(s.fronts.find((f) => f.gid === 2)).toEqual({ gid: 2, sightings: [{ photo: 'p1', front: 'B' }] });
  });
});

describe('size from the best photo, the carpenter can pick another (D-212 answer 2); the quote counts once', () => {
  // the same door in p1 (cut by the photo edge on the right) and in p2 (whole, straight on)
  const cut: PhotoMap = { photo: 'p1', w: 1000, h: 800, map: mk([['A', 100, 400, 400, 750], ['B', 700, 400, 1100, 750]]) };
  const whole: PhotoMap = { photo: 'p2', w: 1000, h: 800, map: mk([['A', 100, 400, 500, 750], ['C', 600, 400, 900, 750]]) };
  const maps = [cut, whole];
  const linked = () => link(syncKitchen(emptyKitchen(), maps, ['p1', 'p2']), { photo: 'p1', front: 'B' }, { photo: 'p2', front: 'A' });

  it('the best photo: every corner inside it beats a bigger one cut by the edge; then straight on; then bigger', () => {
    const f = linked().fronts.find((x) => x.gid === 2)!;
    expect(bestSighting(f, maps)).toEqual({ photo: 'p2', front: 'A' });
    // a slanted copy (one side much shorter: seen from the side) loses to the straight one of the same size
    const slant: PhotoMap = { photo: 'p1', w: 1000, h: 800, map: { lines: {
      t: [[100, 400], [500, 480]], b: [[100, 750], [500, 680]], l: [[100, 0], [100, 10]], r: [[500, 0], [500, 10]] },
      fronts: [{ id: 'B', type: 'front', kind: 'door', sides: ['t', 'r', 'b', 'l'] }] } as MapSpec };
    expect(bestSighting(f, [slant, whole])).toEqual({ photo: 'p2', front: 'A' });
  });

  it('the carpenter\'s pick wins while its photo has a scale; quoteSkips leaves the other sighting out', () => {
    let doc = linked();
    expect([...quoteSkips(doc, maps)]).toEqual(['p1/B']);
    doc = setQuoteFrom(doc, 2, { photo: 'p1', front: 'B' });
    expect([...quoteSkips(doc, maps)]).toEqual(['p2/A']);
    const f = doc.fronts.find((x) => x.gid === 2)!;
    // the picked photo has no scale, the other has: sized from the scaled one
    expect(mainSighting(f, maps, { p2: { frontId: 'C', widthMm: 600 } })).toEqual({ photo: 'p2', front: 'A' });
    expect(mainSighting(f, maps, { p1: { frontId: 'A', widthMm: 600 }, p2: { frontId: 'C', widthMm: 600 } })).toEqual({ photo: 'p1', front: 'B' });
    expect(setQuoteFrom(doc, 2, null).fronts.find((x) => x.gid === 2)!.quote_from).toBeUndefined();
    expect(setQuoteFrom(doc, 2, { photo: 'p9', front: 'B' }).fronts.find((x) => x.gid === 2)!.quote_from).toBeUndefined();
  });

  it('finding 2: the Kitchen screen\'s "best photo" is the photo the quote sizes from (one function, with the scales)', () => {
    const f = linked().fronts.find((x) => x.gid === 2)!;
    // p2 shows it better, but only p1 has a scale: both the label and the quote take p1
    const scales = { p1: { frontId: 'A', widthMm: 600 } };
    expect(bestSighting(f, maps)).toEqual({ photo: 'p2', front: 'A' });
    expect(autoSighting(f, maps, scales)).toEqual({ photo: 'p1', front: 'B' });
    expect([...quoteSkips(linked(), maps, scales)]).toEqual(['p2/A']);
    for (const sc of [undefined, scales, { p2: { frontId: 'C', widthMm: 600 } }, { p1: { frontId: 'B', widthMm: 610 }, p2: { frontId: 'C', widthMm: 600 } }] as (Record<string, PhotoScale> | undefined)[])
      expect(mainSighting(f, maps, sc)).toEqual(autoSighting(f, maps, sc));   // no pick: label = quote, always
  });

  it('finding 3: a width typed on a sighting the quote does not size from is not lost – it moves with the size photo', () => {
    // the carpenter typed 610 for the linked front in p1 (p1's scale front B); p2 shows it better
    const scales = { p1: { frontId: 'B', widthMm: 610 }, p2: { frontId: 'C', widthMm: 600 } };
    const doc = linked();
    const f = doc.fronts.find((x) => x.gid === 2)!;
    expect(autoSighting(f, maps, scales)).toEqual({ photo: 'p1', front: 'B' });   // automatic: the typed one (exact)
    let plan = quotePlan(doc, maps, scales);
    let row = jobFronts(maps, scales, 'mm', plan.skip, plan.typedW).fronts.find((x) => x.key === 'p1/B')!;
    expect([row.widthMm, row.snapWidthMm]).toEqual([610, 610]);
    // the carpenter picks p2: the front is sized from p2, with the typed width
    const picked = setQuoteFrom(doc, 2, { photo: 'p2', front: 'A' });
    plan = quotePlan(picked, maps, scales);
    expect([...plan.skip, ...plan.typedW]).toEqual(['p1/B', ['p2/A', 610]]);
    const rows = jobFronts(maps, scales, 'mm', plan.skip, plan.typedW).fronts;
    row = rows.find((x) => x.key === 'p2/A')!;
    expect([row.widthMm, row.snapWidthMm, rows.some((x) => x.key === 'p1/B')]).toEqual([610, 610, false]);
  });

  it('the quote: each kitchen front once (calculated list and the simple quote\'s counts)', () => {
    const scales = { p1: { frontId: 'A', widthMm: 600 }, p2: { frontId: 'C', widthMm: 600 } };
    const before = jobFronts(maps, scales);
    expect(before.fronts).toHaveLength(4);
    const doc = linked();
    const once = jobFronts(maps, scales, 'mm', quoteSkips(doc, maps, scales));
    expect(once.fronts.map((f) => f.key).sort()).toEqual(['p1/A', 'p2/A', 'p2/C']);
    expect(mapCounts(maps).quoted).toBe(4);
    expect(mapCounts(maps, quoteSkips(doc, maps)).quoted).toBe(3);
    expect(quoteSkips(null, maps).size).toBe(0);                              // no kitchen: per photo, as before
  });
});

describe('the Kitchen route and the quote store', () => {
  it('route #/jobs/<id>/kitchen, its own step', () => {
    const r = parseRoute('#/jobs/j1/kitchen');
    expect(r).toEqual({ name: 'kitchen', job: 'j1' });
    expect(routeHash(r)).toBe('#/jobs/j1/kitchen');
    expect(stepOf(r)).toBe('kitchen');
  });

  const photo = (id: string, t: string): Photo => ({ photo_id: id, project_id: 'j1', width: 1000, height: 800, small_override: false, created_at: t });
  function setup(o: { kitchenDown?: boolean; saved?: KitchenDoc | null; putFails?: string; draft?: KitchenDraft; deviceFull?: boolean;
    putGate?: Promise<void> } = {}) {
    const project: Project = { project_id: 'j1', job_number: 1, title: 'K', training_consent: false, created_at: '',
      photos: [photo('p1', '2026-12-22T00:00:01Z'), photo('p2', '2026-12-22T00:00:02Z')] };
    const maps = three();
    const puts: { doc: KitchenDoc; base: number }[] = [];
    const device = new Map<string, KitchenDraft>(o.draft ? [['j1', o.draft]] : []);   // the device copy (Q6)
    const deviceLog: number[] = [];
    let version = o.saved ? 3 : 0;
    const client = {
      project: async () => project,
      getMap: async (id: string) => ({ photo_id: id, version: 1, source: 'auto', saved_at: '', map: maps.find((m) => m.photo === id)!.map }),
      elevation: async () => { throw new EngineError('ELEVATION_TOO_FEW', 422); },
      kitchen: async () => {
        if (o.kitchenDown) throw new EngineError('ENGINE_DOWN', 0);
        return { project_id: 'j1', version, saved_at: null, doc: o.saved ?? null };
      },
      putKitchen: async (_j: string, doc: KitchenDoc, base: number) => {
        if (o.putGate) await o.putGate;
        puts.push({ doc, base });
        if (o.putFails) throw new EngineError(o.putFails, 409);
        version += 1;
        return { project_id: 'j1', version, saved_at: '', doc };
      },
    } as unknown as CloudClient;
    const backend: QuoteBackend = {
      loadSettings: async () => null, saveSettings: async () => {}, loadJob: async () => null, saveJob: async () => {},
      hasPin: async () => false, setPin: async () => {}, checkPin: async () => ({ ok: false, waitMs: 0 }), pinWait: async () => 0,
      clearPin: async () => {}, forgetJobs: async () => {},
      loadKitchenDraft: async () => device.get('j1') ?? null,
      saveKitchenDraft: async (j, k) => { if (o.deviceFull) throw new Error('STORAGE_FULL'); deviceLog.push(k.base); device.set(j, k); },
      forgetKitchenDraft: async (j) => void device.delete(j),
    };
    return { store: createQuoteStore({ client, backend }), puts, device, deviceLog };
  }
  const TEXTS = { taxLabel: 'VAT', payments: ['a', 'b', 'c'] as [string, string, string], exclusions: ['x'] };

  it('a job without a kitchen: numbered from its maps, marked to save; a save sends the version it started from', async () => {
    const { store, puts } = setup();
    await store.getState().openJob('j1', TEXTS);
    const s = store.getState();
    expect(s.kitchenVersion).toBe(0);
    expect(s.kitchenDirty).toBe(true);
    expect(s.kitchen!.fronts.map((f) => f.gid)).toEqual([1, 2, 3, 4, 5, 6]);
    await s.saveKitchen(s.kitchen!);
    await s.saveKitchen(confirmAll(s.kitchen!));
    expect(puts.map((p) => p.base)).toEqual([0, 1]);
    expect(store.getState().kitchenVersion).toBe(2);
    expect(store.getState().kitchenDirty).toBe(false);
  });

  it('a saved kitchen in line with the maps is not marked to save', async () => {
    const maps = three().slice(0, 2);
    const saved = syncKitchen(emptyKitchen(), maps, ['p1', 'p2']);
    const { store } = setup({ saved });
    await store.getState().openJob('j1', TEXTS);
    expect(store.getState().kitchenDirty).toBe(false);
    expect(store.getState().kitchenVersion).toBe(3);
    // P1b: also as the engine returns it (empty picks written out as null): no new version each time a screen opens
    const asEngine = { ...saved, fronts: saved.fronts.map((f) => ({ ...f, quote_from: null })) } as unknown as KitchenDoc;
    const again = setup({ saved: asEngine });
    await again.store.getState().openJob('j1', TEXTS);
    expect(again.store.getState().kitchenDirty).toBe(false);
    expect(sameKitchen(saved, asEngine)).toBe(true);
    expect(sameKitchen(saved, movePhoto(saved, 'p2', -1))).toBe(false);
    expect(sameKitchen(saved, setQuoteFrom(saved, 1, { photo: 'p1', front: 'A' }))).toBe(false);
  });

  it('the kitchen can\'t be read: the quote still opens (per photo, as before) and the reason is kept', async () => {
    const { store } = setup({ kitchenDown: true });
    await store.getState().openJob('j1', TEXTS);
    const s = store.getState();
    expect([s.error, s.kitchen, s.kitchenError, s.maps.length]).toEqual([null, null, 'ENGINE_DOWN', 2]);
  });

  it('Q6: an edit goes to the device first, then to the engine; once synced the device copy goes', async () => {
    const { store, device, deviceLog, puts } = setup();
    await store.getState().openJob('j1', TEXTS);
    await store.getState().saveKitchen(store.getState().kitchen!);
    expect(deviceLog).toEqual([0]);                       // written on the device with the version it started from
    expect(puts.map((p) => p.base)).toEqual([0]);
    expect(device.size).toBe(0);                          // synced: no device copy left
  });

  it('T-108: the save is reported "saved" only once the device copy is gone (the kitchen screen\'s data-k-save follows it)', async () => {
    let open!: () => void;
    const gate = new Promise<void>((r) => { open = r; });
    const { store, device } = setup({ putGate: gate });
    await store.getState().openJob('j1', TEXTS);
    const seen: [string, number][] = [];
    const off = store.subscribe((s) => seen.push([s.kitchenSave, device.size]));
    const run = store.getState().saveKitchen(store.getState().kitchen!);
    expect(store.getState().kitchenSave).toBe('saving');            // at once, before the engine answers
    await new Promise((r) => setTimeout(r, 0));
    expect([store.getState().kitchenSave, device.size]).toEqual(['saving', 1]);   // on the device while the PUT runs
    open();
    await run;
    off();
    expect(store.getState().kitchenSave).toBe('saved');
    expect(seen.filter(([state]) => state === 'saved').every(([, copies]) => copies === 0)).toBe(true);
  });

  it('Q6: a failed sync keeps the device copy and the reason; the next open uses it and syncs it', async () => {
    const { store, device } = setup({ putFails: 'ENGINE_DOWN' });
    await store.getState().openJob('j1', TEXTS);
    const edited = movePhoto(store.getState().kitchen!, 'p2', -1);
    await store.getState().saveKitchen(edited);
    expect([store.getState().kitchenSave, store.getState().kitchenError]).toEqual(['failed', 'ENGINE_DOWN']);
    expect(device.get('j1')).toEqual({ doc: edited, base: 0 });
    // a new open of the job (e.g. after a reload): the device copy wins and is marked to sync
    const again = setup({ draft: device.get('j1')! });
    await again.store.getState().openJob('j1', TEXTS);
    expect(again.store.getState().kitchen!.order).toEqual(['p2', 'p1']);
    expect([again.store.getState().kitchenDirty, again.store.getState().kitchenError]).toEqual([true, null]);
  });

  it('Q6: the engine moved on since the device copy: KITCHEN_CONFLICT, the copy stays until "Reload" takes the engine\'s', async () => {
    const saved = syncKitchen(emptyKitchen(), three().slice(0, 2), ['p1', 'p2']);
    const draft = { doc: movePhoto(saved, 'p2', -1), base: 1 };   // made on version 1; the engine is at 3
    const { store, device } = setup({ saved, draft });
    await store.getState().openJob('j1', TEXTS);
    expect([store.getState().kitchenError, store.getState().kitchen!.order, store.getState().kitchenDirty]).toEqual(['KITCHEN_CONFLICT', ['p2', 'p1'], false]);
    await store.getState().reloadKitchen();
    expect([store.getState().kitchenError, store.getState().kitchen!.order, store.getState().kitchenVersion]).toEqual([null, ['p1', 'p2'], 3]);
    expect(device.size).toBe(0);
  });

  it('P1b (Vera\'s note 4): the tab closed after a save went through, before its copy went: no false conflict', async () => {
    const saved = syncKitchen(emptyKitchen(), three().slice(0, 2), ['p1', 'p2']);
    // the device copy was made on version 2 and its PUT made version 3 – the engine holds that very document
    // (as the engine returns it: an empty pick written out as null)
    const asEngine = { ...saved, fronts: saved.fronts.map((f) => ({ ...f, quote_from: null })) } as unknown as KitchenDoc;
    const { store, device } = setup({ saved: asEngine, draft: { doc: saved, base: 2 } });
    await store.getState().openJob('j1', TEXTS);
    expect([store.getState().kitchenError, store.getState().kitchenVersion]).toEqual([null, 3]);
    expect(store.getState().kitchen).toEqual(saved);
    expect(device.size).toBe(0);                          // synced: the copy goes
    // a different document on an older base is still a conflict (another device's edit is never overwritten)
    const other = setup({ saved: asEngine, draft: { doc: movePhoto(saved, 'p2', -1), base: 2 } });
    await other.store.getState().openJob('j1', TEXTS);
    expect(other.store.getState().kitchenError).toBe('KITCHEN_CONFLICT');
    expect(other.device.size).toBe(1);
  });

  it('P1b (Vera): a PDF asked for during a kitchen save waits for it (whenKitchenSaved), also for one started meanwhile', async () => {
    let open!: () => void;
    const gate = new Promise<void>((r) => { open = r; });
    const { store, puts } = setup({ putGate: gate });
    await store.getState().openJob('j1', TEXTS);
    await store.getState().whenKitchenSaved();                       // nothing running: at once
    const s = store.getState();
    void s.saveKitchen(s.kitchen!);
    let settled = false;
    const wait = store.getState().whenKitchenSaved().then(() => { settled = true; });
    void store.getState().saveKitchen(movePhoto(store.getState().kitchen!, 'p2', -1));   // a second save meanwhile
    await new Promise((r) => setTimeout(r, 20));
    expect(settled).toBe(false);                                    // the engine has not answered: the PDF still waits
    open();
    await wait;
    expect(settled).toBe(true);
    expect(store.getState().kitchenSave).toBe('saved');
    expect(store.getState().kitchenVersion).toBe(puts.length);       // every save landed before the PDF goes
  });

  it('P1b (Vera): the Drawing\'s PDF button waits for kitchen saves and is off while it runs (wiring)', async () => {
    // @ts-expect-error -- no Node types in this web project; vitest runs in Node
    const { readFileSync } = await import('node:fs');
    const code = (readFileSync(new URL('../ui/quote/Elevation.tsx', import.meta.url), 'utf8') as string).replace(/\r\n/g, '\n');
    expect(code).toMatch(/await quoteStore\.getState\(\)\.whenKitchenSaved\(\);\n\s*await downloadPdf\(\);/);
    expect(code).toMatch(/disabled=\{[^}]*pdfBusy\}/);
  });

  it('Q6: the engine can\'t be reached but the device has a copy: the copy is used (the quote counts once), with the reason', async () => {
    const draft = { doc: syncKitchen(emptyKitchen(), three().slice(0, 2), ['p1', 'p2']), base: 0 };
    const { store } = setup({ kitchenDown: true, draft });
    await store.getState().openJob('j1', TEXTS);
    expect([store.getState().kitchenError, store.getState().kitchen!.fronts.length]).toEqual(['ENGINE_DOWN', 6]);
  });

  it('an edit made while the job is (re)loading is not overwritten by that load', async () => {
    const { store, puts } = setup();
    await store.getState().openJob('j1', TEXTS);
    const loading = store.getState().openJob('j1', TEXTS);          // e.g. the screen opened again
    const edited = movePhoto(store.getState().kitchen!, 'p2', -1);
    await store.getState().saveKitchen(edited);
    await loading;
    expect(store.getState().kitchen!.order).toEqual(['p2', 'p1']);
    expect(puts.at(-1)!.doc.order).toEqual(['p2', 'p1']);
  });

  it('a refused save stays on screen with its reason (KITCHEN_CONFLICT); a device that can\'t keep it still syncs', async () => {
    const { store } = setup({ putFails: 'KITCHEN_CONFLICT' });
    await store.getState().openJob('j1', TEXTS);
    await store.getState().saveKitchen(store.getState().kitchen!);
    expect([store.getState().kitchenSave, store.getState().kitchenError]).toEqual(['failed', 'KITCHEN_CONFLICT']);
    const full = setup({ deviceFull: true });
    await full.store.getState().openJob('j1', TEXTS);
    await full.store.getState().saveKitchen(full.store.getState().kitchen!);
    expect([full.store.getState().kitchenSave, full.puts.length]).toEqual(['saved', 1]);
  });
});
