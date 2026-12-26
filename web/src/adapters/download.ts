// @NATIVE_MIGRATION share: fetch + Blob + an <a download> link for engine PDFs, window.print() for the estimate page; native: expo-file-system download + expo-sharing, expo-print for the estimate.
/** Fetch an owner-only file from the engine (POST with the login header) and save it under `name`. */
export async function downloadPost(path: string, headers: Record<string, string>, body: string, name: string): Promise<void> {
  let r: Response;
  try {
    r = await fetch(path, { method: 'POST', headers: { ...headers, 'Content-Type': 'application/json' }, body, cache: 'no-store' });
  } catch {
    throw new Error('ENGINE_DOWN');
  }
  if (!r.ok) {
    const j = (await r.json().catch(() => null)) as { reason?: string } | null;
    throw new Error(j?.reason ?? 'SERVER_ERROR');
  }
  const url = URL.createObjectURL(await r.blob());
  const a = document.createElement('a');
  a.href = url;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

/** The estimate as a PDF through the system print sheet (no quote PDF route on the engine yet). T-116 r2 (Vera 7):
 * `after` runs once when that print ends (the browser's `afterprint`: printed, saved or the sheet closed), so a mode
 * set only for this print (the sign-by-hand page) never stays on for a later print from the browser's own menu. */
export function printPage(after?: () => void): void {
  if (after) {
    const done = () => { window.removeEventListener('afterprint', done); after(); };
    window.addEventListener('afterprint', done);
  }
  window.print();
}
