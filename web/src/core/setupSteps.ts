// T-123 (D-276 "Adopt 4"): the steps of the carpenter's job setup and of the first-run pricing setup, one question
// each (core/stepFlow.ts). No DOM. Every step may be skipped: the old forms allowed each of these blank (a job with no
// name gets its job number, a blank number box saved 0 or "not set", the choices kept their default).
import type { StepDef } from './stepFlow';
import type { PricingSettings } from './pricing';
import type { QuoteKind, QuoteSettings } from './quoteFlow';

// ------------------------------------------------------------------------------------------------ job setup
/** Door styles (generic drawings, no supplier catalogue). The same four the homeowner sim draws (core/sim SimProfile). */
export const DOOR_MODELS = ['flat', 'frame', 'groove', 'handleless'] as const;
export type DoorModel = (typeof DOOR_MODELS)[number];

/** Neutral colours only (no supplier catalogue colours without permission); the colour preview's set. */
export const JOB_COLOURS: readonly (readonly [string, string])[] = [['#4F7A6A', 'green'], ['#2F3E4E', 'navy'], ['#E8E4DA', 'cream'],
  ['#8A6F55', 'brown'], ['#B85C4A', 'brick'], ['#7D8590', 'grey']];
/** The preview's colour when none was chosen (as before T-123). */
export const DEFAULT_COLOUR = JOB_COLOURS[0]![0];

/** The job's chosen door style and colour, kept on the device with the job's quote (QuoteBackend.saveJobLook). */
export interface JobLook { model: DoorModel | null; colour: string | null }
export const NO_LOOK: JobLook = { model: null, colour: null };

export type JobSetupValues = { name: string; model: DoorModel | null; colour: string | null };
export const JOB_STEPS: readonly StepDef<keyof JobSetupValues>[] = [
  { id: 'name', skippable: true }, { id: 'model', skippable: true }, { id: 'colour', skippable: true },
];
export const jobSetupStart = (): JobSetupValues => ({ name: '', model: null, colour: null });

/** A look read from the device: anything unknown (an old or broken value) reads as not chosen. */
export function readLook(v: unknown): JobLook {
  const o = (v && typeof v === 'object' ? v : {}) as Record<string, unknown>;
  const model = DOOR_MODELS.find((m) => m === o.model) ?? null;
  const colour = JOB_COLOURS.find(([c]) => c === o.colour)?.[0] ?? null;
  return { model, colour };
}

/** The preview's starting colour: the job's chosen one, else the default. */
export const startColour = (look: JobLook | null): string => look?.colour ?? DEFAULT_COLOUR;

// ------------------------------------------------------------------------------------------------ pricing setup
/** First run: settings made by this build start `pending`; settings saved before T-123 have no mark and count as set
 * up (their carpenter already filled the form), so they never see the steps unasked. */
export const setupPending = (s: Pick<QuoteSettings, 'setup'>) => s.setup === 'pending';

export type Material = PricingSettings['materials'][number];
export type PriceSetupValues = {
  kind: QuoteKind;
  method: number | null;                      // perFrontFee: null = area only
  material: { name: string; ratePerArea: number };
  handles: number | null;                     // hardware.handlePerFront: null = reuse
  hinges: number | null;                      // hardware.hingesPerDoor: null = reuse
  delivery: PricingSettings['delivery'];
  install: PricingSettings['install'];
  sidePanel: number | null;                   // T-130: sidePanelPrice, null = not set
  profit: number;
  tax: number | null;                         // tax.ratePct: null = not set
};
export const PRICE_STEPS: readonly StepDef<keyof PriceSetupValues>[] = (
  ['kind', 'method', 'material', 'handles', 'hinges', 'delivery', 'install', 'sidePanel', 'profit', 'tax'] as const
).map((id) => ({ id, skippable: true }));

/** The steps' start values: what the settings hold now (a skipped step keeps exactly this). */
export function priceSetupStart(s: QuoteSettings): PriceSetupValues {
  const m = s.materials[0];
  return {
    kind: s.defaultKind, method: s.perFrontFee, material: { name: m?.name ?? '', ratePerArea: m?.ratePerArea ?? 0 },
    handles: s.hardware.handlePerFront, hinges: s.hardware.hingesPerDoor, delivery: s.delivery, install: s.install, sidePanel: s.sidePanelPrice ?? null,
    profit: s.profitPct, tax: s.tax.ratePct,
  };
}

/** The settings change one kept step makes (the same rules as the full settings form). */
export function priceSetupPatch<K extends keyof PriceSetupValues>(s: QuoteSettings, id: K, v: PriceSetupValues[K], freeId: string): Partial<QuoteSettings> {
  switch (id) {
    case 'kind': return { defaultKind: v as QuoteKind };
    case 'method': return { perFrontFee: v as number | null };
    case 'material': {
      // the first material row, as the form's row 1: a blank row is dropped, the chosen material stays if it is kept
      const x = v as PriceSetupValues['material'];
      const first: Material = { id: s.materials[0]?.id ?? freeId, name: x.name, ratePerArea: x.ratePerArea };
      const keep = [first, ...s.materials.slice(1)].filter((m) => m.name.trim() || m.ratePerArea);
      const active = keep.some((m) => m.id === s.activeMaterial) ? s.activeMaterial : keep[0]?.id ?? '';
      return { materials: keep, activeMaterial: active };
    }
    case 'handles': return { hardware: { ...s.hardware, handlePerFront: v as number | null } };
    case 'hinges': return { hardware: { ...s.hardware, hingesPerDoor: v as number | null } };
    case 'delivery': return { delivery: v as PricingSettings['delivery'] };
    case 'install': return { install: v as PricingSettings['install'] };
    case 'sidePanel': return { sidePanelPrice: v as number | null };   // T-130
    case 'profit': return { profitPct: v as number };
    case 'tax': return { tax: { ...s.tax, ratePct: v as number | null } };
    default: return {};
  }
}

/** A material id not used yet (the form's own pattern m1, m2 …). */
export function freeMaterialId(s: Pick<QuoteSettings, 'materials'>): string {
  for (let i = 1; ; i++) if (!s.materials.some((m) => m.id === `m${i}`)) return `m${i}`;
}
