// T-053: pinch-zoom and pan inside a photo box.
import { describe, expect, it } from 'vitest';
import { toImage, toScreen } from './view';
import {
  clampView, clipInset, fitOf, isDoubleTap, isZoomed, PAN_MARGIN, panFrom, pinchFrom, refit, settle, stepZoom, viewBoxOf, ZOOM_MAX, ZOOM_STEP, zoomAround, zoomOf,
  type Frame,
} from './zoom';

const f: Frame = { imgW: 1800, imgH: 1200, boxW: 390, boxH: 300 };   // a phone photo box: letterbox top and bottom
const fit = fitOf(f);

describe('T-053 zoom limits', () => {
  it('fit is the smallest zoom: zooming out of fit stays at fit, centred', () => {
    const v = stepZoom(fit, -1, f);
    expect(v).toEqual(fit);
    expect(isZoomed(v, f)).toBe(false);
    expect(fit.tx).toBeCloseTo(0);
    expect(fit.ty).toBeCloseTo((300 - 1200 * fit.scale) / 2);
  });
  it('+ doubles the zoom around the box centre; the photo point there stays', () => {
    const c = toImage(fit, [195, 150]);
    const v = stepZoom(fit, 1, f);
    expect(zoomOf(v, f)).toBeCloseTo(ZOOM_STEP);
    const s = toScreen(v, c);
    expect(s[0]).toBeCloseTo(195);
    expect(s[1]).toBeCloseTo(150);
  });
  it('the zoom stops at ZOOM_MAX × fit', () => {
    let v = fit;
    for (let i = 0; i < 10; i++) v = stepZoom(v, 1, f);
    expect(zoomOf(v, f)).toBeCloseTo(ZOOM_MAX);
  });
  it('zoomed, the photo covers the box but for the margin at each edge', () => {
    const z = stepZoom(fit, 1, f);
    const far = clampView({ ...z, tx: 1000, ty: 1000 }, f);
    expect(far.tx).toBe(PAN_MARGIN);
    expect(far.ty).toBe(PAN_MARGIN);
    const other = clampView({ ...z, tx: -1e5, ty: -1e5 }, f);
    expect(other.tx).toBeCloseTo(390 - 1800 * z.scale - PAN_MARGIN);
    expect(other.ty).toBeCloseTo(300 - 1200 * z.scale - PAN_MARGIN);
  });
  it('a side smaller than the box (with margins) is centred', () => {
    const v = zoomAround(fit, [195, 150], 1.1, f);           // 1.1 × fit: the height still fits inside the box
    expect(v.ty).toBeCloseTo((300 - 1200 * v.scale) / 2);
  });
});

describe('T-053 gestures', () => {
  it('a pinch: the point between the fingers follows them, the zoom follows their spread', () => {
    const a0: [number, number] = [150, 150], b0: [number, number] = [250, 150];
    const mid = toImage(fit, [200, 150]);
    const v = pinchFrom(fit, a0, b0, [100, 150], [300, 150], f);   // spread × 2
    expect(zoomOf(v, f)).toBeCloseTo(2);
    const s = toScreen(v, mid);
    expect(s[0]).toBeCloseTo(200);
    expect(s[1]).toBeCloseTo(150);
  });
  it('pinching in past fit stays at fit; a pinch ending just above fit snaps to fit', () => {
    expect(pinchFrom(fit, [100, 150], [300, 150], [190, 150], [210, 150], f)).toEqual(fit);
    expect(settle(zoomAround(fit, [195, 150], 1.03, f), f)).toBeNull();
    expect(settle(zoomAround(fit, [195, 150], 1.5, f), f)).not.toBeNull();
  });
  it('one finger pans a zoomed photo by its travel', () => {
    const z = stepZoom(fit, 1, f);
    const v = panFrom(z, [200, 150], [180, 140], f);
    expect(v.tx).toBeCloseTo(z.tx - 20);
    expect(v.ty).toBeCloseTo(z.ty - 10);
    expect(v.scale).toBe(z.scale);
  });
  it('panning at fit does nothing', () => {
    expect(panFrom(fit, [200, 150], [100, 50], f)).toEqual(fit);
  });
  it('a double tap: two taps within 300 ms and 30 px', () => {
    expect(isDoubleTap({ t: 0, at: [10, 10] }, 250, [20, 20])).toBe(true);
    expect(isDoubleTap({ t: 0, at: [10, 10] }, 400, [10, 10])).toBe(false);
    expect(isDoubleTap({ t: 0, at: [10, 10] }, 100, [60, 10])).toBe(false);
    expect(isDoubleTap(null, 100, [10, 10])).toBe(false);
  });
});

describe('T-053 box changes and the SVG view', () => {
  it('a resized box keeps the zoom and the photo point at its centre', () => {
    const z = stepZoom(stepZoom(fit, 1, f), 1, f);
    const c = toImage(z, [195, 150]);
    const g: Frame = { ...f, boxW: 844, boxH: 300 };
    const v = refit(z, f, g)!;
    expect(zoomOf(v, g)).toBeCloseTo(zoomOf(z, f));
    const s = toScreen(v, c);
    expect(s[0]).toBeCloseTo(422);
    expect(s[1]).toBeCloseTo(150);
    expect(refit(null, f, g)).toBeNull();
  });
  it('the viewBox maps the photo exactly like the view', () => {
    const z = stepZoom(fit, 1, f);
    const [x, y, w, h] = viewBoxOf(z, 390, 300);
    const p: [number, number] = [900, 600];
    const s = toScreen(z, p);
    expect((p[0] - x) * (390 / w)).toBeCloseTo(s[0]);
    expect((p[1] - y) * (300 / h)).toBeCloseTo(s[1]);
  });
});

describe('T-053 r3 a zoomed picture stays in its box', () => {
  it('the clip keeps exactly the part of the picture that lies inside its layout box', () => {
    const g: Frame = { imgW: 400, imgH: 300, boxW: 400, boxH: 300 };   // the preview: the picture's own box, fit = 1
    expect(clipInset(fitOf(g), 400, 300)).toEqual([0, 0, 0, 0]);
    const z = { scale: 2, tx: -100, ty: -50 };
    const [top, right, bottom, left] = clipInset(z, 400, 300);
    expect(left).toBeCloseTo(50);            // local x 50 → screen 0
    expect(400 - right).toBeCloseTo(250);    // local x 250 → screen 400
    expect(top).toBeCloseTo(25);
    expect(300 - bottom).toBeCloseTo(175);
  });
});
