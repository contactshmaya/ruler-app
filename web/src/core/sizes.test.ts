// Snap to standard sizes (Yuval 8(a)): synthetic sizes only. Rule values come from schema/size-rules.json.
import { describe, expect, it } from 'vitest';
import rules from '../../../schema/size-rules.json';
import type { MapSpec } from './schema';
import { jobFronts, type PhotoMap } from './quoteFlow';
import { SIZE_RULES, snapMm, snapSizes, type SizeRules, type SizedFront } from './sizes';

const G = SIZE_RULES.gapMm;

describe('snap one size', () => {
  it('reads every rule value from the data file (Yuval changes data, not code)', () => {
    expect(SIZE_RULES).toEqual({ gapMm: rules.gap_mm, nearMm: rules.near_mm, sameMm: rules.same_mm,
      widthsMm: rules.widths_mm, heightsMm: rules.heights_mm });
    expect(rules.status).toBe('provisional');
    expect(rules.us.status).toMatch(/provisional/);
  });

  it('795 and 800 both become 800 − gap; 595 and 600 both 600 − gap', () => {
    for (const raw of [795, 800, 800 - G, 803]) expect(snapMm(raw, 'w')).toEqual({ mm: 800 - G, std: 800 });
    for (const raw of [595, 600, 591]) expect(snapMm(raw, 'w')).toEqual({ mm: 600 - G, std: 600 });
  });

  it('far from every standard size: the raw size stays', () => {
    expect(snapMm(655, 'w')).toEqual({ mm: 655, std: null });
    expect(snapMm(0, 'w')).toEqual({ mm: 0, std: null });
    expect(snapMm(Number.NaN, 'h').std).toBeNull();
  });

  it('widths and heights have their own standard lists', () => {
    expect(snapMm(718, 'h')).toEqual({ mm: 720 - G, std: 720 });
    expect(snapMm(718, 'w').std).toBeNull();                 // 720 is a height, not a width
  });

  it('another rule set (e.g. Yuval\'s answer) changes the result without code changes', () => {
    const r: SizeRules = { ...SIZE_RULES, gapMm: 4, nearMm: 5 };
    expect(snapMm(795, 'w', r)).toEqual({ mm: 796, std: 800 });
    expect(snapMm(780, 'w', r).std).toBeNull();
  });
});

const fr = (key: string, w: number, h: number, extra: Partial<SizedFront> = {}): SizedFront =>
  ({ key, id: key, photo: 'p1', kind: 'door', widthMm: w, heightMm: h, ...extra });

describe('identical fronts get one size', () => {
  it('two doors 795 and 802 wide (look identical) get the same snapped size; the raw stays in the input', () => {
    const r = snapSizes([fr('a', 795, 713), fr('b', 802, 719)]);
    expect(r.get('a')!.w).toBe(800 - G);
    expect(r.get('a')).toEqual({ ...r.get('b')!, group: r.get('a')!.group });
    expect(r.get('a')!.h).toBe(720 - G);
  });

  it('identical but not near a standard size: both get their mean (one size), not snapped', () => {
    const r = snapSizes([fr('a', 650, 500), fr('b', 656, 504)]);
    expect([r.get('a')!.w, r.get('b')!.w]).toEqual([653, 653]);
    expect(r.get('a')!.stdW).toBeNull();
  });

  it('a different kind, another photo or a real size difference is not grouped', () => {
    const r = snapSizes([fr('a', 650, 500), fr('b', 656, 504, { kind: 'drawer' }), fr('c', 650, 500, { photo: 'p2' }), fr('d', 680, 500)]);
    expect(new Set([...r.values()].map((x) => x.group)).size).toBe(4);
  });

  it('"same size as" links group fronts even when their photo sizes differ', () => {
    const r = snapSizes([fr('a', 600, 700), fr('b', 520, 640, { sizeLike: 'a' })]);
    expect(r.get('a')!.group).toBe(r.get('b')!.group);
  });

  it('the typed width (the scale, D-111) stays exact, for its whole group', () => {
    const r = snapSizes([fr('a', 600, 713, { typedW: true }), fr('b', 604, 716)]);
    expect([r.get('a')!.w, r.get('b')!.w]).toEqual([600, 600]);
    expect(r.get('a')!.h).toBe(720 - G);                       // the height is still an estimate: snapped
  });
});

describe('job fronts carry the raw and the snapped size', () => {
  // px: two doors 300 × 357 and 298 × 357 (one a little narrower in the photo), a third 400 wide
  const MAP: MapSpec = {
    lines: { T: [[0, 0], [2000, 0]], B: [[0, 357], [2000, 357]], L: [[0, 0], [0, 900]], C: [[300, 0], [300, 900]],
      R: [[598, 0], [598, 900]], E: [[998, 0], [998, 900]] },
    fronts: [
      { id: 'D1', type: 'front', kind: 'door', sides: ['T', 'C', 'B', 'L'] },
      { id: 'D2', type: 'front', kind: 'door', sides: ['T', 'R', 'B', 'C'] },
      { id: 'D3', type: 'front', kind: 'door', sides: ['T', 'E', 'B', 'R'] },
    ],
  };
  const PM: PhotoMap[] = [{ photo: 'p1', map: MAP, w: 2000, h: 900 }];

  it('raw kept for the quote, snapped for the screens; typed front exact', () => {
    const r = jobFronts(PM, { p1: { frontId: 'D3', widthMm: 800 } });   // 2 mm per px
    const by = (id: string) => r.fronts.find((f) => f.id === id)!;
    expect([by('D1').widthMm, by('D2').widthMm]).toEqual([600, 596]);    // raw estimates
    expect([by('D1').snapWidthMm, by('D2').snapWidthMm]).toEqual([600 - G, 600 - G]);
    expect(by('D1').heightMm).toBe(714);
    expect(by('D1').snapHeightMm).toBe(720 - G);
    expect([by('D3').widthMm, by('D3').snapWidthMm]).toEqual([800, 800]);   // typed by the carpenter
  });
});
