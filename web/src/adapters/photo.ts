// @NATIVE_MIGRATION photo: File input + createImageBitmap (EXIF orientation, decode straight to the work size) + canvas JPEG re-encode to the ≤ 2016 px work image; native: expo-image-picker + expo-image-manipulator.
// Only the reduced work image leaves this function (app-CLAUDE §6a); the server re-encodes it again and drops EXIF / GPS.
// A big phone photo is never decoded at full size: its size is read from the file's first bytes and the decoder is
// asked for the work size directly (a 48 MP photo at full size can pass the iPhone's memory cap).
import { decodedFits, decodePlan, imageHeaderSize } from '../core/imageSize';
import { workSize } from '../core/shell';

export interface WorkImage { bytes: Uint8Array; contentType: 'image/jpeg'; longSide: number; width: number; height: number }

const HEAD_BYTES = 1 << 20;            // the size sits in the first KBs; 1 MB also covers big EXIF / XMP blocks

async function headerSize(file: Blob) {
  const head = imageHeaderSize(new Uint8Array(await file.slice(0, HEAD_BYTES).arrayBuffer()));
  if (head || file.size <= HEAD_BYTES) return head;
  return imageHeaderSize(new Uint8Array(await file.arrayBuffer()));   // compressed bytes only, never the pixels
}

async function decode(file: Blob, size: { w: number; h: number } | null): Promise<ImageBitmap> {
  try {
    return await createImageBitmap(file, size
      ? { imageOrientation: 'from-image', resizeWidth: size.w, resizeHeight: size.h, resizeQuality: 'high' }
      : { imageOrientation: 'from-image' });
  } catch {
    throw new Error('PHOTO_TYPE');
  }
}

export async function toWorkImage(file: Blob): Promise<WorkImage> {
  const head = await headerSize(file);
  let bmp: ImageBitmap;
  let longSide: number;
  if (head) {
    const plan = decodePlan(head);
    longSide = plan.longSide;
    bmp = await decode(file, plan.resize);
    if (plan.resize && decodedFits({ w: bmp.width, h: bmp.height }, plan.resize) === 'swap') {
      // this browser sizes the picture before turning it upright: ask again with the sides swapped
      bmp.close();
      bmp = await decode(file, { w: plan.resize.h, h: plan.resize.w });
    }
  } else {
    // a file whose size can't be read from its header (rare formats): decoded as is, as before
    bmp = await decode(file, null);
    longSide = Math.max(bmp.width, bmp.height);
  }
  const s = workSize(bmp.width, bmp.height);
  const c = document.createElement('canvas');
  c.width = s.w;
  c.height = s.h;
  const ctx = c.getContext('2d');
  if (!ctx) { bmp.close(); throw new Error('PHOTO_TYPE'); }
  ctx.drawImage(bmp, 0, 0, s.w, s.h);
  bmp.close();
  const blob = await new Promise<Blob | null>((res) => c.toBlob(res, 'image/jpeg', 0.9));
  c.width = 0; c.height = 0;                                   // free the pixels at once (iOS memory cap, P1.3)
  if (!blob) throw new Error('PHOTO_TYPE');
  return { bytes: new Uint8Array(await blob.arrayBuffer()), contentType: 'image/jpeg', longSide, width: s.w, height: s.h };
}
