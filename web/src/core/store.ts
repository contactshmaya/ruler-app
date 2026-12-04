// Editor state (Zustand vanilla store: no React here, the UI subscribes with zustand's hook).
import { createStore } from 'zustand/vanilla';
import type { Api, KitchenInfo, MapSource } from './api';
import { ApiError } from './api';
import { applyDrag, applySnap, type DragStart } from './drag';
import { EditClock, type EditEvent, type EditOp } from './editlog';
import { lineExtent, moveSize } from './geom';
import { addFront, deleteFront, joinFronts, setFrontKind, splitFront, type FrontKind } from './ops';
import { joinCollinear } from './rows';
import { parseMap, type Line, type MapSpec, type Pt } from './schema';

export type Tool = 'select' | 'add' | 'join';
export const SNAP_PX_DEFAULT = 10;

export interface LastMove { lines: Record<string, number>; snapped: boolean; snapAction?: string | null }

export interface EditorState {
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
  message: { code: string; params?: Record<string, string | number> } | null;
  lastMove: LastMove | null;
  edits: number;
  saveState: 'saved' | 'saving' | 'error';
}

export interface EditorActions {
  loadKitchens(): Promise<void>;
  open(k: string, base: MapSource, preferEdit?: boolean): Promise<void>;
  resetToOriginal(): Promise<void>;
  setTool(t: Tool): void;
  set(p: Partial<Pick<EditorState, 'rowMode' | 'snapOn' | 'snapPx' | 'preview' | 'previewColor'>>): void;
  selectFront(id: string | null): void;
  selectLine(name: string | null): void;
  previewDrag(d: DragStart, delta: Pt): void;
  finishDrag(d: DragStart, delta: Pt): Promise<void>;
  split(how: 'v' | 'h'): void;
  joinWith(otherId: string): void;
  add(p0: Pt, p1: Pt): void;
  remove(): void;
  setKind(k: Exclude<FrontKind, 'other'>): void;
  undo(): void;
  redo(): void;
}

export type EditorStore = ReturnType<typeof createEditorStore>;

export function createEditorStore(api: Api, now: () => number = () => Date.now()) {
  let clock = new EditClock(now());
  let saveChain: Promise<void> = Promise.resolve();

  return createStore<EditorState & EditorActions>()((set, get) => {
    function queueSave(map: MapSpec, ev: EditEvent | null) {
      const { kitchen, base } = get();
      if (!kitchen) return;
      set({ saveState: 'saving' });
      saveChain = saveChain
        .then(async () => {
          await api.saveMap(kitchen, base, map);
          if (ev) await api.log(kitchen, base, [ev]);
          const kitchens = get().kitchens.map((x) =>
            x.id === kitchen && !x.edits.includes(base) ? { ...x, edits: [...x.edits, base] } : x);
          set({ saveState: 'saved', kitchens });
        })
        .catch(() => set({ saveState: 'error', message: { code: 'error.save' } }));
    }

    function event(op: EditOp, extra: Partial<EditEvent>): EditEvent {
      const { kitchen, base } = get();
      return { ...clock.stamp(now()), k: kitchen ?? '', base, op, ...extra };
    }

    /** Every change goes through here: history, autosave, log. */
    function commit(next: MapSpec, op: EditOp, extra: Partial<EditEvent> = {}, patch: Partial<EditorState> = {}) {
      const { map, past, edits } = get();
      if (!map) return;
      set({ map: next, past: [...past, map].slice(-200), future: [], edits: edits + 1, ...patch });
      queueSave(next, event(op, extra));
    }

    function linesOf(m: MapSpec, names: string[]): Record<string, Line> {
      return Object.fromEntries(names.filter((n) => m.lines[n]).map((n) => [n, m.lines[n]!]));
    }

    return {
      kitchens: [],
      kitchen: null,
      base: 'agent',
      fromEdit: false,
      map: null,
      past: [],
      future: [],
      selectedFront: null,
      selectedLine: null,
      tool: 'select',
      rowMode: true,
      snapOn: true,
      snapPx: SNAP_PX_DEFAULT,
      preview: false,
      previewColor: '#4f7a6a',
      busy: false,
      message: null,
      lastMove: null,
      edits: 0,
      saveState: 'saved',

      async loadKitchens() {
        try {
          set({ kitchens: await api.kitchens() });
        } catch (e) {
          set({ message: { code: e instanceof ApiError && e.code === 'ENGINE_DOWN' ? 'error.engineDown' : 'error.load' } });
        }
      },

      async open(k, base, preferEdit = true) {
        set({ busy: true, message: null });
        const info = get().kitchens.find((x) => x.id === k);
        const edited = preferEdit && !!info?.edits.includes(base);
        try {
          const parsed = parseMap(await api.getMap(k, base, edited));
          if (!parsed.ok) {
            set({ busy: false, message: { code: 'error.mapInvalid', params: { n: parsed.errors.length } } });
            return;
          }
          let map = parsed.map;
          let joined = 0;
          if (base === 'best' && !edited) {
            // best maps have one line per front side: join sides that are one straight line, so a row drags as one
            const j = joinCollinear(map);
            map = j.map;
            joined = j.removed;
          }
          clock = new EditClock(now());
          set({
            kitchen: k, base, fromEdit: edited, map, past: [], future: [], edits: 0, selectedFront: null,
            selectedLine: null, lastMove: null, busy: false, tool: 'select',
            message: joined ? { code: 'info.joined', params: { n: joined } } : null,
          });
          const ev = event('open', { detail: { from_edit: edited, joined_lines: joined, fronts: map.fronts.length } });
          api.log(k, base, [ev]).catch(() => set({ saveState: 'error' }));
        } catch (e) {
          set({ busy: false, message: { code: e instanceof ApiError && e.code === 'ENGINE_DOWN' ? 'error.engineDown' : 'error.load' } });
        }
      },

      async resetToOriginal() {
        const { kitchen, base } = get();
        if (!kitchen) return;
        const prev = get().map;
        await get().open(kitchen, base, false);
        const m = get().map;
        if (m && prev) {
          set({ past: [prev] });
          queueSave(m, event('reset', {}));
        }
      },

      setTool: (tool) => set({ tool, message: null }),
      set: (p) => set(p),
      selectFront: (id) => set({ selectedFront: id, selectedLine: null }),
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
          set({ map: d.map, selectedLine: d.name });
          return;
        }
        let final = moved;
        let snapped = false;
        let snapAction: string | null | undefined;
        set({ map: moved, past: [...get().past, d.map].slice(-200), future: [], busy: get().snapOn });
        if (get().snapOn && get().kitchen) {
          try {
            const r = await api.snap(get().kitchen!, moved, d.group.snap, get().snapPx);
            const got: Record<string, Line> = {};
            for (const [n, v] of Object.entries(r.lines)) if (v.action === 'moved' && v.line) got[n] = v.line;
            snapAction = r.lines[d.name]?.action;
            final = applySnap(moved, d, got);
            snapped = Object.keys(got).length > 0;
          } catch {
            set({ message: { code: 'error.snap' } });
          }
        }
        const moved_px = sizes(final);
        set({ map: final, busy: false, selectedLine: d.name, edits: get().edits + 1, lastMove: { lines: moved_px, snapped, snapAction } });
        queueSave(final, event('drag', {
          target: names, moved_px, before, after: linesOf(final, names),
          detail: { grab_t: round2(d.t), drag_px: round2(Math.hypot(delta[0], delta[1])), snapped, snap_action: snapAction ?? null,
            row_mode: get().rowMode, hand_px: sizes(moved) },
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

      remove() {
        const { map, selectedFront } = get();
        if (!map || !selectedFront) return;
        const f = map.fronts.find((x) => x.id === selectedFront);
        commit(deleteFront(map, selectedFront), 'delete', { target: [selectedFront], detail: { front: f } }, { selectedFront: null });
      },

      setKind(k) {
        const { map, selectedFront } = get();
        if (!map || !selectedFront) return;
        const f = map.fronts.find((x) => x.id === selectedFront);
        commit(setFrontKind(map, selectedFront, k), 'type', { target: [selectedFront], detail: { from: { type: f?.type, kind: f?.kind }, to: k } });
      },

      undo() {
        const { past, future, map } = get();
        if (!past.length || !map) return;
        const prev = past[past.length - 1]!;
        set({ map: prev, past: past.slice(0, -1), future: [map, ...future], lastMove: null });
        queueSave(prev, event('undo', {}));
      },

      redo() {
        const { past, future, map } = get();
        if (!future.length || !map) return;
        const next = future[0]!;
        set({ map: next, past: [...past, map], future: future.slice(1), lastMove: null });
        queueSave(next, event('redo', {}));
      },
    };
  });
}

const round2 = (x: number): number => Math.round(x * 100) / 100;
