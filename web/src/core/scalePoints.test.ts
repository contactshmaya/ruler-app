// T-054 / T-055: the scale screen's tile points (cross, touch target, tap vs scroll, drag, magnifier).
import { describe, expect, it } from 'vitest';
import { clampToImage, CROSS_ARM, CROSS_GAP, crossArms, dragTo, grabOffset, HANDLE_R, isTap, loupe, LOUPE_SIZE, LOUPE_ZOOM, pickPoint, trimLine, labelClear, PHOTO_INSET, viewBoxOf } from './scalePoints';
import { fitView, toImage, toScreen } from './view';

const v = fitView(1800, 1200, 390, 260, 0);   // a 390 px wide phone photo box: 0.2167 screen px per image px

describe('T-054 the tile points', () => {
  it('a touch within 22 px picks the nearest point; further away picks none', () => {
    const far: [number, number][] = [[500, 600], [1200, 600]];
    const s = toScreen(v, far[0]!);
    expect(pickPoint(v, far, [s[0] + 15, s[1] + 15])).toBe(0);
    expect(pickPoint(v, far, [s[0] - HANDLE_R - 1, s[1]])).toBe(null);
    const near: [number, number][] = [[500, 600], [600, 600]];   // both targets overlap: the nearer one wins
    expect(pickPoint(v, near, toScreen(v, [560, 600]))).toBe(1);
    expect(pickPoint(v, near, toScreen(v, [540, 600]))).toBe(0);
  });
  it('a tap moves less than the slop; a swipe is no tap', () => {
    expect(isTap([10, 10], [14, 13])).toBe(true);
    expect(isTap([10, 10], [10, 30])).toBe(false);
  });
  it('a drag follows the finger with the grab offset kept, on the photo', () => {
    const p: [number, number] = [500, 600];
    const s = toScreen(v, p);
    const grab = grabOffset(v, p, [s[0] + 5, s[1] - 5]);
    const to = dragTo(v, [s[0] + 5 + 20, s[1] - 5 + 10], grab, 1800, 1200);
    expect(to[0]).toBeCloseTo(500 + 20 / v.scale, 6);
    expect(to[1]).toBeCloseTo(600 + 10 / v.scale, 6);
    expect(grabOffset(v, p, s)).toEqual([0, 0]);       // a pen pressed on the point: no offset
    expect(clampToImage([-5, 1300], 1800, 1200)).toEqual([0, 1200]);
  });
  it('the cross: four arms with a gap at the point, in screen px', () => {
    const arms = crossArms([100, 100], v.scale);
    expect(arms).toHaveLength(4);
    for (const [a, b] of arms) {
      const near = Math.min(Math.hypot(a[0] - 100, a[1] - 100), Math.hypot(b[0] - 100, b[1] - 100)) * v.scale;
      const len = Math.hypot(b[0] - a[0], b[1] - a[1]) * v.scale;
      expect(near).toBeCloseTo(CROSS_GAP, 6);
      expect(len).toBeCloseTo(CROSS_ARM, 6);
    }
  });
  it('the magnifier: above the finger, below it near the top, inside the box, centred on the point', () => {
    const low = loupe(v, [900, 1100], 390, 260);
    const s = toScreen(v, [900, 1100]);
    expect(low.top + low.size).toBeLessThanOrEqual(s[1]);
    expect(low.view[2]).toBeCloseTo(LOUPE_SIZE / (v.scale * LOUPE_ZOOM), 6);
    expect(low.view[0] + low.view[2] / 2).toBeCloseTo(900, 6);
    const high = loupe(v, [10, 20], 390, 260);
    expect(high.top).toBeGreaterThan(toScreen(v, [10, 20])[1]);
    expect(high.left).toBe(0);
    const right = loupe(v, [1795, 600], 390, 260);
    expect(right.left + right.size).toBeLessThanOrEqual(390);
  });
  it('the tile line stops short of each point (the gap stays clear); none when the points nearly meet', () => {
    expect(trimLine([0, 0], [100, 0], 10)).toEqual([[10, 0], [90, 0]]);
    expect(trimLine([0, 0], [15, 0], 10)).toBe(null);
  });
  it('r2: the photo sits PHOTO_INSET inside its box, so a corner point keeps its whole target in the box', () => {
    const w = fitView(1800, 1200, 844, 242, PHOTO_INSET);
    const corner = toScreen(w, [1800, 1200]);
    expect(corner[0] + HANDLE_R).toBeLessThanOrEqual(844 + 1e-9);
    expect(corner[1] + HANDLE_R).toBeLessThanOrEqual(242 + 1e-9);
    const top = toScreen(w, [0, 0]);
    expect(top[0] - HANDLE_R).toBeGreaterThanOrEqual(-1e-9);
    expect(top[1] - HANDLE_R).toBeGreaterThanOrEqual(-1e-9);
    // the viewBox draws image px where the view says: the box corners map back to the viewBox corners
    const [x, y, bw, bh] = viewBoxOf(w, 844, 242);
    expect(toImage(w, [0, 0])).toEqual([x, y]);
    expect(toImage(w, [844, 242])[0]).toBeCloseTo(x + bw, 6);
    expect(toImage(w, [844, 242])[1]).toBeCloseTo(y + bh, 6);
  });
  it('r2: a label that would touch a cross moves away from it; a far label stays', () => {
    const k = 0.2, fs = 45;
    expect(labelClear([500, 600], [[1500, 600]], k, fs, 2)).toEqual([500, 600]);
    const below = labelClear([500, 600], [[480, 580]], k, fs, 2);     // the cross just above-left: the label goes down
    expect(below[0]).toBe(500);
    expect(below[1]).toBeGreaterThan(600);
    const reach = (CROSS_GAP + CROSS_ARM + 4) / k;
    expect(below[1] - 580).toBeGreaterThanOrEqual(reach + 0.6 * fs - 1e-9);
    const above = labelClear([500, 600], [[510, 620]], k, fs, 2);     // the cross just below: the label goes up
    expect(above[1]).toBeLessThan(600);
  });
});
