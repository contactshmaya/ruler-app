// @NATIVE_MIGRATION photo: decodes the work image with the browser's Image element; native: expo-image / Skia image loader.
export interface LoadedImage { source: CanvasImageSource; width: number; height: number }

export function loadImage(url: string): Promise<LoadedImage> {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.decoding = 'async';
    img.onload = () => resolve({ source: img, width: img.naturalWidth, height: img.naturalHeight });
    img.onerror = () => reject(new Error('PHOTO_LOAD'));
    img.src = url;
  });
}

// @NATIVE_MIGRATION photo: reads the work image's pixels through a 2D canvas (keep-from-photo fill); native: Skia readPixels.
export function imagePixels(img: LoadedImage): { width: number; height: number; data: Uint8ClampedArray } | null {
  const c = document.createElement('canvas');
  c.width = img.width;
  c.height = img.height;
  const ctx = c.getContext('2d', { willReadFrequently: true });
  if (!ctx) return null;
  ctx.drawImage(img.source, 0, 0);
  return ctx.getImageData(0, 0, img.width, img.height);
}
