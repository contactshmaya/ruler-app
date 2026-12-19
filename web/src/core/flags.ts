// Feature flags fixed at build time (vite.config.ts → `__FLAGS__` → adapters/config.ts). No DOM.
// A flag that is off leaves the app exactly as it was before the feature (T-023: `straighten`).
//   production build → every flag off (whatever the environment says)
//   local test build (`npm run build:local`, mode 'localtest') → `straighten` on
//   dev server / other modes → off, unless named in RULER_FLAGS (comma list, e.g. RULER_FLAGS=straighten)

export interface Flags {
  /** T-023 (D-176, D-177): the "align fronts" button on the colour preview screen (engine stubbed until it lands). */
  straighten: boolean;
}

export const FLAG_NAMES: readonly (keyof Flags)[] = ['straighten'];
export const FLAGS_OFF: Flags = { straighten: false };

/** On in the local test build (and in smoke, which passes it in). */
const LOCAL_TEST_ON: readonly (keyof Flags)[] = ['straighten'];

export function buildFlags(o: { production: boolean; mode: string; list?: string }): Flags {
  if (o.production) return { ...FLAGS_OFF };
  const named = (o.list ?? '').split(',').map((x) => x.trim()).filter(Boolean);
  const f: Flags = { ...FLAGS_OFF };
  for (const n of FLAG_NAMES) f[n] = (o.mode === 'localtest' && LOCAL_TEST_ON.includes(n)) || named.includes(n);
  return f;
}
