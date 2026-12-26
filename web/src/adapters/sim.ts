// @NATIVE_MIGRATION storage: sessionStorage for the simulator's demo access code and the engine's code pass (this visit only) and localStorage for the visitor's random id; native: SecureStore (code, pass) + AsyncStorage (id).
// @NATIVE_MIGRATION navigation: a <meta name="robots" content="noindex"> added to document.head on the simulator page; native: not needed (no web index).
// @NATIVE_MIGRATION share: canvas JPEG of the render with the maker's watermark, then navigator.share (files) or a download link; native: react-native-view-shot + expo-sharing.
// T-073: browser parts of the maker-site simulator (/s/<maker>). The code never goes to localStorage, logs or URLs.

const codeKey = (maker: string) => `ruler.sim.code.${maker}`;
const VISITOR_KEY = 'ruler.sim.visitor';

export const simCode = {
  get(maker: string): string | null {
    try { return sessionStorage.getItem(codeKey(maker)); } catch { return null; }
  },
  set(maker: string, code: string): void {
    try { sessionStorage.setItem(codeKey(maker), code); } catch { /* blocked: the code lives in memory for this page only */ }
  },
  clear(maker: string): void {
    try { sessionStorage.removeItem(codeKey(maker)); } catch { /* blocked: nothing kept */ }
  },
};

const passKey = (maker: string) => `ruler.sim.pass.${maker}`;
const memoryPass: Record<string, string> = {};

/** T-119: the engine's code pass for this maker (this visit only; a reload during a pause keeps working). */
export const simPass = {
  get(maker: string): string | null {
    try { return sessionStorage.getItem(passKey(maker)) ?? memoryPass[maker] ?? null; } catch { return memoryPass[maker] ?? null; }
  },
  set(maker: string, p: string): void {
    memoryPass[maker] = p;
    try { sessionStorage.setItem(passKey(maker), p); } catch { /* blocked: kept in memory for this page */ }
  },
  clear(maker: string): void {
    delete memoryPass[maker];
    try { sessionStorage.removeItem(passKey(maker)); } catch { /* blocked: nothing kept */ }
  },
};

let memoryVisitor: string | null = null;

/** The device's random visitor id (kept so the daily limits follow the visitor); a new one if storage is blocked. */
export function simVisitor(): string {
  try {
    const v = localStorage.getItem(VISITOR_KEY);
    if (v && /^[0-9a-f-]{36}$/i.test(v)) return v;
    const n = crypto.randomUUID();
    localStorage.setItem(VISITOR_KEY, n);
    return n;
  } catch {
    memoryVisitor = memoryVisitor ?? crypto.randomUUID();
    return memoryVisitor;
  }
}

/** The simulator page is unlisted: robots noindex in the page itself (the host and the engine send X-Robots-Tag too). */
export function markNoIndex(): void {
  if (document.querySelector('meta[name="robots"]')) return;
  const m = document.createElement('meta');
  m.name = 'robots';
  m.content = 'noindex, nofollow';
  document.head.appendChild(m);
}

export function setPageTitle(title: string): void {
  document.title = title;
}

/** `chips` (T-122): the chosen model and colour by name, a second row under the maker's name (none = one row as before). */
export interface Watermark { lines: [string, string]; primary: string; ink: string; rtl: boolean; chips?: string }

function loadBitmapFromUrl(url: string): Promise<HTMLImageElement> {
  return new Promise((res, rej) => {
    const img = new Image();
    img.onload = () => res(img);
    img.onerror = () => rej(new Error('IMAGE'));
    img.src = url;
  });
}

/** The render with the maker's name and the model + colour codes in a band at the bottom, as a JPEG. */
export async function watermarked(url: string, w: Watermark): Promise<Blob> {
  const img = await loadBitmapFromUrl(url);
  const c = document.createElement('canvas');
  c.width = img.naturalWidth;
  c.height = img.naturalHeight;
  const ctx = c.getContext('2d');
  if (!ctx) throw new Error('IMAGE');
  ctx.drawImage(img, 0, 0);
  const band = Math.max(36, Math.round(c.height * 0.07));
  const extra = w.chips ? Math.round(band * 0.6) : 0;   // T-122: the chips row under the name row
  ctx.globalAlpha = 0.82;
  ctx.fillStyle = w.primary;
  ctx.fillRect(0, c.height - band - extra, c.width, band + extra);
  ctx.globalAlpha = 1;
  ctx.fillStyle = w.ink;
  const pad = Math.round(band * 0.4);
  ctx.textBaseline = 'middle';
  ctx.direction = w.rtl ? 'rtl' : 'ltr';
  ctx.font = `600 ${Math.round(band * 0.42)}px system-ui, -apple-system, "Segoe UI", Arial, sans-serif`;
  ctx.textAlign = w.rtl ? 'right' : 'left';
  const row1 = c.height - extra - band / 2;
  ctx.fillText(w.lines[0], w.rtl ? c.width - pad : pad, row1);
  if (w.chips) {
    ctx.font = `500 ${Math.round(band * 0.36)}px system-ui, -apple-system, "Segoe UI", Arial, sans-serif`;
    ctx.fillText(w.chips, w.rtl ? c.width - pad : pad, c.height - extra / 2 - Math.round(band * 0.1));
  }
  ctx.direction = 'ltr';                                  // the codes are Latin: always left to right
  ctx.font = `500 ${Math.round(band * 0.36)}px ui-monospace, Menlo, Consolas, monospace`;
  ctx.textAlign = w.rtl ? 'left' : 'right';
  ctx.fillText(w.lines[1], w.rtl ? pad : c.width - pad, row1);
  const blob = await new Promise<Blob | null>((r) => c.toBlob(r, 'image/jpeg', 0.9));
  c.width = 0; c.height = 0;
  if (!blob) throw new Error('IMAGE');
  return blob;
}

/** Share the picture (phones: the share sheet with the file) or save it (download link). 'shared' | 'saved' | 'cancelled'. */
export async function shareOrSave(blob: Blob, name: string, title: string): Promise<'shared' | 'saved' | 'cancelled'> {
  const file = new File([blob], name, { type: 'image/jpeg' });
  const nav = navigator as Navigator & { canShare?: (d: { files: File[] }) => boolean };
  if (typeof nav.share === 'function' && nav.canShare?.({ files: [file] })) {
    try {
      await nav.share({ files: [file], title });
      return 'shared';
    } catch (e) {
      if ((e as { name?: string })?.name === 'AbortError') return 'cancelled';
    }
  }
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
  return 'saved';
}
