// T-111 r2: front labels shorten to the code, or go, when the front is too narrow on screen (owner's eye, phone).
import { describe, expect, it } from 'vitest';
import { fitLabel, quadWidth } from './labels';

const measure = (s: string) => s.length * 7;   // 7 px a character

describe('front labels (T-111 r2)', () => {
  it('quadWidth = the shorter of the top and bottom edges', () => {
    expect(quadWidth([[0, 0], [100, 0], [90, 50], [10, 50]])).toBe(80);
    expect(quadWidth([[0, 0], [30, 40], [30, 90], [0, 50]])).toBe(50);
    expect(quadWidth([])).toBe(0);
  });

  it('full label when it fits, else the code, else nothing', () => {
    expect(fitLabel('U3 · Door', 'U3', 200, measure)).toBe('U3 · Door');      // 63 + 8
    expect(fitLabel('U3 · Door', 'U3', 71, measure)).toBe('U3 · Door');
    expect(fitLabel('U3 · Door', 'U3', 70, measure)).toBe('U3');
    expect(fitLabel('U3 · Door', 'U3', 22, measure)).toBe('U3');
    expect(fitLabel('U3 · Door', 'U3', 21, measure)).toBeNull();
  });
});

describe('phone start view (T-111 r2)', async () => {
  const { startView, fitView } = await import('./view');
  const fronts: [number, number][] = [[200, 132], [1400, 132], [1400, 1060], [200, 1060]];
  it('a narrow canvas starts on the cabinet area, a wide one on the whole photo', () => {
    const phone = startView(1800, 1200, 390, 600, fronts);
    expect(phone.fitScale).toBeCloseTo(fitView(1800, 1200, 390, 600).scale, 9);
    expect(phone.view.scale).toBeGreaterThan(phone.fitScale);
    const left = 200 * phone.view.scale + phone.view.tx, right = 1400 * phone.view.scale + phone.view.tx;
    expect(left).toBeGreaterThanOrEqual(0);
    expect(right).toBeLessThanOrEqual(390);
    expect(right - left).toBeGreaterThan(390 * 0.85);                     // the cabinets fill the width
    expect(startView(1800, 1200, 1366, 900, fronts).view).toEqual(fitView(1800, 1200, 1366, 900));
    expect(startView(1800, 1200, 390, 600, null).view).toEqual(fitView(1800, 1200, 390, 600));
    expect(startView(1800, 1200, 390, 600, [[0, 0], [1800, 1200]]).view).toEqual(fitView(1800, 1200, 390, 600));   // no zoom-in: whole photo
  });
});
