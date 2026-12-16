// Photo size from the file's first bytes (no DOM, no decoding): lets the photo adapter decode a big phone photo
// straight to the ≤ 2016 px work image instead of the full 48 MP picture (iOS memory cap, app-CLAUDE §6a).
// Sizes are as the photo is shown upright (EXIF orientation 5–8 and HEIC 90° / 270° rotation swap width and height).
import { workSize, WORK_LONG_SIDE } from './shell';

export interface HeaderSize { w: number; h: number }

const u16 = (b: Uint8Array, i: number, le = false) => (le ? b[i]! | (b[i + 1]! << 8) : (b[i]! << 8) | b[i + 1]!);
const u32 = (b: Uint8Array, i: number, le = false) =>
  le ? (u16(b, i, true) + u16(b, i + 2, true) * 65536) : (u16(b, i) * 65536 + u16(b, i + 2));
const ascii = (b: Uint8Array, i: number, n: number) => String.fromCharCode(...b.subarray(i, i + n));
const ok = (w: number, h: number): HeaderSize | null => (w > 0 && h > 0 ? { w, h } : null);
const turn = (s: HeaderSize | null, swap: boolean) => (s && swap ? { w: s.h, h: s.w } : s);

/** EXIF orientation from a JPEG APP1 "Exif" segment body (starts at `i`, `n` bytes); 1 when unknown. */
function exifOrientation(b: Uint8Array, i: number, n: number): number {
  if (n < 14 || ascii(b, i, 4) !== 'Exif') return 1;
  const t = i + 6;                                         // TIFF header
  const le = ascii(b, t, 2) === 'II';
  if (!le && ascii(b, t, 2) !== 'MM') return 1;
  const ifd = t + u32(b, t + 4, le);
  if (ifd + 2 > i + n) return 1;
  const count = u16(b, ifd, le);
  for (let k = 0; k < count; k++) {
    const e = ifd + 2 + k * 12;
    if (e + 12 > i + n) break;
    if (u16(b, e, le) === 0x0112) return u16(b, e + 8, le);
  }
  return 1;
}

function jpeg(b: Uint8Array): HeaderSize | null {
  let i = 2;
  let orient = 1;
  while (i + 4 <= b.length) {
    if (b[i] !== 0xff) return null;
    const m = b[i + 1]!;
    if (m === 0xff) { i++; continue; }                     // fill byte
    if (m === 0xd8 || (m >= 0xd0 && m <= 0xd7) || m === 0x01) { i += 2; continue; }
    const len = u16(b, i + 2);
    if (len < 2) return null;
    if (m === 0xe1 && orient === 1) orient = exifOrientation(b, i + 4, len - 2);
    // SOF0–SOF15 except DHT (C4), JPG (C8), DAC (CC)
    if (m >= 0xc0 && m <= 0xcf && m !== 0xc4 && m !== 0xc8 && m !== 0xcc) {
      if (i + 9 > b.length) return null;
      return turn(ok(u16(b, i + 7), u16(b, i + 5)), orient >= 5 && orient <= 8);
    }
    if (m === 0xda || m === 0xd9) return null;             // image data before any size: not readable here
    i += 2 + len;
  }
  return null;
}

function png(b: Uint8Array): HeaderSize | null {
  return b.length >= 24 && ascii(b, 12, 4) === 'IHDR' ? ok(u32(b, 16), u32(b, 20)) : null;
}

function webp(b: Uint8Array): HeaderSize | null {
  if (b.length < 30) return null;
  const kind = ascii(b, 12, 4);
  if (kind === 'VP8 ') return ok(u16(b, 26, true) & 0x3fff, u16(b, 28, true) & 0x3fff);
  if (kind === 'VP8L') {
    const v = u32(b, 21, true);
    return ok((v & 0x3fff) + 1, ((v >>> 14) & 0x3fff) + 1);
  }
  if (kind === 'VP8X') return ok(1 + (b[24]! | (b[25]! << 8) | (b[26]! << 16)), 1 + (b[27]! | (b[28]! << 8) | (b[29]! << 16)));
  return null;
}

/** HEIC / AVIF: inside the top-level 'meta' box, the largest 'ispe' (image spatial extent) is the main picture;
 * 'irot' turns it. Image data ('mdat') is never scanned. */
function heif(b: Uint8Array): HeaderSize | null {
  let start = -1;
  let end = -1;
  for (let i = 0; i + 8 <= b.length;) {
    let size = u32(b, i);
    const type = ascii(b, i + 4, 4);
    if (size === 1) {                                      // 64-bit size
      if (i + 16 > b.length) return null;
      size = u32(b, i + 8) * 2 ** 32 + u32(b, i + 12);
    } else if (size === 0) size = b.length - i;
    if (size < 8) return null;
    if (type === 'meta') { start = i + 12; end = Math.min(b.length, i + size); break; }
    i += size;
  }
  if (start < 0) return null;
  let best: HeaderSize | null = null;
  let rot = 0;
  for (let i = start; i + 5 <= end; i++) {
    if (i + 16 <= end && b[i] === 0x69 && b[i + 1] === 0x73 && b[i + 2] === 0x70 && b[i + 3] === 0x65) { // 'ispe'
      const s = ok(u32(b, i + 8), u32(b, i + 12));
      if (s && (!best || s.w * s.h > best.w * best.h)) best = s;
    } else if (b[i] === 0x69 && b[i + 1] === 0x72 && b[i + 2] === 0x6f && b[i + 3] === 0x74) { // 'irot'
      rot = b[i + 4]! & 3;
    }
  }
  return turn(best, rot === 1 || rot === 3);
}

/** Upright size of a JPEG, PNG, WebP or HEIC/AVIF photo from its first bytes; null when it can't be read. */
export function imageHeaderSize(b: Uint8Array): HeaderSize | null {
  if (b.length >= 4 && b[0] === 0xff && b[1] === 0xd8) return jpeg(b);
  if (b.length >= 8 && b[0] === 0x89 && ascii(b, 1, 3) === 'PNG') return png(b);
  if (b.length >= 12 && ascii(b, 0, 4) === 'RIFF' && ascii(b, 8, 4) === 'WEBP') return webp(b);
  if (b.length >= 12 && ascii(b, 4, 4) === 'ftyp') return heif(b);
  return null;
}

/** How to decode: the work-image size to ask the decoder for (null = decode as is, the photo is small enough). */
export function decodePlan(s: HeaderSize, limit = WORK_LONG_SIDE): { longSide: number; resize: { w: number; h: number } | null } {
  const t = workSize(s.w, s.h, limit);
  return { longSide: Math.max(s.w, s.h), resize: t.scale < 1 ? { w: t.w, h: t.h } : null };
}

/** Did the decoder give the asked size? 'swap' = it applied the size before turning the photo upright (ask again
 * with width and height swapped); 'other' = it ignored the size (the canvas scales it down). */
export function decodedFits(got: { w: number; h: number }, want: { w: number; h: number }): 'ok' | 'swap' | 'other' {
  const near = (a: number, b: number) => Math.abs(a - b) <= 1;
  if (near(got.w, want.w) && near(got.h, want.h)) return 'ok';
  if (want.w !== want.h && near(got.w, want.h) && near(got.h, want.w)) return 'swap';
  return 'other';
}
