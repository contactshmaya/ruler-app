// Editor state (Zustand vanilla store: no React here, the UI subscribes with zustand's hook).
import { createStore } from 'zustand/vanilla';
import type { Api, KitchenInfo, MapSource, SetInfo } from './api';
import { ApiError } from './api';
import { applyDrag, applySnap, startDrag, type DragStart } from './drag';
import { keepsSide, refreshSeamGaps, splitAllSeams, splitSeam } from './seams';
import { EditClock, type EditEvent, type EditOp } from './editlog';
import { lineExtent, moveSize } from './geom';
import { addFront, addFrontCorners, copyFront, deleteFront, joinFronts, moveFront, setFrontKind, splitFront, type FrontKind } from './ops';
import { joinCollinear } from './rows';
import { addAppliances, closeTowerGaps, isPlinth, missingAppliances, pairOf, plinthsBehind, reachFloor, sizePairs, underSink } from './rules';
import { setOpenBayAnswer } from './openBays';
import { cornersOutside, neverQuoted, partsToCheck, setFront, setSizeLike, squareFront, toggleBehind, type CheckItem, type PhotoSize } from './quote';
import { quad } from './geom';
import { addFill, clearFills, FILL_TOL_DEFAULT, FILL_TOL_MAX, FILL_TOL_MIN, FILL_TOL_STEP, refill, type Pixels } from './fill';
import { parseMap, type Line, type MapSpec, type OpenBayAnswer, type Pt } from './schema';
import { migrateMap, setQuoteClass, type QuoteClass } from './classes';
import {
  applyGuesses, confirmOpening, handleForAll, hasOpenings, needsOpening, nextToConfirm, sameForSimilar, setCup, setHandle,
  setHinges, setOpening, setRowType, stampSetBy, toConfirm, type Handle, type Opening, type RowType, type SetBy, type SizeMm,
} from './openings';
import { isPainted } from './ops';
import { addStrip, canMark, coverOf, setCover, toggleCabinetFront, type CoverPatch } from './underside';
import { loadRace } from './loadRace';
import { glassHintOpen, glassOn, glassToggleFor, isGlass, setGlass as glassSet, setGlassInclude as glassInclude, setGlassKind } from './glass';

export type Tool = 'select' | 'add' | 'join' | 'behind' | 'copy' | 'like' | 'fill' | 'doors';   // doors: T-149 "Which doors?"
export const SNAP_PX_DEFAULT = 10;
export const UNDO_LIMIT = 500;   // undo steps kept (also loaded back from the server after a reload)

export interface LastMove { lines: Record<string, number>; snapped: boolean; snapAction?: string | null }

export interface EditorState {
  setInfo: SetInfo | null;           // D-84: the open folder
  kitchens: KitchenInfo[];
  kitchen: string | null;
  base: MapSource;
  fromEdit: boolean;                 // loaded the saved edit of this base (else the original map)
  map: MapSpec | null;
  past: MapSpec[];
  future: MapSpec[];
  selectedFront: string | null;
  selectedLine: string | null;
  tool: Tool;
  rowMode: boolean;
  snapOn: boolean;
  snapPx: number;
  preview: boolean;
  previewColor: string;
  busy: boolean;
  /** T-156 r5: a straighten is on its way (the server may be finding the photo's handles); editing is paused. */
  straightening: boolean;
  message: { code: string; params?: Record<string, string | number> } | null;
  lastMove: LastMove | null;
  edits: number;
  saveState: 'saved' | 'saving' | 'error';
  unsaved: number;                   // edits waiting for the server (retried automatically)
  photo: PhotoSize | null;           // size of the photo shown (image px), set by the canvas
  finished: boolean;                 // the carpenter pressed "finish" on this kitchen
  agentMap: MapSpec | null;          // the kitchen's agent map (appliances to offer on hand / best maps, I26)
  edgeOnly: boolean;                 // D-78: a seam edge moves alone (sets the gap); off = both edges move together
  selectedOpenBay: string | null;    // T-160 r2: the open-bay item the carpenter picked (its box stands out)
  inspect: number | null;            // D-80: zoomed onto the selected front with this margin (share of its size)
  /**
   * Precise mapping (owner 12-12): a new front drawn against an existing one gets its own edge (two edges per seam) and
   * one edge moves alone. Default on for hand maps (mapping from scratch); off for AI maps (the carpenter's work, where
   * edges moving together give the cleanest painted result).
   */
  precise: boolean;
  /** Last keep-from-photo fill (I35): more / less redo this one. */
  lastFill: string | null;
  fillTol: number;
  /** D-159: the Quote's Openings tab is open for this person (null = not opened): edits there record `set_by`. */
  openingsBy: SetBy | null;
  /** After "Same for N similar" or "Use this handle on N fronts": the fronts it set (shown with Undo for at least 6 s). */
  bulkSet: string[] | null;
}

export interface EditorActions {
  loadKitchens(): Promise<void>;
  /** D-84: open another folder (set). Refused while edits are still waiting for the server. */
  openSet(path: string): Promise<boolean>;
  open(k: string, base: MapSource, preferEdit?: boolean): Promise<void>;
  resetToOriginal(): Promise<void>;
  setTool(t: Tool): void;
  set(p: Partial<Pick<EditorState, 'rowMode' | 'snapOn' | 'snapPx' | 'preview' | 'previewColor' | 'edgeOnly' | 'inspect'>>): void;
  /** Precise mapping on / off (also sets "one edge only" to match). */
  setPrecise(on: boolean): void;
  /** Copy the selected front so its centre lands on `at` (owner 12-12). */
  /** One copy of the selected front at `at`; `again` (Ctrl / Shift held) keeps the copy tool for one more. */
  copyTo(at: Pt, again?: boolean): boolean;
  /** Move a front whose lines are its own as a whole (I42): live preview from `orig`, then one undo step. */
  previewMove(id: string, orig: MapSpec, delta: Pt): void;
  finishMove(id: string, orig: MapSpec, delta: Pt): void;
  /** Quote the selected front at the size of front `like` (null = its own size again). */
  sizeLike(like: string | null): void;
  /** Keep-from-photo fill at `at` (image px) on the front under it; `px` = the work image's pixels. */
  fillAt(px: Pixels, at: Pt): void;
  /** Redo the last fill keeping more (+1) or less (-1) of the object. */
  fillMore(px: Pixels, dir: 1 | -1): void;
  /** Remove the selected front's fills. */
  clearFrontFills(): void;
  selectFront(id: string | null): void;
  /** T-160 r2: pick an open-bay item (null = none); its box stands out on the photo. Not a map edit. */
  pickOpenBay(id: string | null): void;
  selectLine(name: string | null): void;
  previewDrag(d: DragStart, delta: Pt): void;
  finishDrag(d: DragStart, delta: Pt): Promise<void>;
  split(how: 'v' | 'h'): void;
  joinWith(otherId: string): void;
  add(p0: Pt, p1: Pt): void;
  addCorners(taps: Pt[], tol: number): boolean;
  remove(): void;
  setKind(k: Exclude<FrontKind, 'other'>): void;
  /** T-024 (flag `glass`): the selected front is glass (on) or a solid front (off); one undo step. No-op with the flag off. */
  setGlass(on: boolean): void;
  /** T-024 (flag `glass`): include the selected glass front (paint and quote = `quote: true`) or not; one undo step. */
  setGlassInclude(on: boolean): void;
  /** T-024: the carpenter accepts the engine's glass hint on this front (one tap = glass, one undo step, selects it). */
  acceptGlassHint(id: string): void;
  /** T-160: the carpenter answers an open-bay hint: "front" (a front is missing: the add tool opens so he draws it) or
   * "open" (open on purpose: leave it). Saved on the map's hint only (no geometry), one undo step. */
  answerOpenBay(id: string, answer: OpenBayAnswer): void;
  undo(): void;
  redo(): void;
  retrySave(): void;
  setPhoto(p: PhotoSize | null): void;
  setQuote(on: boolean): void;
  /** D-96: put the selected door / drawer / panel in a class; 'notFront' turns it into an appliance (D-74). */
  setClass(cls: QuoteClass): void;
  /** T-149: the underside cover mark of the selected wall cabinet (door / panel or its strip). */
  setCover(patch: CoverPatch): void;
  /** T-149 "Mark it on the photo": a strip under the selected cabinet; it becomes the selection. */
  addUndersideStrip(): void;
  /** T-149 "Which doors?": a tapped wall front joins / leaves the selected cabinet. */
  toggleCoverFront(frontId: string): void;
  setChecked(on: boolean): void;
  square(): void;
  behindOf(frontId: string): void;
  /** Rule I13 on the selected front (the part right under the sink). */
  underSink(): void;
  /** Rule I14: quote the selected front the same size as its column partner (on) or at its own size (off). */
  setSameSize(on: boolean): void;
  /** Rule I11: the carpenter says this kitchen has no plinth to map. */
  setNoPlinth(on: boolean): void;
  /** Rule I12: the plinth is cut in line with the floor tiles (tile plinth, not replaced). */
  setTilePlinth(on: boolean): void;
  /** Rule I16: close the shadow gaps in towers (the lower front's top moves up to the front above). */
  closeGaps(): void;
  /** Parts still to check; with none (or force) the kitchen is marked finished and logged. */
  finish(force: boolean): CheckItem[];
  /** Undo "finish": the kitchen is open again (owner 2026-12-05). Editing never stopped; this only clears the mark. */
  reopen(): void;
  /** D-77: the owner marks this map as checked and right (only checked maps count as reference, D-70). */
  setOwnerChecked(on: boolean): void;
  /** I19: the selected (hidden) side panel reaches the floor like panel `like`. */
  reachFloorLike(like: string): void;
  /** I18: turn every line to its vanishing point, unless the photo clearly shows otherwise (one undo step). */
  straighten(): Promise<void>;
  /** T-156 r5: stop waiting for the straighten; its answer is then ignored and the map stays as it is. */
  cancelStraighten(): void;
  /** I26: add the appliances the agent map found (fronts they overlap are listed to check). */
  addAgentAppliances(): void;
  /** D-78: turn the selected line (or every shared line) into a seam of two edges, then let the photo place each edge. */
  splitSeam(all?: boolean): Promise<void>;
  /** D-80: move the selected line by (dx, dy) image px across itself (no photo snap: a fine adjustment). */
  nudge(dx: number, dy: number): void;
  /** D-159: the Quote's Openings tab opens (after the customer signed): every front without a set opening gets its
   * guess (one undo step, none when nothing changes), the first front to check is selected; later edits record `by`. */
  startOpenings(by: SetBy, signed: boolean): void;
  /** D-159: the selected front's handle on every front without one (one undo step). */
  handleForAll(): void;
  /** The Openings tab, on the selected front (each one undo step, saved at once). */
  setOpening(o: Opening): void;
  setHinges(n: number, size: SizeMm): void;
  setCup(index: number, mm: number, size: SizeMm): void;
  setHandle(patch: Partial<Handle>): void;
  /** Copy the selected front's opening, hinges and handle to its similar fronts (pair partners mirrored), one step. */
  sameForSimilar(mmPerPx: number | null): void;
  /** Mark the selected front as confirmed and go to the next one to check (reading order). */
  confirmNext(): void;
  /** T-009d: W / B for the row the app guessed with no floor cue (map `row_override`), one undo step, saved at once.
   * Not an opening: open to the carpenter and the measurer (a code, no money, D-146) on the Openings and Drawing tabs. */
  setRowType(type: RowType): void;
}

export type EditorStore = ReturnType<typeof createEditorStore>;

export interface StoreOptions {
  /** D-97: precise-mapping default when a map opens (set per editor version, see edition.ts). */
  preciseFor?: (base: MapSource) => boolean;
}

export function createEditorStore(api: Api, now: () => number = () => Date.now(), opts: StoreOptions = {}) {
  const preciseFor = opts.preciseFor ?? ((base: MapSource) => base === 'hand');
  let clock = new EditClock(now());
  let saveChain: Promise<void> = Promise.resolve();
  let straightenSeq = 0;                             // T-156 r5: only the newest, not cancelled straighten applies
  const outbox: { k: string; base: MapSource; map: MapSpec | null; ev: EditEvent | null }[] = [];
  // T-155: map opens – only the newest one applies its answer; an edit of that map ('<kitchen>:<base>') made while it
  // ran stays on screen (it is saved; the loaded copy was read before it)
  const mapLoads = loadRace();

  return createStore<EditorState & EditorActions>()((set, get) => {
    /** Unsent saves stay here until the server takes them (a failed save is retried, never dropped). */
    function queueSave(map: MapSpec | null, ev: EditEvent | null) {
      const { kitchen, base } = get();
      if (!kitchen) return;
      if (map) mapLoads.edit(`${kitchen}:${base}`);
      outbox.push({ k: kitchen, base, map, ev });
      flush();
    }

    function flush() {
      set({ saveState: 'saving' });
      saveChain = saveChain
        .then(async () => {
          while (outbox.length) {
            // oldest first, every version (each one is an undo step after a reload), then its log event
            const x = outbox[0]!;
            if (x.map) {
              await api.saveMap(x.k, x.base, x.map);
              x.map = null;                                             // saved: a retry only re-sends the log
              const kitchens = get().kitchens.map((y) =>
                y.id === x.k && !y.edits.includes(x.base) ? { ...y, edits: [...y.edits, x.base] } : y);
              set({ kitchens });
            }
            if (x.ev) await api.log(x.k, x.base, [x.ev]);
            outbox.shift();
          }
          const msg = get().message?.code;
          set({ saveState: 'saved', unsaved: 0, ...(msg === 'error.save' ? { message: { code: 'info.saveRecovered' } } : {}) });
        })
        .catch(() => set({ saveState: 'error', unsaved: outbox.length, message: { code: 'error.save', params: { n: outbox.length } } }));
    }

    function event(op: EditOp, extra: Partial<EditEvent>): EditEvent {
      const { kitchen, base } = get();
      return { ...clock.stamp(now()), k: kitchen ?? '', base, op, ...extra };
    }

    /** T-154 (rulebook a2): the marks and the plinth rule for a map that changed without `commit` (drag, undo, redo).
     * `from` is the map on screen before the step. When `next` differs from it only in the two marks (undo / redo of
     * the check or of finish), `next` is kept as it is. Otherwise both marks go (D-77, D-177) and the plinth stands
     * behind the fronts over it (owner 12-12), as in `commit`. */
    function settleStep(from: MapSpec, next: MapSpec): { map: MapSpec; unchecked: boolean; plinth_behind: string[] } {
      if (sameButMarks(from, next)) return { map: next, unchecked: false, plinth_behind: [] };
      const unchecked = !!next.owner_checked;
      if (next.owner_checked || next.carpenter_checked) {
        next = { ...next };
        delete next.owner_checked;
        delete next.carpenter_checked;
      }
      const pb = plinthsBehind(next);
      return { map: pb.map, unchecked, plinth_behind: pb.added };
    }

    /** Every change goes through here: history, autosave, log. */
    function commit(next: MapSpec, op: EditOp, extra: Partial<EditEvent> = {}, patch: Partial<EditorState> = {}) {
      const { map, past, edits } = get();
      if (!map) return;
      if (next.owner_checked && op !== 'owner_check') {
        // D-77: a checked map that changes is no longer checked – the owner checks it again
        next = { ...next };
        delete next.owner_checked;
        patch = { message: { code: 'info.uncheckedByEdit' }, ...patch };
      }
      if (next.carpenter_checked) {
        // D-177 (T-023 r2): the carpenter's "finish" is stored on the map; any edit clears it (finish again). The
        // session's `finished` flag is left as it was (reopen still works); the screen shows "finished" only while
        // the map carries the mark (finishedNow).
        next = { ...next };
        delete next.carpenter_checked;
      }
      // owner 12-12: a plinth is always behind the fronts and appliances over it
      const pb = plinthsBehind(next);
      if (pb.added.length) { next = pb.map; extra = { ...extra, detail: { ...(extra.detail ?? {}), plinth_behind: pb.added } }; }
      // elevation (b): once a map has openings, guessed ones follow every edit (kind, size); set ones never change
      if (hasOpenings(next)) next = applyGuesses(next);
      const by = get().openingsBy;
      if (op === 'opening' && by) next = stampSetBy(map, next, by);   // D-159: who set it
      set({ map: next, past: [...past, map].slice(-UNDO_LIMIT), future: [], edits: edits + 1, bulkSet: null, ...patch });
      queueSave(next, event(op, extra));
    }

    function linesOf(m: MapSpec, names: string[]): Record<string, Line> {
      return Object.fromEntries(names.filter((n) => m.lines[n]).map((n) => [n, m.lines[n]!]));
    }

    return {
      setInfo: null,
      kitchens: [],
      kitchen: null,
      base: 'agent',
      fromEdit: false,
      map: null,
      past: [],
      future: [],
      selectedFront: null,
      selectedLine: null,
      selectedOpenBay: null,
      tool: 'select',
      rowMode: true,
      snapOn: true,
      snapPx: SNAP_PX_DEFAULT,
      preview: false,
      previewColor: '#4f7a6a',
      busy: false,
      straightening: false,
      message: null,
      lastMove: null,
      edits: 0,
      saveState: 'saved',
      unsaved: 0,
      photo: null,
      finished: false,
      agentMap: null,
      edgeOnly: false,
      inspect: null,
      precise: false,
      lastFill: null,
      fillTol: FILL_TOL_DEFAULT,
      openingsBy: null,
      bulkSet: null,

      async loadKitchens() {
        try {
          const setInfo = await api.getSet().catch(() => get().setInfo);
          set({ kitchens: await api.kitchens(), setInfo });
        } catch (e) {
          set({ message: { code: e instanceof ApiError && e.code === 'ENGINE_DOWN' ? 'error.engineDown' : 'error.load' } });
        }
      },

      async openSet(path) {
        await saveChain;
        if (outbox.length) {
          set({ message: { code: 'error.setUnsaved', params: { n: outbox.length } } });
          return false;
        }
        set({ busy: true, message: null });
        try {
          const info = await api.openSet(path);
          set({
            setInfo: info, kitchens: await api.kitchens(), kitchen: null, map: null, past: [], future: [], edits: 0,
            selectedFront: null, selectedLine: null, selectedOpenBay: null, lastMove: null, finished: false, agentMap: null, inspect: null,
            busy: false,
            message: { code: 'info.setOpened', params: { name: info.name, n: info.kitchens, made: info.made_maps ?? 0 } },
          });
          return true;
        } catch (e) {
          const code = e instanceof ApiError ? e.code : '';
          set({ busy: false, message: { code: code === 'ENGINE_DOWN' ? 'error.engineDown' : code === 'FOLDER_MISSING' ? 'error.folderMissing' : 'error.setOpen' } });
          return false;
        }
      },

      async open(k, base, preferEdit = true) {
        straightenSeq++;                                 // T-156 r5: a straighten still on its way is for the old map
        set({ busy: true, straightening: false, message: null });
        const info = get().kitchens.find((x) => x.id === k);
        // a kitchen without the current kind of map (e.g. the owner's own kitchen: hand map only) opens one it has
        if (info && !info.maps.includes(base) && info.maps.length) base = info.maps[0]!;
        const edited = preferEdit && !!info?.edits.includes(base);
        const load = mapLoads.start();
        try {
          const parsed = parseMap(await api.getMap(k, base, edited));
          if (!load.latest()) return;   // T-155: a newer open (another photo or map kind) applies its own answer
          if (!parsed.ok) {
            set({ busy: false, message: { code: 'error.mapInvalid', params: { n: parsed.errors.length } } });
            return;
          }
          // D-96: maps saved before the three not-quoted classes get them here (saved with the next edit)
          let map = migrateMap(parsed.map).map;
          let joined = 0;
          if (base === 'best' && !edited) {
            // best maps have one line per front side: join sides that are one straight line, so a row drags as one
            const j = joinCollinear(map);
            map = j.map;
            joined = j.removed;
          }
          // undo after a reload: earlier saved versions of this edit (the newest one is the map itself)
          let past: MapSpec[] = [];
          if (edited) {
            const vs = await api.history(k, base).catch(() => [] as unknown[]);
            past = vs.flatMap((v) => { const r = parseMap(v); return r.ok ? [migrateMap(r.map).map] : []; });
            const last = past[past.length - 1];
            if (last && JSON.stringify(last) === JSON.stringify(map)) past.pop();
            past = past.slice(-UNDO_LIMIT);
          }
          let agentMap: MapSpec | null = null;
          if (base !== 'agent' && info?.maps.includes('agent')) {
            const a = parseMap(await api.getMap(k, 'agent', false).catch(() => null));
            agentMap = a.ok ? migrateMap(a.map).map : null;
          }
          // T-155: a quick switch back and forth: the older open that answers last must not bring its map back; a
          // change made to this very map while it loaded (a tab still showing it) is newer than the copy read: it stays
          if (!load.latest()) return;
          if (load.edited(`${k}:${base}`) && get().kitchen === k && get().base === base && get().map) { set({ busy: false }); return; }
          clock = new EditClock(now());
          set({
            agentMap,
            kitchen: k, base, fromEdit: edited, map, past, future: [], edits: 0, selectedFront: null,
            selectedLine: null, lastMove: null, busy: false, tool: 'select', finished: !!map.carpenter_checked, inspect: null, openingsBy: null, bulkSet: null,
            precise: preciseFor(base), edgeOnly: preciseFor(base),
            message: joined ? { code: 'info.joined', params: { n: joined } } : null,
          });
          const ev = event('open', { detail: { from_edit: edited, joined_lines: joined, fronts: map.fronts.length } });
          queueSave(null, ev);
        } catch (e) {
          if (load.latest()) set({ busy: false, message: { code: e instanceof ApiError && e.code === 'ENGINE_DOWN' ? 'error.engineDown' : 'error.load' } });
        }
      },

      async resetToOriginal() {
        const { kitchen, base } = get();
        if (!kitchen) return;
        const prev = get().map;
        const before = get().past;
        await get().open(kitchen, base, false);
        const m = get().map;
        if (m && prev) {
          set({ past: [...before, prev].slice(-UNDO_LIMIT) });     // the reset itself can be undone, and so can what came before
          queueSave(m, event('reset', {}));
        }
      },

      setTool: (tool) => set({ tool, message: null }),
      set: (p) => set(p),
      setPrecise: (on) => set({ precise: on, edgeOnly: on }),

      copyTo(at, again = false) {
        const { map, selectedFront, precise } = get();
        if (!map || !selectedFront) return false;
        const r = copyFront(map, selectedFront, at);
        if (!r) { set({ message: { code: 'error.addShape' } }); return false; }
        // owner 12-12 (I42): one tap = one copy, then back to select so the copy can be edited or moved
        commit(r.map, 'add', { target: [r.id], detail: { how: 'copy', from: selectedFront, precise, again } },
          { selectedFront: r.id, tool: again ? 'copy' : 'select', message: again ? null : { code: 'info.copyMove' } });
        return true;
      },

      previewMove(id, orig, delta) {
        set({ map: moveFront(orig, id, delta) ?? orig });
      },

      finishMove(id, orig, delta) {
        const moved = Math.hypot(delta[0], delta[1]) >= 0.5 ? moveFront(orig, id, delta) : null;
        set({ map: orig });
        if (moved) commit(moved, 'move', { target: [id], detail: { dx: round2(delta[0]), dy: round2(delta[1]) } });
      },

      sizeLike(like) {
        const { map, selectedFront } = get();
        if (!map || !selectedFront) return;
        const next = setSizeLike(map, selectedFront, like);
        if (!next) { set({ message: { code: 'error.sizeLike' }, tool: 'select' }); return; }
        commit(next, 'size', { target: like ? [selectedFront, like] : [selectedFront], detail: { size_like: like } },
          { tool: 'select', message: null });
      },
      fillAt(px, at) {
        const { map, fillTol } = get();
        if (!map) return;
        const r = addFill(map, px, at, fillTol);
        if ('error' in r) { set({ message: { code: `error.fill.${r.error}` } }); return; }
        commit(r.map, 'fill', { target: [r.front], detail: { fill: r.id, seed: at, tol: fillTol, px: r.n } },
          { selectedFront: r.front, lastFill: r.id, tool: 'fill', message: null });
      },

      fillMore(px, dir) {
        const { map, lastFill, fillTol } = get();
        if (!map || !lastFill) return;
        const tol = Math.min(FILL_TOL_MAX, Math.max(FILL_TOL_MIN, fillTol + dir * FILL_TOL_STEP));
        if (tol === fillTol) return;
        const r = refill(map, px, lastFill, tol);
        if ('error' in r) { set({ message: { code: `error.fill.${r.error}` } }); return; }
        commit(r.map, 'fill', { target: [r.front], detail: { fill: r.id, tol, px: r.n } }, { fillTol: tol, message: null });
      },

      clearFrontFills() {
        const { map, selectedFront } = get();
        if (!map || !selectedFront) return;
        const next = clearFills(map, selectedFront);
        if (next !== map) commit(next, 'fill', { target: [selectedFront], detail: { cleared: true } }, { lastFill: null });
      },
      selectFront: (id) => set({ selectedFront: id, selectedLine: null, ...(id ? { selectedOpenBay: null } : { inspect: null }) }),
      pickOpenBay: (id) => set({ selectedOpenBay: id, ...(id ? { selectedFront: null, selectedLine: null, inspect: null } : {}) }),
      selectLine: (name) => set({ selectedLine: name }),

      previewDrag(d, delta) {
        set({ map: applyDrag(d, delta) });
      },

      async finishDrag(d, delta) {
        const moved = applyDrag(d, delta);
        const names = [...d.group.snap, ...d.group.follow];
        const before = linesOf(d.map, names);
        const ext = Object.fromEntries(names.map((n) => [n, lineExtent(d.map, n)]));
        const sizes = (m: MapSpec) =>
          Object.fromEntries(names.filter((n) => m.lines[n]).map((n) => [n, round2(moveSize(before[n]!, m.lines[n]!, ext[n] ?? null))]));
        if (Math.hypot(delta[0], delta[1]) < 0.5) {   // a tap, not a drag
          set({ map: d.orig, selectedLine: d.detachedFrom ?? d.name });
          return;
        }
        let final = moved;
        let snapped = false;
        let snapAction: string | null | undefined;
        set({ map: moved, past: [...get().past, d.orig].slice(-UNDO_LIMIT), future: [], busy: get().snapOn });
        if (get().snapOn && get().kitchen) {
          try {
            const r = await api.snap(get().kitchen!, moved, d.group.snap, get().snapPx);
            const got: Record<string, Line> = {};
            for (const [n, v] of Object.entries(r.lines)) if (v.action === 'moved' && v.line) got[n] = v.line;
            snapAction = r.lines[d.name]?.action;
            final = applySnap(moved, d, got);
            snapped = Object.keys(got).length > 0;
          } catch (e) {
            // say why: server down, or the engine's own reason (SNAP_FAILED:<type>, PHOTO_MISSING …)
            set({ message: { code: 'error.snap', params: { reason: e instanceof ApiError ? e.code : 'ERROR' } } });
          }
        }
        const moved_px = sizes(final);
        // T-154: a drag clears the marks and keeps the plinth behind, like every other edit (commit)
        const st = settleStep(d.orig, final);
        final = st.map;
        set({ map: final, busy: false, selectedLine: d.name, edits: get().edits + 1, lastMove: { lines: moved_px, snapped, snapAction },
          ...(st.unchecked ? { message: { code: 'info.uncheckedByEdit' } } : {}) });
        queueSave(final, event('drag', {
          target: names, moved_px, before, after: linesOf(final, names),
          detail: { grab_t: round2(d.t), drag_px: round2(Math.hypot(delta[0], delta[1])), snapped, snap_action: snapAction ?? null,
            row_mode: get().rowMode, hand_px: sizes(moved), split_from: d.detachedFrom,
            ...(st.plinth_behind.length ? { plinth_behind: st.plinth_behind } : {}) },
        }));
      },

      split(how) {
        const { map, selectedFront } = get();
        if (!map || !selectedFront) return;
        const r = splitFront(map, selectedFront, how);
        if (!r) return;
        commit(r.map, 'split', { target: [selectedFront, ...r.ids], detail: { how, line: r.line } }, { selectedFront: r.ids[0] });
      },

      joinWith(otherId) {
        const { map, selectedFront } = get();
        if (!map || !selectedFront) return;
        const next = joinFronts(map, selectedFront, otherId);
        if (!next) {
          set({ message: { code: 'error.notNeighbours' } });
          return;
        }
        commit(next, 'join', { target: [selectedFront, otherId] }, { tool: 'select', message: null });
      },

      add(p0, p1) {
        const { map } = get();
        if (!map || Math.abs(p1[0] - p0[0]) < 8 || Math.abs(p1[1] - p0[1]) < 8) return;
        const r = addFront(map, p0, p1);
        commit(r.map, 'add', { target: [r.id] }, { selectedFront: r.id, tool: 'select' });
      },

      addCorners(taps, tol) {
        const { map } = get();
        if (!map) return false;
        const r = addFrontCorners(map, taps, tol, get().precise);
        if (!r) {
          set({ message: { code: 'error.addShape' } });
          return false;
        }
        // a part reaching past the photo edge gets opposite sides parallel (owner 2026-12-05, I7)
        const { photo } = get();
        const f = r.map.fronts.find((x) => x.id === r.id)!;
        const q = quad(r.map, f);
        const outside = q && photo ? cornersOutside(q, photo) : 0;
        if (outside) r.map = squareFront(r.map, r.id, photo) ?? r.map;
        commit(r.map, 'add', { target: [r.id], detail: { how: 'corners', reused_lines: r.reused, squared: outside > 0, precise: get().precise } },
          { selectedFront: r.id, tool: 'select', message: null });
        return true;
      },

      setPhoto(photo) { set({ photo }); },

      setQuote(on) {
        const { map, selectedFront } = get();
        if (!map || !selectedFront) return;
        // owner 12-12: replacing or keeping the plinth applies to every plinth part (the mark is still stored per part)
        const sel = map.fronts.find((f) => f.id === selectedFront);
        const ids = sel && isPlinth(sel) ? map.fronts.filter(isPlinth).map((f) => f.id) : [selectedFront];
        // D-119: an appliance or other part is never quoted – there is no switch for it
        if (sel && neverQuoted(sel)) return;
        let next = map;
        // D-96: a door / drawer / panel switched out of the quote without a reason = the client keeps it
        for (const id of ids) {
          const f = next.fronts.find((x) => x.id === id);
          next = f && isPainted(f) ? setQuoteClass(next, id, on ? 'quoted' : 'notReplaced') : setFront(next, id, { quote: on });
        }
        commit(next, 'quote', { target: ids, detail: { quote: on } });
      },

      setClass(cls) {
        const { map, selectedFront } = get();
        const f = map?.fronts.find((x) => x.id === selectedFront);
        if (!map || !f || !isPainted(f)) return;
        if (cls === 'notFront') {
          // D-96 class 3: never painted or priced – the kind becomes appliance and every quote mark goes (even quote: true)
          const next = migrateMap(setFront(setFrontKind(map, f.id, 'appliance'), f.id, { quote: undefined })).map;
          commit(next, 'type', { target: [f.id], detail: { from: { type: f.type, kind: f.kind }, to: 'appliance', class: cls } });
          return;
        }
        commit(setQuoteClass(map, f.id, cls), 'quote', { target: [f.id], detail: { class: cls } });
      },

      setCover(patch) {
        const { map, selectedFront } = get();
        if (!map || !selectedFront || !canMark(map, selectedFront)) return;
        const next = setCover(map, selectedFront, patch);
        if (next !== map) commit(next, 'underside', { target: coverOf(next, selectedFront)?.fronts ?? [selectedFront], detail: { ...patch } });
      },

      addUndersideStrip() {
        const { map, selectedFront } = get();
        if (!map || !selectedFront || !canMark(map, selectedFront)) return;
        const r = addStrip(map, selectedFront);
        if (r) commit(r.map, 'underside', { target: [r.id], detail: { strip: r.id } }, { selectedFront: r.id, selectedLine: null, tool: 'select' });
      },

      toggleCoverFront(frontId) {
        const { map, selectedFront } = get();
        if (!map || !selectedFront) return;
        const next = toggleCabinetFront(map, selectedFront, frontId);
        if (next !== map) commit(next, 'underside', { target: [frontId], detail: { cabinet: coverOf(next, selectedFront)?.fronts ?? [] } });
      },

      setChecked(on) {
        const { map, selectedFront } = get();
        if (!map || !selectedFront) return;
        commit(setFront(map, selectedFront, { checked: on }), 'check', { target: [selectedFront], detail: { checked: on } });
      },

      square() {
        const { map, selectedFront, photo } = get();
        if (!map || !selectedFront) return;
        const next = squareFront(map, selectedFront, photo);
        if (next && next !== map) commit(next, 'square', { target: [selectedFront] });
      },

      behindOf(frontId) {
        const { map, selectedFront } = get();
        if (!map || !selectedFront) return;
        const next = toggleBehind(map, selectedFront, frontId);
        if (!next) {
          set({ message: { code: 'error.behind' } });
          return;
        }
        commit(next, 'behind', { target: [selectedFront, frontId] }, { tool: 'select', message: null });
      },

      underSink() {
        const { map, selectedFront } = get();
        if (!map || !selectedFront) return;
        const r = underSink(map, selectedFront);
        if (r) commit(r.map, 'sink', { target: [selectedFront, ...r.changes.map((c) => c.id)], detail: { changes: r.changes } });
      },

      setSameSize(on) {
        const { map, selectedFront } = get();
        if (!map || !selectedFront) return;
        const p = pairOf(sizePairs(map, true), selectedFront);
        if (!p) return;
        let next = map;
        for (const id of [selectedFront, p.other]) next = setFront(next, id, { own_size: on ? undefined : true });
        commit(next, 'size', { target: [selectedFront, p.other], detail: { same_size: on, photo_diff: p.diff, axis: p.axis, sure: p.sure } });
      },

      setNoPlinth(on) {
        const { map } = get();
        if (!map) return;
        const next: MapSpec = { ...map };
        if (on) next.no_plinth = true; else delete next.no_plinth;
        commit(next, 'plinth', { detail: { no_plinth: on } });
      },

      setTilePlinth(on) {
        const { map } = get();
        if (!map) return;
        const next: MapSpec = { ...map };
        if (on) next.tile_plinth = true; else delete next.tile_plinth;
        commit(next, 'plinth', { detail: { tile_plinth: on } });
      },

      closeGaps() {
        const { map } = get();
        if (!map) return;
        const r = closeTowerGaps(map);
        if (r.gaps.length) commit(r.map, 'gaps', { target: r.gaps.map((g) => g.lower), detail: { gaps: r.gaps } });
      },

      finish(force) {
        const { map, photo } = get();
        if (!map) return [];
        const open = partsToCheck(map, photo);
        if (open.length && !force) return open;
        // D-177 (T-023 r2): the finish mark is stored on the map (ISO time), so the engine knows the carpenter checked
        // it; not an undo step (an undo is an edit and clears it anyway)
        const next: MapSpec = { ...map, carpenter_checked: new Date(now()).toISOString() };
        set({ finished: true, map: next });
        queueSave(next, event('finish', { detail: { unchecked: open.map((x) => x.id), forced: open.length > 0 } }));
        return open;
      },

      addAgentAppliances() {
        const { map, agentMap } = get();
        if (!map) return;
        const r = addAppliances(map, missingAppliances(map, agentMap));
        if (r.added.length) commit(r.map, 'appliances', { target: r.added, detail: { added: r.added } });
      },

      async straighten() {
        const { map, kitchen } = get();
        if (!map || !kitchen || get().busy) return;
        const my = ++straightenSeq;
        set({ busy: true, straightening: true, message: null });
        try {
          const r = await api.straighten(kitchen, map);
          if (my !== straightenSeq) return;              // cancelled, or another map opened: nothing changes
          set({ straightening: false });
          const lines = { ...map.lines };
          const turned: string[] = [];
          const kept: string[] = [];
          for (const [n, v] of Object.entries(r.lines)) {
            if (!map.lines[n]) continue;
            if (v.apply && v.line && v.action !== 'ok') { lines[n] = v.line; turned.push(n); }
            else if (v.action.startsWith('flag_')) kept.push(n);
          }
          set({ busy: false });
          if (!turned.length) { set({ message: { code: 'info.straightNone', params: { kept: kept.length } } }); return; }
          commit({ ...map, lines }, 'straighten', {
            target: turned, before: linesOf(map, turned), after: linesOf({ ...map, lines }, turned),
            detail: { kept, engine: r.engine },
          }, { message: { code: 'info.straightened', params: { n: turned.length, kept: kept.length } } });
        } catch (e) {
          if (my !== straightenSeq) return;
          set({ busy: false, straightening: false, message: { code: 'error.straighten', params: { reason: e instanceof ApiError ? e.code : 'ERROR' } } });
        }
      },

      cancelStraighten() {
        if (!get().straightening) return;
        straightenSeq++;
        set({ busy: false, straightening: false, message: { code: 'info.straightenCancelled' } });
      },

      reachFloorLike(like) {
        const { map, selectedFront } = get();
        if (!map || !selectedFront) return;
        const next = reachFloor(map, selectedFront, like);
        if (next) commit(next, 'floor', { target: [selectedFront], detail: { like } });
      },

      async splitSeam(all = false) {
        const { map, selectedLine, kitchen } = get();
        if (!map || get().busy || (!all && !selectedLine)) return;
        const r = all ? splitAllSeams(map) : splitSeam(map, selectedLine!);
        if (!r || !r.edges.length) { set({ message: { code: 'info.seamNone' } }); return; }
        let next = r.map;
        let placed = 0;
        if (get().snapOn && kitchen) {
          set({ busy: true });
          try {
            // each edge on its own photo edge, searching only near the old line (the gap is a few px)
            const s = await api.snap(kitchen, next, r.edges, Math.min(get().snapPx, 5));
            const lines = { ...next.lines };
            for (const [n, v] of Object.entries(s.lines)) if (v.action === 'moved' && v.line && n in lines && keepsSide(next, n, v.line)) { lines[n] = v.line; placed++; }
            next = refreshSeamGaps({ ...next, lines });
          } catch (e) {
            set({ message: { code: 'error.snap', params: { reason: e instanceof ApiError ? e.code : 'ERROR' } } });
          }
          set({ busy: false });
        }
        commit(next, 'seam', { target: r.edges, detail: { all, placed } },
          { selectedLine: all ? null : r.edges[0], message: { code: 'info.seamSplit', params: { n: r.edges.length / 2, placed } } });
      },

      nudge(dx, dy) {
        const { map, selectedLine, selectedFront, rowMode, edgeOnly } = get();
        if (!map || !selectedLine) return;
        const d = startDrag(map, selectedLine, 0.5, rowMode, 'shift', undefined, edgeOnly, selectedFront);
        if (!d) return;
        const next = refreshSeamGaps(applyDrag(d, [dx, dy]));
        const names = [...d.group.snap, ...d.group.follow];
        commit(next, 'nudge', { target: names, before: linesOf(map, names), after: linesOf(next, names),
          detail: { dx, dy, edge_only: edgeOnly, split_from: d.detachedFrom } }, { selectedLine: d.name });
      },

      setOwnerChecked(on) {
        const { map } = get();
        if (!map) return;
        const next: MapSpec = { ...map };
        if (on) next.owner_checked = new Date(now()).toISOString(); else delete next.owner_checked;
        commit(next, 'owner_check', { detail: { checked: on } });
      },

      reopen() {
        const { map } = get();
        if (!get().finished) return;
        if (map?.carpenter_checked) {
          const next: MapSpec = { ...map };
          delete next.carpenter_checked;
          set({ finished: false, map: next });
          queueSave(next, event('reopen', {}));
          return;
        }
        set({ finished: false });
        queueSave(null, event('reopen', {}));
      },

      remove() {
        const { map, selectedFront } = get();
        if (!map || !selectedFront) return;
        const f = map.fronts.find((x) => x.id === selectedFront);
        commit(clearFills(deleteFront(map, selectedFront), selectedFront), 'delete', { target: [selectedFront], detail: { front: f } }, { selectedFront: null });
      },

      setGlass(on) {
        const { map, selectedFront } = get();
        const f = map?.fronts.find((x) => x.id === selectedFront);
        if (!glassOn() || !map || !f) return;
        const next = glassSet(map, f.id, on);
        if (next === map) return;
        // an accepted engine hint is logged as such (the hint itself stays on the map, read-only)
        commit(next, 'type', { target: [f.id], detail: { from: { type: f.type, kind: f.kind }, glass: on, ...(on && glassHintOpen(f) ? { hint: true } : {}) } });
      },

      acceptGlassHint(id) {
        const { map } = get();
        const f = map?.fronts.find((x) => x.id === id);
        if (!glassOn() || !map || !f || !glassHintOpen(f)) return;
        commit(glassSet(map, id, true), 'type', { target: [id], detail: { from: { type: f.type, kind: f.kind }, glass: true, hint: true } },
          { selectedFront: id, selectedLine: null });
      },

      answerOpenBay(id, answer) {
        const { map } = get();
        if (!map) return;
        const next = setOpenBayAnswer(map, id, answer);
        if (next === map) return;
        commit(next, 'open_bay', { target: [id], detail: { open_bay: answer } },
          answer === 'front' ? { tool: 'add', selectedFront: null, selectedLine: null, selectedOpenBay: null } : { selectedOpenBay: null });
      },

      setGlassInclude(on) {
        const { map, selectedFront } = get();
        if (!glassOn() || !map || !selectedFront) return;
        const next = glassInclude(map, selectedFront, on);
        if (next !== map) commit(next, 'quote', { target: [selectedFront], detail: { glass_include: on } });
      },

      setKind(k) {
        const { map, selectedFront } = get();
        if (!map || !selectedFront) return;
        const f = map.fronts.find((x) => x.id === selectedFront);
        // T-024 (flag on): the Glass kind button is the Glass toggle – only the glass marker changes (a panel stays a panel)
        if (k === 'glass' && f && glassOn() && glassToggleFor(f)) {
          const g = glassSet(map, f.id, true);
          if (g !== map) commit(g, 'type', { target: [f.id], detail: { from: { type: f.type, kind: f.kind }, glass: true } });
          return;
        }
        // T-024 (flag on, owner-eye r3): Door / Drawer / Panel on a glass front change its kind only; it stays glass
        if (f && glassOn() && isGlass(f) && (k === 'door' || k === 'drawer' || k === 'panel')) {
          const g = setGlassKind(map, f.id, k);
          if (g !== map) commit(g, 'type', { target: [f.id], detail: { from: { type: f.type, kind: f.kind }, to: k, glass: true } });
          return;
        }
        // D-96: not_quoted is dropped unless the new kind is door / drawer / panel. D-119: a part made an appliance by
        // the carpenter loses its quote mark here (an explicit action, so no moved-out note); other kinds keep it
        const changed = setFrontKind(map, selectedFront, k);
        const next = k === 'appliance' ? setFront(changed, selectedFront, { quote: undefined }) : changed;
        commit(migrateMap(next).map, 'type', { target: [selectedFront], detail: { from: { type: f?.type, kind: f?.kind }, to: k } });
      },

      startOpenings(by, signed) {
        // D-159 gate: openings are set only after the customer signed – before that nothing is guessed or editable
        if (!signed) { set({ openingsBy: null, bulkSet: null }); return; }
        set({ openingsBy: by, tool: 'select', bulkSet: null, message: null, selectedLine: null });
        const { map, selectedFront } = get();
        if (!map) return;
        const guessed = applyGuesses(map);
        if (guessed !== map) {
          const n = guessed.fronts.filter((f, i) => f.opening !== map.fronts[i]?.opening).length;
          commit(guessed, 'opening', { detail: { guessed: n } });
        }
        const now = get().map!;
        const sel = now.fronts.find((f) => f.id === selectedFront);
        if (!sel || !needsOpening(sel)) set({ selectedFront: toConfirm(now)[0] ?? null, inspect: null });
      },

      setOpening(o) {
        const { map, selectedFront, openingsBy } = get();
        if (!map || !selectedFront || !openingsBy) return;   // D-159: only on the open Openings tab, after signing
        const next = setOpening(map, selectedFront, o);
        if (next !== map) commit(next, 'opening', { target: [selectedFront], detail: { opening: o } });
      },

      setHinges(n, size) {
        const { map, selectedFront, openingsBy } = get();
        if (!map || !selectedFront || !openingsBy) return;   // D-159: only on the open Openings tab, after signing
        const next = setHinges(map, selectedFront, n, size);
        if (next !== map) commit(next, 'opening', { target: [selectedFront], detail: { hinges: n } });
      },

      setCup(index, mm, size) {
        const { map, selectedFront, openingsBy } = get();
        if (!map || !selectedFront || !openingsBy) return;   // D-159: only on the open Openings tab, after signing
        const next = setCup(map, selectedFront, index, mm, size);
        if (next !== map) commit(next, 'opening', { target: [selectedFront], detail: { cup: index, mm } });
      },

      setHandle(patch) {
        const { map, selectedFront, openingsBy } = get();
        if (!map || !selectedFront || !openingsBy) return;   // D-159: only on the open Openings tab, after signing
        const next = setHandle(map, selectedFront, patch);
        if (next !== map) commit(next, 'opening', { target: [selectedFront], detail: { handle: patch } });
      },

      sameForSimilar(mmPerPx) {
        const { map, selectedFront, openingsBy } = get();
        if (!map || !selectedFront || !openingsBy) return;   // D-159: only on the open Openings tab, after signing
        const r = sameForSimilar(map, selectedFront, mmPerPx);
        if (!r.ids.length) return;
        commit(r.map, 'opening', { target: [selectedFront, ...r.ids], detail: { same_for: r.ids } }, { bulkSet: r.ids });
      },

      handleForAll() {
        const { map, selectedFront, openingsBy } = get();
        if (!map || !selectedFront || !openingsBy) return;   // D-159: only on the open Openings tab, after signing
        const r = handleForAll(map, selectedFront);
        if (!r.ids.length) return;
        commit(r.map, 'opening', { target: r.ids, detail: { handle_for: r.ids } }, { bulkSet: r.ids });
      },

      confirmNext() {
        const { map, selectedFront, openingsBy } = get();
        if (!map || !selectedFront || !openingsBy) return;   // D-159: only on the open Openings tab, after signing
        const next = confirmOpening(map, selectedFront);
        if (next !== map) commit(next, 'opening', { target: [selectedFront], detail: { confirmed: true } });
        const now = get().map!;
        set({ selectedFront: nextToConfirm(now, selectedFront) ?? selectedFront, inspect: null });
      },

      setRowType(type) {
        const { map } = get();
        if (!map) return;
        const next = setRowType(map, type);
        if (next !== map) commit(next, 'row', { detail: { row_override: type, from: map.row_override ?? null } });
      },

      undo() {
        const { past, future, map } = get();
        if (!past.length || !map) return;
        // T-154: an older version comes back without the marks unless only the marks differ (undo of the check)
        const st = settleStep(map, past[past.length - 1]!);
        const prev = st.map;
        set({ map: prev, past: past.slice(0, -1), future: [map, ...future], lastMove: null, bulkSet: null,
          ...(st.unchecked ? { message: { code: 'info.uncheckedByEdit' } } : {}) });
        queueSave(prev, event('undo', st.plinth_behind.length ? { detail: { plinth_behind: st.plinth_behind } } : {}));
      },

      retrySave() {
        if (outbox.length && get().saveState === 'error') flush();
      },

      redo() {
        const { past, future, map } = get();
        if (!future.length || !map) return;
        // T-154: as undo – the marks come back only when the redone step changed nothing but the marks
        const st = settleStep(map, future[0]!);
        const next = st.map;
        set({ map: next, past: [...past, map], future: future.slice(1), lastMove: null,
          ...(st.unchecked ? { message: { code: 'info.uncheckedByEdit' } } : {}) });
        queueSave(next, event('redo', st.plinth_behind.length ? { detail: { plinth_behind: st.plinth_behind } } : {}));
      },
    };
  });
}

const round2 = (x: number): number => Math.round(x * 100) / 100;

/** T-154: the two maps are the same apart from the owner's and the carpenter's marks. */
export function sameButMarks(a: MapSpec, b: MapSpec): boolean {
  if (a === b) return true;
  const strip = (m: MapSpec) => { const c: MapSpec = { ...m }; delete c.owner_checked; delete c.carpenter_checked; return c; };
  return JSON.stringify(strip(a)) === JSON.stringify(strip(b));
}

/** Resolves once the store's edits reached the server (true) or the save failed (false; the edits wait in the outbox
 * and are retried). T-009d: the Drawing tab asks the engine for its codes again only after the row type is saved. */
export function whenSaved(st: EditorStore): Promise<boolean> {
  const done = (s: EditorState) => s.saveState !== 'saving';
  if (done(st.getState())) return Promise.resolve(st.getState().saveState === 'saved');
  return new Promise((res) => {
    const un = st.subscribe((s) => { if (done(s)) { un(); res(s.saveState === 'saved'); } });
  });
}

/** T-155 r2/r3: true once every edit made so far reached the engine; false when a save failed (the edit stays in the
 * store as unsaved, shown with its "not saved" message, and is retried there). Looked at one step later: called from a
 * listener of the map change, the edit's save is queued just after it. */
export async function whenLanded(st: EditorStore): Promise<boolean> {
  await Promise.resolve();
  const s0 = st.getState().saveState;
  if (s0 !== 'saving') return s0 === 'saved';
  return new Promise<boolean>((res) => {
    const un = st.subscribe((s) => { if (s.saveState !== 'saving') { un(); res(s.saveState === 'saved'); } });
  });
}

/** D-177 (T-023 r2): the kitchen counts as finished (carpenter-checked) only while the map carries the mark: an edit
 * after "finish" clears it, so the carpenter finishes again. */
export const finishedNow = (s: Pick<EditorState, 'finished' | 'map'>): boolean => s.finished && !!s.map?.carpenter_checked;
