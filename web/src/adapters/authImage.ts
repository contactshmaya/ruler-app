// @NATIVE_MIGRATION photo: fetch with the login header + Blob + URL.createObjectURL for owner-only images; native: expo-image with request headers (or a signed URL ≤ 10 min).
/** Load an owner-only image (work image or preview render) and give a short-lived local URL for <img> / canvas. */
export async function fetchImageUrl(path: string, headers: Record<string, string>): Promise<string> {
  let r: Response;
  try {
    r = await fetch(path, { headers, cache: 'no-store' });
  } catch {
    throw new Error('ENGINE_DOWN');
  }
  if (!r.ok) throw new Error(r.status === 404 ? 'NOT_FOUND' : 'ENGINE_DOWN');
  return URL.createObjectURL(await r.blob());
}

export const releaseImageUrl = (url: string) => URL.revokeObjectURL(url);
