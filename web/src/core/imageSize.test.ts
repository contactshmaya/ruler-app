// Photo size from the first bytes. All bytes here are made up in the test (synthetic headers, no photo content).
import { describe, expect, it } from 'vitest';
import { decodedFits, decodePlan, imageHeaderSize } from './imageSize';

const be16 = (n: number) => [(n >> 8) & 255, n & 255];
const be32 = (n: number) => [(n >>> 24) & 255, (n >> 16) & 255, (n >> 8) & 255, n & 255];
const le16 = (n: number) => [n & 255, (n >> 8) & 255];
const le32 = (n: number) => [n & 255, (n >> 8) & 255, (n >> 16) & 255, (n >>> 24) & 255];
const str = (s: string) => [...s].map((c) => c.charCodeAt(0));

/** A JPEG header: SOI, optional EXIF APP1 with an orientation, a big APP2 block, SOF0 w × h, then SOS. */
function jpeg(w: number, h: number, orientation?: number, le = true, sof = 0xc0) {
  const out: number[] = [0xff, 0xd8];
  if (orientation !== undefined) {
    const u16 = le ? le16 : be16;
    const u32 = le ? le32 : be32;
    const tiff = [...str(le ? 'II' : 'MM'), ...u16(42), ...u32(8), ...u16(2),
      ...u16(0x0100), ...u16(3), ...u32(1), ...u16(w), 0, 0,             // ImageWidth (not used)
      ...u16(0x0112), ...u16(3), ...u32(1), ...u16(orientation), 0, 0,   // Orientation
      ...u32(0)];
    const body = [...str('Exif'), 0, 0, ...tiff];
    out.push(0xff, 0xe1, ...be16(body.length + 2), ...body);
  }
  const big = new Array(70000).fill(0x20);                               // a long XMP-like block before the size
  out.push(0xff, 0xe2, ...be16(65535), ...big.slice(0, 65533));
  out.push(0xff, sof, ...be16(17), 8, ...be16(h), ...be16(w), 3, 1, 0x11, 0, 2, 0x11, 1, 3, 0x11, 1);
  out.push(0xff, 0xda, 0, 2);
  return new Uint8Array(out);
}

function png(w: number, h: number) {
  return new Uint8Array([0x89, ...str('PNG'), 13, 10, 26, 10, ...be32(13), ...str('IHDR'), ...be32(w), ...be32(h), 8, 6, 0, 0, 0]);
}

const box = (type: string, body: number[]) => [...be32(body.length + 8), ...str(type), ...body];
function heic(sizes: [number, number][], rot?: number) {
  const props = sizes.map(([w, h]) => box('ispe', [0, 0, 0, 0, ...be32(w), ...be32(h)]));
  const meta = box('meta', [0, 0, 0, 0, ...box('iprp', box('ipco', [...props.flat(), ...(rot !== undefined ? box('irot', [rot]) : [])]))]);
  // image data after meta holds bytes that look like a box name: never read
  return new Uint8Array([...box('ftyp', [...str('heic'), 0, 0, 0, 0]), ...meta, ...box('mdat', [...str('ispe'), 0, 0, 0, 0, ...be32(99999), ...be32(99999)])]);
}

describe('photo size from the first bytes', () => {
  it('JPEG: size from the frame header, after big blocks; EXIF 5–8 turns it upright', () => {
    expect(imageHeaderSize(jpeg(8064, 6048))).toEqual({ w: 8064, h: 6048 });
    expect(imageHeaderSize(jpeg(8064, 6048, 1))).toEqual({ w: 8064, h: 6048 });
    expect(imageHeaderSize(jpeg(8064, 6048, 3))).toEqual({ w: 8064, h: 6048 });
    expect(imageHeaderSize(jpeg(8064, 6048, 6))).toEqual({ w: 6048, h: 8064 });          // phone held upright
    expect(imageHeaderSize(jpeg(8064, 6048, 8, false))).toEqual({ w: 6048, h: 8064 });   // big-endian EXIF
    expect(imageHeaderSize(jpeg(4000, 3000, 6, true, 0xc2))).toEqual({ w: 3000, h: 4000 }); // progressive
  });

  it('PNG, HEIC (largest picture, rotation; image data never read), unknown → null', () => {
    expect(imageHeaderSize(png(1800, 1200))).toEqual({ w: 1800, h: 1200 });
    expect(imageHeaderSize(heic([[512, 512], [8064, 6048], [320, 240]]))).toEqual({ w: 8064, h: 6048 });
    expect(imageHeaderSize(heic([[8064, 6048]], 1))).toEqual({ w: 6048, h: 8064 });
    expect(imageHeaderSize(heic([[8064, 6048]], 2))).toEqual({ w: 8064, h: 6048 });
    expect(imageHeaderSize(new Uint8Array([1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12]))).toBeNull();
    expect(imageHeaderSize(jpeg(100, 100).slice(0, 2000))).toBeNull();                   // cut before the size
    expect(imageHeaderSize(new Uint8Array())).toBeNull();
  });

  it('decode plan: big photos straight to the ≤ 2016 px work size, small ones as they are', () => {
    expect(decodePlan({ w: 8064, h: 6048 })).toEqual({ longSide: 8064, resize: { w: 2016, h: 1512 } });
    expect(decodePlan({ w: 6048, h: 8064 })).toEqual({ longSide: 8064, resize: { w: 1512, h: 2016 } });
    expect(decodePlan({ w: 1800, h: 1200 })).toEqual({ longSide: 1800, resize: null });
    expect(decodePlan({ w: 1000, h: 667 })).toEqual({ longSide: 1000, resize: null });    // < 1600: the size rule still sees 1000
  });

  it('checks what the decoder gave', () => {
    expect(decodedFits({ w: 2016, h: 1512 }, { w: 2016, h: 1512 })).toBe('ok');
    expect(decodedFits({ w: 2015, h: 1512 }, { w: 2016, h: 1512 })).toBe('ok');
    expect(decodedFits({ w: 2016, h: 1512 }, { w: 1512, h: 2016 })).toBe('swap');
    expect(decodedFits({ w: 6048, h: 8064 }, { w: 1512, h: 2016 })).toBe('other');
  });
});
