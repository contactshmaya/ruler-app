// Quote state (Zustand, no DOM): the carpenter's quote settings, the open job's quote and its photos' maps.
// Storage goes through QuoteBackend. STUB (T-016b): the engine has no settings / quote / PIN / signature routes yet,
// so adapters/quoteStore.ts keeps them on the device; the store does not change when those routes come.
import { createStore } from 'zustand/vanilla';
import { EngineError, type CloudClient, type Photo } from './cloud';
import { migrateMap } from './classes';
import { parseMap, type MapSpec } from './schema';
import { photoOrder } from './shell';
import {
  emptySettings, LEGACY_COUNTRY, openedQuote, settingsForCountry, taxRateOk, type DefaultTexts, type JobQuote, type PhotoMap,
  type PinCheck, type QuoteSettings,
} from './quoteFlow';
import type { Country } from './locale';

export interface QuoteBackend {
  loadSettings(): Promise<QuoteSettings | null>;
  saveSettings(s: QuoteSettings): Promise<void>;
  loadJob(job: string): Promise<JobQuote | null>;
  saveJob(job: string, q: JobQuote): Promise<void>;
  hasPin(): Promise<boolean>;
  setPin(pin: string): Promise<void>;
  /** Checks the code unless the pad is shut after too many wrong codes (counted per login). */
  checkPin(pin: string): Promise<PinCheck>;
  /** How long the pad stays shut now (ms, 0 = open). */
  pinWait(): Promise<number>;
  clearPin(): Promise<void>;
  /** Logout: removes this login's job quotes and signatures from the device (settings and the code hash stay). */
  forgetJobs(): Promise<void>;
}

export interface QuoteState {
  settings: QuoteSettings | null;
  job: string | null;
  title: string;                 // the job's name (the customer page shows it)
  quote: JobQuote | null;
  photos: Photo[];
  maps: PhotoMap[];              // photos that have a map, in the order they were taken
  loading: boolean;
  error: string | null;          // a reason code (shown with its text)
  /** Vera T-009c: why the engine's front codes are missing for some photo (a reason code, shown with its text and
   * "codes worked out on this device"); null when every photo has them or has too few fronts to draw. */
  codesError: string | null;
}

export interface QuoteActions {
  loadSettings(t: DefaultTexts): Promise<QuoteSettings>;
  saveSettings(s: QuoteSettings): Promise<void>;
  openJob(job: string, t: DefaultTexts): Promise<void>;
  /** Change the job's quote (saved at once). */
  update(f: (q: JobQuote) => JobQuote): Promise<void>;
  /** Logout: forget every job quote of this login, on the device and in memory. */
  forget(): Promise<void>;
  /** D-159: a photo's map changed on the Openings or Drawing tab (saved by its editor store): the other tabs see it at
   * once. A changed row_override (T-009d) drops that photo's engine codes, so the codes shown follow it. */
  setMap(photo: string, map: MapSpec): void;
}

export type QuoteStore = ReturnType<typeof createQuoteStore>;

/** Settings saved by an older build get the fields added since (no field is ever dropped). New settings start from the
 * account country's defaults (T-018). */
export const withDefaults = (s: Partial<QuoteSettings>, t: DefaultTexts, country?: Country): QuoteSettings =>
  ({ ...emptySettings(t, country), ...s });

/** `country`: the account's country (the shell's GET /me); none = the pre-T-018 Israeli defaults. */
export function createQuoteStore(d: { client: CloudClient; backend: QuoteBackend; country?: () => Country | null }) {
  const country = () => d.country?.() ?? LEGACY_COUNTRY;
  return createStore<QuoteState & QuoteActions>()((set, get) => ({
    settings: null, job: null, title: '', quote: null, photos: [], maps: [], loading: false, error: null, codesError: null,

    async loadSettings(t) {
      // always from the backend: another login on this device must never see the previous carpenter's prices
      // the currency of new quotes follows the account's country (shown, not saved: the carpenter's numbers stay)
      const saved = await d.backend.loadSettings();
      const s = settingsForCountry(withDefaults(saved ?? {}, t, country()), country());
      set({ settings: s });
      // T-018: the first defaults are kept at once, so a later country change can't swap the tax under quotes already
      // priced with them (only the currency of new quotes follows the country)
      if (!saved) await d.backend.saveSettings(s);
      return s;
    },

    async saveSettings(s) {
      if (!taxRateOk(s.tax.ratePct)) return;   // T-019 r3: a negative rate is never saved (the field shows why)
      set({ settings: s });
      await d.backend.saveSettings(s);
    },

    async openJob(job, t) {
      if (get().job !== job) set({ job, title: '', quote: null, photos: [], maps: [] });
      set({ loading: true, error: null, codesError: null });
      try {
        await get().loadSettings(t);
        const [p, q] = await Promise.all([d.client.project(job), d.backend.loadJob(job)]);
        const photos = photoOrder(p.photos);
        // all photos at once; a missing map is skipped, a failed map load fails the job (as before)
        let codesError: string | null = null;
        const got = await Promise.all(photos.map(async (ph): Promise<PhotoMap | null> => {
          const mv = await d.client.getMap(ph.photo_id);
          const parsed = mv?.map ? parseMap(mv.map) : null;
          if (!parsed?.ok) return null;
          // F17: the fronts' codes as the engine's drawing and PDF name them (W1, B1 …). When it can't give them the
          // app works them out itself (rowCodes) and says why (CLAUDE.md §6); too few fronts to draw is no fault.
          let codes: Record<string, string> | undefined;
          try {
            const el = await d.client.elevation(ph.photo_id);
            codes = Object.fromEntries(el.walls.flatMap((w) => w.fronts).filter((f) => f.label).map((f) => [f.id, f.label!]));
          } catch (e) {
            const reason = e instanceof EngineError ? e.reason : 'SERVER_ERROR';
            if (reason !== 'ELEVATION_TOO_FEW') codesError ??= reason;
          }
          return { photo: ph.photo_id, map: migrateMap(parsed.map).map, w: ph.width, h: ph.height, ...(codes ? { codes } : {}) };
        }));
        const maps = got.filter((m): m is PhotoMap => m !== null);
        // T-018 / T-019: a new quote gets the account's country and currency now; a saved one keeps the ones it was made in
        set({ title: p.title, quote: openedQuote(q, country()), photos, maps, loading: false, codesError });
      } catch (e) {
        set({ loading: false, error: e instanceof EngineError ? e.reason : 'SERVER_ERROR' });
      }
    },

    async update(f) {
      const { job, quote } = get();
      if (!job || !quote) return;
      const next = f(quote);
      if (next.simple?.tax && !taxRateOk(next.simple.tax.ratePct)) return;   // T-019 r3: a negative rate is never saved
      set({ quote: next });
      await d.backend.saveJob(job, next);
    },

    setMap(photo, map) {
      set({
        maps: get().maps.map((m) => {
          if (m.photo !== photo) return m;
          // T-009d: a new row type makes the engine's codes from the last load out of date – the codes are worked out
          // here (rowCodes follows row_override) until the next load brings the engine's, which follow it too
          if (m.codes && m.map.row_override !== map.row_override) { const out = { ...m, map }; delete out.codes; return out; }
          return { ...m, map };
        }),
      });
    },

    async forget() {
      set({ settings: null, job: null, title: '', quote: null, photos: [], maps: [], error: null });
      await d.backend.forgetJobs();
    },
  }));
}
