// Pixels of the open work image, read once on the first keep-from-photo fill and kept for "keep more / less".
import { imagePixels, type LoadedImage } from '../adapters/image';
import type { Pixels } from '../core/fill';

let cur: { img: LoadedImage; px: Pixels } | null = null;

export function pixelsFor(img: LoadedImage): Pixels | null {
  if (cur?.img !== img) {
    const px = imagePixels(img);
    cur = px ? { img, px } : null;
  }
  return cur?.px ?? null;
}

export function currentPixels(): Pixels | null {
  return cur?.px ?? null;
}
