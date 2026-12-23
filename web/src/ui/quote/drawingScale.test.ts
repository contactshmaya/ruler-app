// T-045 follow-up (Vera nit b): the Openings drawing's scale watcher makes one ResizeObserver per element and cleans up.
// No DOM in the test run: a fake <svg> and a fake observer class.
import { describe, expect, it } from 'vitest';
import { drawingScale, watchDrawingScale, type ScaledEl } from './drawingScale';

// a tall box by default, so the width decides (T-050: the scale is the smaller of the width and height ratios)
const fakeSvg = (screenW: number, vbW: number, screenH = 1e6, vbH = 1) => {
  const el = { w: screenW, h: screenH, viewBox: { baseVal: { width: vbW, height: vbH } }, getBoundingClientRect: () => ({ width: el.w, height: el.h }) };
  return el;
};

function fakeObserver() {
  const made: { cb: () => void; observed: unknown[]; disconnected: number }[] = [];
  class RO {
    rec: (typeof made)[number];
    constructor(cb: () => void) { this.rec = { cb, observed: [], disconnected: 0 }; made.push(this.rec); }
    observe(el: unknown) { this.rec.observed.push(el); }
    disconnect() { this.rec.disconnected++; }
  }
  return { RO, made };
}

describe('T-045 follow-up: drawing scale', () => {
  it('screen px per drawing unit; nothing while the viewBox has no width', () => {
    expect(drawingScale(fakeSvg(500, 1000))).toBe(0.5);
    expect(drawingScale(fakeSvg(500, 0))).toBeNull();
    expect(drawingScale(fakeSvg(500, 1000, 400, 0))).toBeNull();
    expect(drawingScale({ viewBox: { baseVal: null }, getBoundingClientRect: () => ({ width: 500, height: 400 }) })).toBeNull();
  });
  it('a box capped in height (sideways phone): the height ratio decides (T-050)', () => {
    expect(drawingScale(fakeSvg(1000, 1000, 300, 600))).toBe(0.5);
  });
  it('one observer on the element: reads at once and on each resize, disconnects on cleanup', () => {
    const { RO, made } = fakeObserver();
    const el = fakeSvg(500, 1000);
    const seen: number[] = [];
    const stop = watchDrawingScale(el, (s) => seen.push(s), RO);
    expect(made).toHaveLength(1);
    expect(made[0]!.observed).toEqual([el]);
    expect(seen).toEqual([0.5]);
    el.w = 800;
    made[0]!.cb();
    made[0]!.cb();
    expect(made).toHaveLength(1);                 // resizes reuse the same observer
    expect(seen).toEqual([0.5, 0.8, 0.8]);
    stop();
    expect(made[0]!.disconnected).toBe(1);
  });
  it('without ResizeObserver it still reads once and makes no observer', () => {
    const seen: number[] = [];
    const stop = watchDrawingScale(fakeSvg(300, 600) as ScaledEl, (s) => seen.push(s), undefined);
    expect(seen).toEqual([0.5]);
    stop();
  });
});
