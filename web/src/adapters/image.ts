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
