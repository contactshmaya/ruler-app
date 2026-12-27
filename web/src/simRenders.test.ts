// T-134 (small fix): the demo keeps the colours it has already received (core/simRenders.ts). Synthetic ids only.
import { describe, expect, it } from 'vitest';
import { createRenderCache, SIM_KEEP_RENDERS, simBusy, simShouldPaint } from './core/simRenders';

describe('sim: kept colours (going back is instant)', () => {
  it('a received colour is kept for its photo and found again', () => {
    const c = createRenderCache();
    expect(c.get('p1', 'AC09')).toBeUndefined();
    expect(c.put('p1', 'AC09', 'blob:a')).toEqual([]);
    expect(c.put('p1', 'AC02', 'blob:b')).toEqual([]);
    expect(c.get('p1', 'AC09')).toBe('blob:a');           // back to the first colour: kept, no new render
    expect(c.get('p1', 'AC02')).toBe('blob:b');
    expect(c.get('p2', 'AC09')).toBeUndefined();          // per photo
    expect(c.size).toBe(2);
  });

  it('memory is bounded: past the cap the oldest goes and its URL is handed back to release', () => {
    expect(SIM_KEEP_RENDERS).toBe(36);
    const c = createRenderCache(3);
    c.put('p', 'A', 'blob:1'); c.put('p', 'B', 'blob:2'); c.put('p', 'C', 'blob:3');
    expect(c.put('p', 'D', 'blob:4')).toEqual(['blob:1']);
    expect(c.size).toBe(3);
    expect(c.get('p', 'A')).toBeUndefined();
    expect(c.get('p', 'D')).toBe('blob:4');
  });

  it('a second copy of the same colour replaces the first and releases it', () => {
    const c = createRenderCache();
    c.put('p', 'A', 'blob:1');
    expect(c.put('p', 'A', 'blob:2')).toEqual(['blob:1']);
    expect(c.put('p', 'A', 'blob:2')).toEqual([]);
    expect(c.size).toBe(1);
  });

  it('dropping a photo or closing the page hands back every URL', () => {
    const c = createRenderCache();
    c.put('p1', 'A', 'blob:1'); c.put('p2', 'A', 'blob:2'); c.put('p1', 'B', 'blob:3');
    expect(c.dropPhoto('p1').sort()).toEqual(['blob:1', 'blob:3']);
    expect(c.clear()).toEqual(['blob:2']);
    expect(c.size).toBe(0);
  });
});

describe('sim: when to paint, when to show the busy band', () => {
  const base = { mapped: true, chosen: true, kept: false, painting: false, failed: false };
  it('paints a chosen colour that is not kept, once the photo is mapped and nothing else paints', () => {
    expect(simShouldPaint(base)).toBe(true);
    expect(simShouldPaint({ ...base, kept: true })).toBe(false);      // going back: no new render, nothing counted
    expect(simShouldPaint({ ...base, painting: true })).toBe(false);
    expect(simShouldPaint({ ...base, mapped: false })).toBe(false);
    expect(simShouldPaint({ ...base, chosen: false })).toBe(false);
  });
  it('a failed colour is not asked again on its own (no loop, no second count after a time-out)', () => {
    expect(simShouldPaint({ ...base, failed: true })).toBe(false);
  });
  it('a kept colour shows without the band even while another colour paints', () => {
    expect(simBusy({ mapping: false, painting: true, kept: true })).toBeNull();
    expect(simBusy({ mapping: false, painting: true, kept: false })).toBe('painting');
    expect(simBusy({ mapping: true, painting: true, kept: true })).toBe('mapping');
    expect(simBusy({ mapping: false, painting: false, kept: false })).toBeNull();
  });
});
