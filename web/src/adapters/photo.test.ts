// The photo adapter never decodes a big photo at full size (iOS memory cap). The browser's decoder and canvas are
// stand-ins here; the file bytes are a made-up PNG header (synthetic, no photo content).
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { toWorkImage } from './photo';

const be32 = (n: number) => [(n >>> 24) & 255, (n >> 16) & 255, (n >> 8) & 255, n & 255];
const pngHeader = (w: number, h: number) =>
  new Blob([new Uint8Array([0x89, 0x50, 0x4e, 0x47, 13, 10, 26, 10, ...be32(13), 0x49, 0x48, 0x44, 0x52, ...be32(w), ...be32(h), 8, 6, 0, 0, 0])]);

type Opts = { resizeWidth?: number; resizeHeight?: number; imageOrientation?: string };
let calls: Opts[];
let drawn: number[][];
let canvas: { width: number; height: number };

function stubBrowser(decoder: (o: Opts) => { width: number; height: number }) {
  calls = [];
  drawn = [];
  vi.stubGlobal('createImageBitmap', async (_b: Blob, o: Opts) => {
    calls.push(o);
    return { ...decoder(o), close: () => {} };
  });
  vi.stubGlobal('document', {
    createElement: () => {
      canvas = {
        width: 0, height: 0,
        getContext: () => ({ drawImage: (_b: unknown, ...xs: number[]) => drawn.push(xs) }),
        toBlob: (cb: (b: Blob) => void) => cb(new Blob([new Uint8Array([0xff, 0xd8, 0xff, 0xd9])], { type: 'image/jpeg' })),
      } as never;
      return canvas;
    },
  });
}

describe('photo adapter: work image', () => {
  beforeEach(() => vi.unstubAllGlobals());
  afterEach(() => vi.unstubAllGlobals());

  it('a 48 MP photo is decoded straight to 2016 px (never at full size), long side kept for the size rule', async () => {
    stubBrowser((o) => ({ width: o.resizeWidth ?? 8064, height: o.resizeHeight ?? 6048 }));
    const w = await toWorkImage(pngHeader(8064, 6048));
    expect(calls).toEqual([{ imageOrientation: 'from-image', resizeWidth: 2016, resizeHeight: 1512, resizeQuality: 'high' }]);
    expect(w).toMatchObject({ longSide: 8064, width: 2016, height: 1512, contentType: 'image/jpeg' });
    expect(drawn).toEqual([[0, 0, 2016, 1512]]);
    expect(canvas.width).toBe(0);                                   // pixels freed at once
  });

  it('a browser that sizes before turning the photo upright is asked again with the sides swapped', async () => {
    // the photo is stored landscape with "turn 90°": upright it is 1512 × 2016; this decoder turns after sizing
    stubBrowser((o) => (o.resizeWidth ? { width: o.resizeHeight!, height: o.resizeWidth } : { width: 6048, height: 8064 }));
    const w = await toWorkImage(pngHeader(6048, 8064));
    expect(calls.map((c) => [c.resizeWidth, c.resizeHeight])).toEqual([[1512, 2016], [2016, 1512]]);
    expect(w).toMatchObject({ longSide: 8064, width: 1512, height: 2016 });
  });

  it('a photo already ≤ 2016 px is decoded as is; a small one keeps its long side (< 1600 rule)', async () => {
    stubBrowser(() => ({ width: 1000, height: 667 }));
    const w = await toWorkImage(pngHeader(1000, 667));
    expect(calls).toEqual([{ imageOrientation: 'from-image' }]);
    expect(w).toMatchObject({ longSide: 1000, width: 1000, height: 667 });
  });

  it('a decoder that ignores the size still gives a ≤ 2016 px work image', async () => {
    stubBrowser(() => ({ width: 8064, height: 6048 }));
    const w = await toWorkImage(pngHeader(8064, 6048));
    expect(w).toMatchObject({ longSide: 8064, width: 2016, height: 1512 });
  });

  it('a file the decoder cannot read is refused as PHOTO_TYPE', async () => {
    vi.stubGlobal('createImageBitmap', async () => { throw new Error('decode'); });
    await expect(toWorkImage(pngHeader(1800, 1200))).rejects.toThrow('PHOTO_TYPE');
  });
});
