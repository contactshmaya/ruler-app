// @NATIVE_MIGRATION photo: File input + createImageBitmap (EXIF orientation) + canvas JPEG re-encode to the ≤ 2016 px work image; native: expo-image-picker + expo-image-manipulator.
// Only the reduced work image leaves this function (app-CLAUDE §6a); the server re-encodes it again and drops EXIF / GPS.
import { workSize } from '../core/shell';

export interface WorkImage { bytes: Uint8Array; contentType: 'image/jpeg'; longSide: number; width: number; height: number }

export async function toWorkImage(file: Blob): Promise<WorkImage> {
  let bmp: ImageBitmap;
  try {
    bmp = await createImageBitmap(file, { imageOrientation: 'from-image' });
  } catch {
    throw new Error('PHOTO_TYPE');
  }
  const longSide = Math.max(bmp.width, bmp.height);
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
