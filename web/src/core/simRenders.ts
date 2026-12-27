// T-134 (small fix): the demo page keeps the colours it has already received, so going back to one is instant (no new
// render, nothing counted against the visitor's daily renders). The page holds them for this visit only (never stored
// on the device) and at most SIM_KEEP_RENDERS of them; past that the oldest goes first and its local URL is released.
// A colour whose paint failed is not asked again on its own (a loop would hammer the engine or count again after a
// client time-out); the visitor's next tap on that colour asks once more. No DOM: the UI releases the URLs it gets back.
import { renderKey, SIM_MAX_PHOTOS } from './sim';

/** Upper bound of kept renders: every photo (3) × the longest maker colour list we allow for (12). */
export const SIM_KEEP_RENDERS = SIM_MAX_PHOTOS * 12;

export interface SimRenderCache {
  /** The kept local URL of a photo's colour, if received this visit. */
  get(photoId: string, colourCode: string): string | undefined;
  /** Keep a received render; returns the URLs no longer kept (an older copy of the same key, or the oldest past the cap). */
  put(photoId: string, colourCode: string, url: string): string[];
  /** Forget every colour of one photo; returns their URLs. */
  dropPhoto(photoId: string): string[];
  /** Forget everything (page closes); returns every URL. */
  clear(): string[];
  readonly size: number;
}

export function createRenderCache(limit = SIM_KEEP_RENDERS): SimRenderCache {
  const kept = new Map<string, { photoId: string; url: string }>();   // insertion order = oldest first
  return {
    get: (photoId, colourCode) => kept.get(renderKey(photoId, colourCode))?.url,
    put(photoId, colourCode, url) {
      const key = renderKey(photoId, colourCode);
      const out: string[] = [];
      const old = kept.get(key);
      if (old && old.url !== url) out.push(old.url);
      kept.delete(key);
      kept.set(key, { photoId, url });
      while (kept.size > Math.max(1, limit)) {
        const [k, v] = kept.entries().next().value as [string, { photoId: string; url: string }];
        kept.delete(k);
        out.push(v.url);
      }
      return out;
    },
    dropPhoto(photoId) {
      const out: string[] = [];
      for (const [k, v] of [...kept]) if (v.photoId === photoId) { kept.delete(k); out.push(v.url); }
      return out;
    },
    clear() {
      const out = [...kept.values()].map((v) => v.url);
      kept.clear();
      return out;
    },
    get size() { return kept.size; },
  };
}

/** Should the result screen ask the engine to paint the shown colour now? Never when it is kept, while another paint
 * runs, before the photo is mapped, or when this colour's last paint failed and the visitor has not tapped it again. */
export function simShouldPaint(o: { mapped: boolean; chosen: boolean; kept: boolean; painting: boolean; failed: boolean }): boolean {
  return o.mapped && o.chosen && !o.kept && !o.painting && !o.failed;
}

/** The busy band over the picture: mapping first; "painting" only while the SHOWN colour is not there yet (a kept colour
 * shows at once, without a band, even while another colour paints). */
export function simBusy(o: { mapping: boolean; painting: boolean; kept: boolean }): 'mapping' | 'painting' | null {
  if (o.mapping) return 'mapping';
  return o.painting && !o.kept ? 'painting' : null;
}
