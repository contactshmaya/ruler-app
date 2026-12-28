// Quote state (Zustand, no DOM): the carpenter's quote settings, the open job's quote and its photos' maps.
// Storage goes through QuoteBackend. STUB (T-016b): the engine has no settings / quote / PIN / signature routes yet,
// so adapters/quoteStore.ts keeps them on the device; the store does not change when those routes come.
import { createStore } from 'zustand/vanilla';
import { EngineError, type CloudClient, type Photo } from './cloud';
import { migrateMap } from './classes';
import { parseMap, type MapSpec } from './schema';
import { photoOrder } from './shell';
import { migrateRates } from './pricing';
import {
  emptySettings, LEGACY_COUNTRY, openedQuote, settingsForCountry, fixTaxRate, taxRateOk, lastWriteWins, saveFailReason, type SaveFailReason, type DefaultTexts, type SaveState, type JobQuote, type PhotoMap,
  type PinCheck, type QuoteSettings,
} from './quoteFlow';
import type { Country } from './locale';
import { emptyKitchen, sameKitchen, syncKitchen, type KitchenDoc } from './kitchen';
import type { JobLook } from './setupSteps';
import { loadRace } from './loadRace';

/** T-042 (CTO Q6, app-CLAUDE §6a): the job's kitchen as last edited on this device, and the engine version that edit
 * started from. Kept until the engine has it; a failed sync keeps it and shows the reason. */
export interface KitchenDraft { doc: KitchenDoc; base: number }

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
  /** Account delete: removes this login's job quotes and signatures from the device (logout keeps them, D-201). */
  forgetJobs(): Promise<void>;
  /** T-025: the job was deleted: its quote and signature leave the device (optional: a backend without it keeps none). */
  forgetJob?(job: string): Promise<void>;
  /** T-042 (Q6): the kitchen's device copy (saved first, then synced). Optional: a backend without it syncs only. */
  loadKitchenDraft?(job: string): Promise<KitchenDraft | null>;
  saveKitchenDraft?(job: string, d: KitchenDraft): Promise<void>;
  forgetKitchenDraft?(job: string): Promise<void>;
  /** T-123: the job's chosen door style and colour (job setup), on the device with the job's quote. Optional: a
   * backend without it keeps none (the preview starts with the default colour, as before). */
  loadJobLook?(job: string): Promise<JobLook | null>;
  saveJobLook?(job: string, look: JobLook): Promise<void>;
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
  /** T-019 r4: how the last save went (settings or the job's quote); the settings chip shows it (core saveChip). */
  saveState: SaveState;
  /** Fields whose typed value is invalid and therefore not saved (e.g. 'settings.tax.ratePct'); the other fields save. */
  invalidFields: string[];
  /** T-019 r7: how the open job's last save went and, when it failed, why (core saveFailReason); the job screens show
   * it (CLAUDE.md §6: the exact reason, what still works). Reset when another job opens. */
  jobSave: { job: string | null; state: SaveState; reason: SaveFailReason | null };
  /** T-042 P1: the job's kitchen, brought in line with the maps (core/kitchen.ts syncKitchen); null = not read (see
   * kitchenError: the quote then counts per photo, as before, and the screens say why). */
  kitchen: KitchenDoc | null;
  /** The engine's version of the kitchen this one started from (0 = none saved yet). */
  kitchenVersion: number;
  /** Why the kitchen could not be read or saved (a reason code), else null. */
  kitchenError: string | null;
  kitchenSave: SaveState;
  /** The kitchen in memory differs from the engine's (first numbering, a new or removed front): the kitchen screen
   * saves it. */
  kitchenDirty: boolean;
}

export interface QuoteActions {
  loadSettings(t: DefaultTexts): Promise<QuoteSettings>;
  saveSettings(s: QuoteSettings): Promise<void>;
  openJob(job: string, t: DefaultTexts): Promise<void>;
  /** Change the job's quote (saved at once). */
  update(f: (q: JobQuote) => JobQuote): Promise<void>;
  /** Account delete: forget every job quote of this login, on the device and in memory. */
  forget(): Promise<void>;
  /** No login any more (logout, expiry, engine refusal): the open quote leaves memory; the device copies stay whole
   * under the login's own key prefix (D-201). */
  forgetInMemory(): void;
  /** T-025: a deleted job's quote leaves the device and memory. */
  forgetJob(job: string): Promise<void>;
  /** D-159: a photo's map changed on the Openings or Drawing tab (saved by its editor store): the other tabs see it at
   * once. A changed row_override (T-009d) drops that photo's engine codes, so the codes shown follow it.
   * T-155 r2: `saved` resolves once the editor's save of this map reached the engine (core/store whenLanded); until
   * then a job load keeps this map (it may have read the engine's older copy). r3: `false` = the save failed: the
   * edit is unsaved (the editor shows it and retries; there is no "discard" choice on these screens), so loads keep
   * this map and apply everything else, until a newer edit of the photo, a logout or the job leaving. */
  setMap(photo: string, map: MapSpec, saved?: Promise<unknown>): void;
  /** A field reports that what is typed in it is invalid (not saved) or valid again. */
  setFieldInvalid(field: string, invalid: boolean): void;
  /** T-042 P1: a carpenter's change to the kitchen: shown at once, saved to the engine (one save at a time, the
   * newest wins). A refusal stays on screen with its reason; KITCHEN_CONFLICT needs a reload. */
  saveKitchen(next: KitchenDoc): Promise<void>;
  /** T-042 P1b (Vera): resolves once no kitchen save is running any more (one that starts meanwhile is waited for
   * too), so a drawing PDF asked for during a save is numbered from the saved kitchen. Never rejects. */
  whenKitchenSaved(): Promise<void>;
  /** Read the job's kitchen again from the engine (after a conflict, or another device's change). */
  reloadKitchen(): Promise<void>;
  /** T-137 (CTO go: "a job without a kitchen gets one on open"): the kitchen in memory differs from the engine's (a job
   * opened for the first time since T-137, a front drawn or removed) and nothing stands in the way (read, no conflict):
   * it is saved now (one save at a time, the newest wins), so the numbers the screens show are the ones the PDF prints
   * and the next open reads. Every job screen calls it; a refusal stays on screen as with any kitchen save. */
  ensureKitchen(): Promise<void>;
}

/** The field ids of the tax-rate boxes (T-019 r4). */
export const TAX_FIELD = { settings: 'settings.tax.ratePct', job: 'job.simple.tax.ratePct' } as const;

export type QuoteStore = ReturnType<typeof createQuoteStore>;

/** Settings saved by an older build get the fields added since (no field is ever dropped). New settings start from the
 * account country's defaults (T-018). */
export const withDefaults = (s: Partial<QuoteSettings>, t: DefaultTexts, country?: Country): QuoteSettings =>
  ({ ...emptySettings(t, country), ...s });

/** `country`: the account's country (the shell's GET /me); none = the pre-T-018 Israeli defaults. */
export function createQuoteStore(d: { client: CloudClient; backend: QuoteBackend; country?: () => Country | null }) {
  const country = () => d.country?.() ?? LEGACY_COUNTRY;
  return createStore<QuoteState & QuoteActions>()((set, get) => {
  // T-019 r4: the save chip follows the real result; only the latest of several quick saves sets it. A failure is
  // shown ("Not saved") and still thrown to the caller, as before.
  let seq = 0;
  // T-019 r7 (Vera r4 note 1): writes to one place go one at a time and only the newest waiting value is written, so
  // two quick saves can never land out of order (the older value never wins); a skipped older save just resolves
  const writers = new Map<string, (write: () => Promise<void>) => Promise<void>>();
  const writeLatest = (key: string, write: () => Promise<void>) => {
    let w = writers.get(key);
    if (!w) { w = lastWriteWins(); writers.set(key, w); }
    return w(write);
  };
  let jobSeq = 0;
  // T-153 / T-155: job opens – only the newest one's answer is applied; a quote edit ('quote') or a map edit
  // ('map:<photo>') made while it ran is newer than what it read and stays
  const opens = loadRace();
  // T-155: settings reads – only the newest applies; a settings change made while one ran, or still being saved, stays
  const settingsLoads = loadRace();
  // T-019 r8 (Vera a): the state belongs to the job it was saved for; an answer that comes after another job opened
  // (or after a newer save) changes nothing
  async function savingJob(job: string, run: () => Promise<void>) {
    const n = ++jobSeq;
    const mine = () => n === jobSeq && get().job === job;
    set({ jobSave: { job, state: 'saving', reason: null } });
    try {
      await run();
      if (mine()) set({ jobSave: { job, state: 'saved', reason: null } });
    } catch (e) {
      if (mine()) set({ jobSave: { job, state: 'failed', reason: saveFailReason(e) } });
      throw e;
    }
  }
  async function saving(run: () => Promise<void>) {
    const n = ++seq;
    set({ saveState: 'saving' });
    try {
      await run();
      if (n === seq) set({ saveState: 'saved' });
    } catch (e) {
      if (n === seq) set({ saveState: 'failed' });
      throw e;
    }
  }
  // T-042 P1: the job's kitchen in line with its maps; a failed read leaves it null with the reason (never thrown:
  // the quote and the maps still work, counted per photo as before T-042)
  // T-042 Q6: a device copy not yet on the engine wins: same base = synced at once by the kitchen screen; the engine
  // moved on meanwhile (another device) = KITCHEN_CONFLICT, the device copy stays until "Reload"; engine not reachable
  // = the device copy is used (the quote still counts each front once) and the reason is shown.
  let kitchenSeq = 0;
  const kitchenRunning = new Set<Promise<void>>();   // kitchen saves still on their way (whenKitchenSaved)   // counts kitchen edits (a load that started before one must not overwrite it)
  async function readKitchen(job: string, maps: PhotoMap[], photoIds: string[]) {
    const draft = await d.backend.loadKitchenDraft?.(job).catch(() => null) ?? null;
    const fromDraft = (version: number, error: string | null) => ({ kitchen: syncKitchen(draft!.doc, maps, photoIds),
      kitchenVersion: version, kitchenError: error, kitchenDirty: error === null });
    try {
      const v = await d.client.kitchen(job);
      // T-042 P1b (Vera's P1 finding 4): the tab closed after a save went through but before its device copy was
      // removed – the engine already holds that very kitchen (a newer version, the same document): it is synced, no
      // conflict; the copy goes. Compared as both read on this device (syncKitchen drops the engine's empty picks).
      if (draft && draft.base !== v.version && v.doc
        && JSON.stringify(syncKitchen(draft.doc, maps, photoIds)) === JSON.stringify(syncKitchen(v.doc, maps, photoIds))) {
        await d.backend.forgetKitchenDraft?.(job).catch(() => undefined);
        const kitchen = syncKitchen(v.doc, maps, photoIds);
        return { kitchen, kitchenVersion: v.version, kitchenError: null, kitchenDirty: !sameKitchen(kitchen, v.doc) };
      }
      if (draft) return draft.base === v.version ? fromDraft(v.version, null) : fromDraft(draft.base, 'KITCHEN_CONFLICT');
      const kitchen = syncKitchen(v.doc ?? emptyKitchen(), maps, photoIds);
      return { kitchen, kitchenVersion: v.version, kitchenError: null, kitchenDirty: !sameKitchen(kitchen, v.doc) };
    } catch (e) {
      const reason = e instanceof EngineError ? e.reason : 'SERVER_ERROR';
      if (draft) return { ...fromDraft(draft.base, reason), kitchenDirty: false };
      return { kitchen: null, kitchenVersion: 0, kitchenError: reason, kitchenDirty: false };
    }
  }
  async function saveKitchenNow(next: KitchenDoc) {
    const job = get().job;
    if (!job) return;
    kitchenSeq += 1;
    set({ kitchen: next, kitchenSave: 'saving', kitchenDirty: false });
    // Q6 (app-CLAUDE §6a): on the device first, then to the engine. A device that can't keep it still syncs; the
    // reason is shown if the sync fails too.
    let deviceFailed: string | null = null;
    try { await d.backend.saveKitchenDraft?.(job, { doc: next, base: get().kitchenVersion }); } catch (e) { deviceFailed = saveFailReason(e); }
    try {
      await writeLatest(`kitchen:${job}`, async () => {
        const v = await d.client.putKitchen(job, next, get().kitchenVersion);
        if (get().job !== job) return;
        set({ kitchenVersion: v.version, kitchenError: null });
        if (get().kitchen === next) await d.backend.forgetKitchenDraft?.(job).catch(() => undefined);   // synced
        else await d.backend.saveKitchenDraft?.(job, { doc: get().kitchen!, base: v.version }).catch(() => undefined);
      });
      if (get().job === job) set({ kitchenSave: 'saved' });
    } catch (e) {
      if (get().job === job) set({ kitchenSave: 'failed', kitchenError: e instanceof EngineError ? e.reason : deviceFailed ?? 'SERVER_ERROR' });
    }
  }
  return {
    settings: null, job: null, title: '', quote: null, photos: [], maps: [], loading: false, error: null, codesError: null,
    saveState: 'idle', invalidFields: [], jobSave: { job: null, state: 'idle', reason: null },
    kitchen: null, kitchenVersion: 0, kitchenError: null, kitchenSave: 'idle', kitchenDirty: false,

    async loadSettings(t) {
      // always from the backend: another login on this device must never see the previous carpenter's prices
      // the currency of new quotes follows the account's country (shown, not saved: the carpenter's numbers stay)
      // T-155: unless a save is still on its way (its chip must not jump back to idle)
      if (get().saveState !== 'saving') set({ saveState: 'idle' });   // T-019 r4: nothing changed yet on this screen
      const load = settingsLoads.start();
      const saved = await d.backend.loadSettings();
      // T-020: rates saved per ft² before they were canonical load per m² (idempotent; saved by the next edit)
      const s0 = settingsForCountry(withDefaults(saved ? migrateRates(saved) : {}, t, country()), country());
      // T-019 r4/r5: an old negative or unreadable rate loads as not set (the next edit saves); a stored 0 stays 0
      // T-123: brand-new settings start the first-run steps (core/setupSteps.ts); saved ones keep their mark or none
      const s: QuoteSettings = { ...s0, tax: fixTaxRate(s0.tax), ...(saved ? {} : { setup: 'pending' as const }) };
      // T-155: a newer read, a logout meanwhile (drop) or a change saved meanwhile: this read applies nothing (two
      // screens read the settings one after the other; the older answer used to put back what it read before the edit)
      if (!load.latest() || load.edited()) return get().settings ?? s;
      set({ settings: s });
      // T-018: the first defaults are kept at once, so a later country change can't swap the tax under quotes already
      // priced with them (only the currency of new quotes follows the country). T-155: in the settings' write line, so a
      // change saved after it is never overwritten by it.
      if (!saved) await writeLatest('settings', () => d.backend.saveSettings(s));
      return s;
    },

    async saveSettings(next) {
      // T-019 r3/r4: a negative rate is never saved, but nothing else is dropped: the other fields save, the rate keeps
      // its last good value and the field is marked invalid (the chip says "Not saved – fix the highlighted field")
      const bad = !taxRateOk(next.tax.ratePct);
      const cur = get().settings;
      const prev = cur ? cur.tax.ratePct : null;   // T-019 r5: null = not set (never turned into 0)
      const s = bad ? { ...next, tax: { ...next.tax, ratePct: taxRateOk(prev) ? prev : null } } : next;
      // the mark is set by a bad rate and cleared by a new good one; an edit of another field leaves it as it is
      if (bad || next.tax.ratePct !== prev) get().setFieldInvalid(TAX_FIELD.settings, bad);
      set({ settings: s });
      // T-155: a settings read that answers while this save is on its way (or started before it) keeps this change
      await settingsLoads.saving(saving(() => writeLatest('settings', () => d.backend.saveSettings(s))));
    },

    async openJob(job, t) {
      if (get().job !== job) set({ job, title: '', quote: null, photos: [], maps: [], jobSave: { job: null, state: 'idle', reason: null },
        kitchen: null, kitchenVersion: 0, kitchenError: null, kitchenSave: 'idle', kitchenDirty: false });
      set({ loading: true, error: null, codesError: null });
      const seq0 = kitchenSeq;
      // T-153: two screens may open the same job one after the other (the preview's summary bar, then the quote screen);
      // only the newest open applies its answer and ends the loading. An older one that ended first used to end the
      // loading early, the quote screen came up, and the newer open then put back the quote it had read before the
      // carpenter's first tap (a front picked on the scale step was lost). A change saved while this load ran stays too.
      const load = opens.start();
      const latest = () => load.latest() && get().job === job;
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
        let kv = await readKitchen(job, maps, photos.map((x) => x.photo_id));
        // a kitchen edit made while this load ran (e.g. a tap on the screen still showing the last load) is newer than
        // what was read: it stays (its save carries the version it started from)
        if (!latest()) return;
        const keep = kitchenSeq !== seq0 && get().job === job && get().kitchen;
        const edited = load.edited('quote') ? get().quote : null;
        // T-155: a map changed on the Openings or Drawing tab while this load ran (setMap) is newer than what was read:
        // it stays, and the kitchen read here follows it (as setMap does)
        const shown = new Map(get().maps.map((m) => [m.photo, m]));
        let kept = false;
        const merged = maps.map((m) => {
          const cur = shown.get(m.photo);
          if (!cur || !load.edited(`map:${m.photo}`)) return m;
          kept = true;
          return withMap(m, cur.map);
        });
        if (kept && !keep && kv.kitchen) {
          const k = syncKitchen(kv.kitchen, merged, photos.map((x) => x.photo_id));
          if (JSON.stringify(k) !== JSON.stringify(kv.kitchen)) kv = { ...kv, kitchen: k, kitchenDirty: true };
        }
        set({ title: p.title, quote: edited ?? openedQuote(q, country()), photos, maps: merged, loading: false, codesError, ...(keep ? {} : kv) });
      } catch (e) {
        if (latest()) set({ loading: false, error: e instanceof EngineError ? e.reason : 'SERVER_ERROR' });
      }
    },

    async update(f) {
      const { job, quote } = get();
      if (!job || !quote) return;
      let next = f(quote);
      // T-019 r3/r4: as saveSettings – a negative rate is not saved (last good value kept, field marked), the rest is
      const bad = !!next.simple?.tax && !taxRateOk(next.simple.tax.ratePct);
      // the job's own last rate; with none yet (it used the settings' tax), the settings' rate (T-019 r5: null = not set)
      const prev = quote.simple?.tax ? quote.simple.tax.ratePct : get().settings?.tax.ratePct ?? null;
      const changed = next.simple?.tax?.ratePct !== quote.simple?.tax?.ratePct;
      if (bad && next.simple.tax) {
        next = { ...next, simple: { ...next.simple, tax: { ...next.simple.tax, ratePct: taxRateOk(prev) ? prev : null } } };
      }
      if (bad || changed) get().setFieldInvalid(TAX_FIELD.job, bad);
      set({ quote: next });
      // T-153 / T-155: a job open that answers while this save is on its way (or started before it) keeps this quote
      await opens.saving(saving(() => savingJob(job, () => writeLatest(`job:${job}`, () => d.backend.saveJob(job, next)))), 'quote');
    },

    saveKitchen(next) {
      const run = saveKitchenNow(next);
      kitchenRunning.add(run);
      void run.finally(() => kitchenRunning.delete(run));
      return run;
    },

    async whenKitchenSaved() {
      while (kitchenRunning.size) await Promise.allSettled([...kitchenRunning]);
    },

    async ensureKitchen() {
      const st = get();
      if (!st.job || st.loading || !st.kitchen || !st.kitchenDirty || st.kitchenError !== null) return;
      await get().saveKitchen(st.kitchen);
    },

    async reloadKitchen() {
      const job = get().job;
      if (!job) return;
      // "Reload": the engine's kitchen replaces this device's copy (after a conflict the other device's edit wins)
      await d.backend.forgetKitchenDraft?.(job).catch(() => undefined);
      const kv = await readKitchen(job, get().maps, get().photos.map((x) => x.photo_id));
      if (get().job === job) set({ ...kv, kitchenSave: 'idle' });
    },

    setFieldInvalid(field, invalid) {
      const has = get().invalidFields.includes(field);
      if (invalid && !has) set({ invalidFields: [...get().invalidFields, field] });
      if (!invalid && has) set({ invalidFields: get().invalidFields.filter((x) => x !== field) });
    },

    setMap(photo, map, saved) {
      // T-155: a load running now keeps this map; r2: so does one that answers before the editor's save landed
      if (saved) void opens.saving(saved, `map:${photo}`).catch(() => undefined);
      else opens.edit(`map:${photo}`);
      set({ maps: get().maps.map((m) => (m.photo === photo ? withMap(m, map) : m)) });
      // T-042: a front drawn or removed on these tabs: the kitchen follows (a new front gets the next free number;
      // it is saved by the kitchen screen's next change)
      const k = get().kitchen;
      if (k) {
        const next = syncKitchen(k, get().maps, get().photos.map((x) => x.photo_id));
        if (JSON.stringify(next) !== JSON.stringify(k)) set({ kitchen: next, kitchenDirty: true });
      }
    },

    async forgetJob(job) {
      if (get().job === job) {
        // T-155: a load of it still running applies nothing, and the spinner stops (it used to stay on until the next open);
        // r3: no save of its maps still on its way or failed holds back a later load
        opens.forget();
        set({ job: null, title: '', quote: null, photos: [], maps: [], loading: false, error: null, invalidFields: [],
          jobSave: { job: null, state: 'idle', reason: null }, kitchen: null, kitchenVersion: 0, kitchenError: null, kitchenSave: 'idle', kitchenDirty: false });
      }
      await d.backend.forgetJob?.(job);
    },

    forgetInMemory() {
      // T-155: no load still running may put this login's settings, quote or maps back, and the spinner stops
      // r3: nor holds back a load of the next login (device copies go at logout, app-CLAUDE §6a)
      opens.forget();
      settingsLoads.forget();
      set({ settings: null, job: null, title: '', quote: null, photos: [], maps: [], loading: false, error: null, saveState: 'idle', invalidFields: [],
        jobSave: { job: null, state: 'idle', reason: null }, kitchen: null, kitchenVersion: 0, kitchenError: null, kitchenSave: 'idle', kitchenDirty: false });
    },

    async forget() {
      get().forgetInMemory();
      await d.backend.forgetJobs();
    },
  };
  });
}

/** A photo's map replaced. T-009d: a new row type makes the engine's codes from the last load out of date – the codes
 * are worked out here (rowCodes follows row_override) until the next load brings the engine's, which follow it too. */
function withMap(m: PhotoMap, map: MapSpec): PhotoMap {
  if (m.codes && m.map.row_override !== map.row_override) { const out = { ...m, map }; delete out.codes; return out; }
  return { ...m, map };
}
