// T-121 (D-276 a, design 2026-12-26 § Adopt 2): "this is what a tap will paint". The first tap on a colour / model
// swatch flashes exactly the fronts that choice changes, in the selection amber, then the choice applies. No hover, no
// press-and-hold. A second tap on the same swatch during the flash applies at once. Reduced motion: a still outline
// for the same time instead of the flash (the UI decides the look; the timing and the targets are here). No DOM.
import type { MapSpec, Pt } from './schema';
import { quads } from './geom';
import { paintsFront } from './classes';

/** How long the flash shows before the choice applies (design: ~400–600 ms). */
export const FLASH_MS = 500;

export type TapStep = 'flash' | 'apply' | 'none';

/** What a swatch tap does. `flashing` = the swatch whose flash is showing now (null = none); `selected` = the choice
 * in force; `targets` = how many fronts the choice would change (nothing to show → apply at once). */
export function tapStep(o: { key: string; selected: string | null; flashing: string | null; targets: number }): TapStep {
  if (o.flashing === o.key) return 'apply';                     // second tap during its flash: no more waiting
  if (o.key === o.selected && o.flashing === null) return 'none';
  return o.targets > 0 ? 'flash' : 'apply';
}

/** The fronts a colour paints in the editor's preview and the carpenter's render: quoted or "paint, don't quote" doors,
 * drawers and panels (core/classes paintsFront); "client keeps it", appliances and glass left out are not flashed. */
export function paintTargets(map: MapSpec | null | undefined): Pt[][] {
  if (!map) return [];
  const qs = quads(map);
  const out: Pt[][] = [];
  for (const f of map.fronts) {
    const q = qs.get(f.id);
    if (q && paintsFront(f) && q.every((p) => Number.isFinite(p[0]) && Number.isFinite(p[1]))) out.push(q);
  }
  return out;
}

/** Ids of the same fronts (the editor canvas draws by id). */
export function paintTargetIds(map: MapSpec | null | undefined): string[] {
  if (!map) return [];
  const qs = quads(map);
  return map.fronts.filter((f) => qs.has(f.id) && paintsFront(f)).map((f) => f.id);
}

/** SVG points attribute of a quad (image px). */
export const quadPoints = (q: readonly Pt[]): string => q.map(([x, y]) => `${x},${y}`).join(' ');

/** A small timer runner for the UI hook: one flash at a time; a new tap ends the old flash (its choice is dropped, the
 * new one flashes). `after` / `cancel` come from the UI (setTimeout in the web app, the same in React Native). */
export interface FlashTimer { after(ms: number, fn: () => void): unknown; cancel(handle: unknown): void }

export function createTapFlash(timer: FlashTimer, onChange: (key: string | null) => void, ms = FLASH_MS) {
  let key: string | null = null;
  let handle: unknown = null;
  let pending: (() => void) | null = null;
  const stop = () => { if (handle !== null) timer.cancel(handle); handle = null; pending = null; key = null; onChange(null); };
  return {
    get flashing() { return key; },
    /** A swatch tap. `apply` sets the choice; it runs after the flash, at once, or not at all (see tapStep). */
    tap(k: string, selected: string | null, targets: number, apply: () => void): TapStep {
      const step = tapStep({ key: k, selected, flashing: key, targets });
      if (step === 'none') return step;
      if (step === 'apply') {
        const run = key === k && pending ? pending : apply;
        if (key !== null) stop();
        run();
        return step;
      }
      if (key !== null) stop();
      key = k;
      pending = apply;
      onChange(k);
      handle = timer.after(ms, () => { const run = pending; handle = null; pending = null; key = null; onChange(null); run?.(); });
      return step;
    },
    /** The screen closes: no late apply. */
    dispose() { if (handle !== null) timer.cancel(handle); handle = null; pending = null; key = null; },
  };
}
