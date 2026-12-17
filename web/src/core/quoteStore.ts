// Quote state (Zustand, no DOM): the carpenter's quote settings, the open job's quote and its photos' maps.
// Storage goes through QuoteBackend. STUB (T-016b): the engine has no settings / quote / PIN / signature routes yet,
// so adapters/quoteStore.ts keeps them on the device; the store does not change when those routes come.
import { createStore } from 'zustand/vanilla';
import { EngineError, type CloudClient, type Photo } from './cloud';
import { migrateMap } from './classes';
import { parseMap, type MapSpec } from './schema';
import { photoOrder } from './shell';
import {
  emptyJobQuote, emptySettings, type DefaultTexts, type JobQuote, type PhotoMap, type PinCheck, type QuoteSettings,
} from './quoteFlow';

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
}

export interface QuoteActions {
  loadSettings(t: DefaultTexts): Promise<QuoteSettings>;
  saveSettings(s: QuoteSettings): Promise<void>;
  openJob(job: string, t: DefaultTexts): Promise<void>;
  /** Change the job's quote (saved at once). */
  update(f: (q: JobQuote) => JobQuote): Promise<void>;
  /** Logout: forget every job quote of this login, on the device and in memory. */
  forget(): Promise<void>;
  /** D-159: a photo's map changed on the Openings tab (saved by its editor store): the other tabs see it at once. */
  setMap(photo: string, map: MapSpec): void;
}

export type QuoteStore = ReturnType<typeof createQuoteStore>;

/** Settings saved by an older build get the fields added since (no field is ever dropped). */
export const withDefaults = (s: Partial<QuoteSettings>, t: DefaultTexts): QuoteSettings => ({ ...emptySettings(t), ...s });

export function createQuoteStore(d: { client: CloudClient; backend: QuoteBackend }) {
  return createStore<QuoteState & QuoteActions>()((set, get) => ({
    settings: null, job: null, title: '', quote: null, photos: [], maps: [], loading: false, error: null,

    async loadSettings(t) {
      // always from the backend: another login on this device must never see the previous carpenter's prices
      const s = withDefaults((await d.backend.loadSettings()) ?? {}, t);
      set({ settings: s });
      return s;
    },

    async saveSettings(s) {
      set({ settings: s });
      await d.backend.saveSettings(s);
    },

    async openJob(job, t) {
      if (get().job !== job) set({ job, title: '', quote: null, photos: [], maps: [] });
      set({ loading: true, error: null });
      try {
        await get().loadSettings(t);
        const [p, q] = await Promise.all([d.client.project(job), d.backend.loadJob(job)]);
        const photos = photoOrder(p.photos);
        const maps: PhotoMap[] = [];
        for (const ph of photos) {
          const mv = await d.client.getMap(ph.photo_id);
          const parsed = mv?.map ? parseMap(mv.map) : null;
          if (!parsed?.ok) continue;
          // F17: the fronts' codes as the engine's drawing and PDF name them (W1, B1 …); none when it can't draw
          let codes: Record<string, string> | undefined;
          try {
            const el = await d.client.elevation(ph.photo_id);
            codes = Object.fromEntries(el.walls.flatMap((w) => w.fronts).filter((f) => f.label).map((f) => [f.id, f.label!]));
          } catch { codes = undefined; }
          maps.push({ photo: ph.photo_id, map: migrateMap(parsed.map).map, w: ph.width, h: ph.height, ...(codes ? { codes } : {}) });
        }
        set({ title: p.title, quote: { ...emptyJobQuote(), ...(q ?? {}) }, photos, maps, loading: false });
      } catch (e) {
        set({ loading: false, error: e instanceof EngineError ? e.reason : 'SERVER_ERROR' });
      }
    },

    async update(f) {
      const { job, quote } = get();
      if (!job || !quote) return;
      const next = f(quote);
      set({ quote: next });
      await d.backend.saveJob(job, next);
    },

    setMap(photo, map) {
      set({ maps: get().maps.map((m) => (m.photo === photo ? { ...m, map } : m)) });
    },

    async forget() {
      set({ settings: null, job: null, title: '', quote: null, photos: [], maps: [], error: null });
      await d.backend.forgetJobs();
    },
  }));
}
