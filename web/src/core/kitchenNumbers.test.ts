// T-042 P1b (D-211, CTO: one numbering, "so no confusion between photos of the same kitchen"): once a job has a kitchen
// the quote's fronts carry their kitchen-wide numbers, listed in that order, a linked front once under its number; a
// job without one (nothing saved, or one photo) is exactly as before. Synthetic maps only.
import { describe, expect, it } from 'vitest';
import type { MapSpec } from './schema';
import { emptyKitchen, hasKitchen, KITCHEN_MIN_PHOTOS, link, quotePlan, syncKitchen, withKitchenNumbers } from './kitchen';
import { elevationDrawing, frontLabels, jobFronts, type PhotoMap } from './quoteFlow';

type R = [id: string, x0: number, y0: number, x1: number, y1: number, extra?: Record<string, unknown>];
function mk(rects: R[]): MapSpec {
  const lines: MapSpec['lines'] = {};
  const fronts = rects.map(([id, x0, y0, x1, y1, extra]) => {
    lines[`${id}t`] = [[0, y0], [10, y0]]; lines[`${id}b`] = [[0, y1], [10, y1]];
    lines[`${id}l`] = [[x0, 0], [x0, 10]]; lines[`${id}r`] = [[x1, 0], [x1, 10]];
    return { id, type: 'front', kind: 'door', sides: [`${id}t`, `${id}r`, `${id}b`, `${id}l`], ...(extra ?? {}) };
  });
  return { lines, fronts } as MapSpec;
}
// two photos, each: two base doors (A left, B right) and an upper door (U); p1's B is p2's A (linked by hand)
const two = (): PhotoMap[] => ['p1', 'p2'].map((photo) => ({
  photo, w: 1000, h: 800,
  map: mk([['A', 100, 400, 400, 750], ['B', 500, 400, 800, 750], ['U', 100, 50, 400, 300, { group: 'U' }]]),
}));
const IDS = ['p1', 'p2'];
const linked = (maps: PhotoMap[]) => link(syncKitchen(emptyKitchen(), maps, IDS), { photo: 'p1', front: 'B' }, { photo: 'p2', front: 'A' });
const SCALES = { p1: { frontId: 'A', widthMm: 600 }, p2: { frontId: 'B', widthMm: 600 } };

describe('when a job has a kitchen (same rule as the engine: saved, two photos or more)', () => {
  it('saved with two photos: yes; nothing saved yet, one photo, or not read: no', () => {
    const doc = linked(two());
    expect(KITCHEN_MIN_PHOTOS).toBe(2);
    expect(hasKitchen(doc, 1)).toBe(true);
    expect(hasKitchen(doc, 0)).toBe(false);                                   // numbered on this device, not saved yet
    expect(hasKitchen({ ...doc, order: ['p1'] }, 4)).toBe(false);
    expect(hasKitchen(null, 4)).toBe(false);
  });

  it('no kitchen: the very same maps come back (nothing changes on any screen)', () => {
    const maps = two();
    expect(withKitchenNumbers(maps, linked(maps), 0)).toBe(maps);
    expect(withKitchenNumbers(maps, null, 3)).toBe(maps);
    const before = jobFronts(maps, SCALES);
    expect(before.fronts.map((f) => f.label)).toEqual(before.fronts.map((f) => ({ kind: 'door', code: f.label!.code })));
  });
});

describe('kitchen numbers on the quote (D-211)', () => {
  it('each front carries its kitchen number beside its photo code; a linked front has one number in both photos', () => {
    const maps = withKitchenNumbers(two(), linked(two()), 2);
    expect(maps.map((m) => m.gids)).toEqual([{ A: 1, B: 2, U: 3 }, { A: 2, B: 5, U: 6 }]);
    const l1 = frontLabels(maps[0]!.map, null, maps[0]!.gids), l2 = frontLabels(maps[1]!.map, null, maps[1]!.gids);
    expect(l1.get('B')).toEqual({ kind: 'door', code: l1.get('B')!.code, gid: 2 });
    expect(l2.get('A')!.gid).toBe(2);
    expect(l1.get('B')!.code).toMatch(/^[BW]\d$/);                          // the photo's own code stays
  });

  it('the quote lists a linked front once, under its kitchen number, in kitchen-number order', () => {
    const plain = two();
    const doc = linked(plain);
    const maps = withKitchenNumbers(plain, doc, 2);
    const plan = quotePlan(doc, maps, SCALES);
    const r = jobFronts(maps, SCALES, 'mm', plan.skip, plan.typedW);
    const gids = r.fronts.map((f) => f.label!.gid);
    expect(gids).toEqual([1, 2, 3, 5, 6]);                                    // 2 once (p1/B and p2/A are one front)
    expect(new Set(gids).size).toBe(gids.length);
    expect(r.fronts.map((f) => f.key)).toEqual(['p1/A', 'p1/B', 'p1/U', 'p2/B', 'p2/U']);
    // a front with no number yet (drawn after the last save) comes after the numbered ones, by its code
    const late = maps.map((m) => (m.photo === 'p1' ? { ...m, gids: { A: 1, U: 3 } } : m));
    expect(jobFronts(late, SCALES, 'mm', plan.skip).fronts.filter((f) => f.photo === 'p1').map((f) => f.key)).toEqual(['p1/A', 'p1/U', 'p1/B']);
  });

  it('the drawing (Elevation screen) labels follow the same numbers', () => {
    const maps = withKitchenNumbers(two(), linked(two()), 2);
    const wall = { drawn: true, holes: [], base: null, counts: {}, fronts: [
      { id: 'A', label: 'B1', category: 'B', box: [0, 0.5, 0.3, 1] }, { id: 'B', label: 'B2', category: 'B', box: [0.4, 0.5, 0.7, 1] },
      { id: 'U', label: 'W1', category: 'W', box: [0, 0, 0.3, 0.3] }] };
    const withK = elevationDrawing(wall, maps[1]!.map, maps[1]!.gids)!;
    expect(withK.rects.map((r) => [r.label!.gid, r.label!.code])).toEqual([[2, 'B1'], [5, 'B2'], [6, 'W1']]);
    const without = elevationDrawing(wall, maps[1]!.map)!;
    expect(without.rects.map((r) => r.label)).toEqual([{ kind: 'door', code: 'B1' }, { kind: 'door', code: 'B2' }, { kind: 'door', code: 'W1' }]);
  });
});
