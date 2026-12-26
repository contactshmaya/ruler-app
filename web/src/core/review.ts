// T-111 r1 (D-230, D-70): the owner's review of engine draft maps, one whole map at a time: "Map right" / "Wrong"
// (optional single tap for where) / "Fix" (normal editing, saved as the edit copy – a new file; the draft is never
// written). Answers go to the local engine server, which writes them into the kitchen's edit log with the sha256 of
// the exact draft seen (server/app.py, POST /api/v1/review/{k}); resume = the first map without an answer for its
// current draft. No DOM here: the HTTP function is injected, the editor store does the map loading and fix saving.
import { createStore } from 'zustand/vanilla';
import { ApiError, type HttpFn, type MapSource } from './api';
import type { Pt } from './schema';
import { whenSaved, type EditorStore } from './store';

export type Answer = 'right' | 'wrong' | 'fix';
export const ANSWERS: readonly Answer[] = ['right', 'wrong', 'fix'];

/** `changed`: answered before, but for an earlier draft (the engine remapped it since): shown with a note. */
export interface ReviewItem { id: string; hash: string; answer: Answer | null; where: Pt | null; at?: string | null; changed?: boolean }
/** The open review set (base null = the open folder is not a review set). `next` = the first map without an answer. */
export interface ReviewInfo { base: MapSource | null; name: string; items: ReviewItem[]; next: number }
export interface AnswerBody { answer: Answer; hash: string; where?: Pt | null; t?: string }

export interface ReviewApi {
  review(): Promise<ReviewInfo>;
  answer(k: string, body: AnswerBody): Promise<void>;
}

export function createReviewApi(http: HttpFn, root = '/api/v1'): ReviewApi {
  async function call<T>(url: string, init?: Parameters<HttpFn>[1]): Promise<T> {
    let r;
    try {
      r = await http(root + url, init);
    } catch {
      throw new ApiError('ENGINE_DOWN', 0);
    }
    const body = (await r.json().catch(() => ({}))) as { detail?: unknown };
    if (!r.ok) throw new ApiError(typeof body.detail === 'string' ? body.detail : `HTTP_${r.status}`, r.status);
    return body as T;
  }
  return {
    review: () => call<ReviewInfo>('/review'),
    answer: async (k, body) => {
      await call(`/review/${encodeURIComponent(k)}`, {
        method: 'POST', body: JSON.stringify(body), headers: { 'Content-Type': 'application/json' },
      });
    },
  };
}

/** Whether the page asks for the review screen (`?review=1`). Plain parsing: core has no URLSearchParams. */
export function reviewFrom(query: string): boolean {
  const pair = query.replace(/^\?/, '').split('&').map((x) => x.split('=')).find(([k]) => k === 'review');
  return !!pair && (pair[1] === undefined || pair[1] === '1' || pair[1] === 'true');
}

/** The first map without an answer after `after` (wrapping round to the start); items.length = every map answered. */
export function nextOpen(items: readonly ReviewItem[], after = -1): number {
  for (let i = after + 1; i < items.length; i++) if (items[i]!.answer === null) return i;
  for (let i = 0; i <= Math.min(after, items.length - 1); i++) if (items[i]!.answer === null) return i;
  return items.length;
}

export interface Tally { right: number; wrong: number; fix: number; open: number }
export function tally(items: readonly ReviewItem[]): Tally {
  const t: Tally = { right: 0, wrong: 0, fix: 0, open: 0 };
  for (const x of items) t[x.answer ?? 'open'] += 1;
  return t;
}

/** loading → look (the draft on screen) → where (after "Wrong": an optional tap) | fix (editing) → … → done.
 * stopped = the owner pressed Stop (answers are already saved); none = the open folder is not a review set. */
export type Phase = 'loading' | 'look' | 'where' | 'fix' | 'done' | 'stopped' | 'none' | 'error';

export interface ReviewState {
  phase: Phase;
  name: string;
  base: MapSource;
  items: ReviewItem[];
  index: number;
  /** "Wrong": the spot tapped on the photo (image px), null = none (it is optional). */
  mark: Pt | null;
  saving: boolean;
  message: { code: string; params?: Record<string, string | number> } | null;
}

export interface ReviewActions {
  /** Load the set from the server and open the first map without an answer (also: resume after Stop). */
  load(): Promise<void>;
  right(): Promise<void>;
  /** "Wrong": wait for an optional tap on the photo. */
  wrong(): void;
  /** A tap on the photo while "Wrong" waits for a spot (again = moves it). */
  tap(at: Pt): void;
  /** Save "Wrong" with the tapped spot, or without one. */
  saveWrong(): Promise<void>;
  cancelWhere(): void;
  /** "Fix": normal editing of this map (it starts from an earlier fix of this map, if there is one). */
  fix(): Promise<void>;
  /** Fixing done: the edits must be saved first; then the answer "fix" (the server ties it to the draft and the fix). */
  doneFix(): Promise<void>;
  /** Back from fixing without an answer (the edits made are kept in the edit copy). */
  leaveFix(): Promise<void>;
  /** Another map of the set (back / forward). */
  go(index: number): Promise<void>;
  stop(): void;
}

export type ReviewStore = ReturnType<typeof createReviewStore>;

export function createReviewStore(api: ReviewApi, editor: EditorStore, now: () => number = () => Date.now()) {
  return createStore<ReviewState & ReviewActions>()((set, get) => {
    function failed(e: unknown) {
      const code = e instanceof ApiError ? e.code : 'ERROR';
      return code === 'ENGINE_DOWN' ? { code: 'review.error.engineDown' }
        : code === 'DRAFT_CHANGED' ? { code: 'review.error.draftChanged' }
        : code === 'FIX_NOT_SAVED' ? { code: 'review.error.fixNotSaved' }
        : { code: 'review.error.save', params: { reason: code } };
    }

    /** Show map i as the engine drew it (the draft, never the edit copy). */
    async function show(i: number) {
      const { items, base } = get();
      const it = items[i];
      if (!it) { set({ phase: 'done', index: items.length, mark: null }); return; }
      set({ index: i, mark: null, phase: 'look', message: null });
      await editor.getState().open(it.id, base, false);
      const m = editor.getState();
      if (!m.map || m.kitchen !== it.id) set({ message: m.message ?? { code: 'review.error.load' } });
    }

    async function send(answer: Answer, where: Pt | null) {
      const { items, index } = get();
      const it = items[index];
      if (!it || get().saving) return;
      set({ saving: true, message: null });
      try {
        await api.answer(it.id, { answer, hash: it.hash, ...(answer === 'wrong' ? { where } : {}), t: new Date(now()).toISOString() });
      } catch (e) {
        set({ saving: false, message: failed(e) });
        return;
      }
      const next = items.map((x, i) => (i === index ? { ...x, answer, where: answer === 'wrong' ? where : null, changed: false } : x));
      set({ items: next, saving: false, mark: null });
      await show(nextOpen(next, index));
    }

    return {
      phase: 'loading',
      name: '',
      base: 'agent',
      items: [],
      index: 0,
      mark: null,
      saving: false,
      message: null,

      async load() {
        set({ phase: 'loading', message: null });
        let info: ReviewInfo;
        try {
          info = await api.review();
          await editor.getState().loadKitchens();
        } catch (e) {
          set({ phase: 'error', message: failed(e) });
          return;
        }
        if (!info.base) { set({ phase: 'none', name: info.name, items: [] }); return; }
        set({ name: info.name, base: info.base, items: info.items });
        await show(nextOpen(info.items));
      },

      right: () => send('right', null),

      wrong() {
        if (get().phase === 'look' && !get().saving) set({ phase: 'where', mark: null, message: null });
      },

      tap(at) {
        if (get().phase === 'where') set({ mark: [Math.round(at[0] * 10) / 10, Math.round(at[1] * 10) / 10] });
      },

      saveWrong: () => send('wrong', get().mark),

      cancelWhere() {
        if (get().phase === 'where') set({ phase: 'look', mark: null });
      },

      async fix() {
        const it = get().items[get().index];
        if (!it || get().phase !== 'look') return;
        set({ phase: 'fix', message: null });
        await editor.getState().open(it.id, get().base, true);
      },

      async doneFix() {
        const ed = editor.getState();
        const it = get().items[get().index];
        if (!it || get().phase !== 'fix') return;
        if (!(await whenSaved(editor))) { set({ message: { code: 'review.error.fixWaiting' } }); return; }
        const info = editor.getState().kitchens.find((k) => k.id === it.id);
        if (!ed.edits && !info?.edits.includes(get().base)) { set({ message: { code: 'review.fixNothing' } }); return; }
        await send('fix', null);                   // refused: stays in the editor with the reason shown
      },

      async leaveFix() {
        if (get().phase !== 'fix') return;
        await whenSaved(editor);
        await show(get().index);
      },

      async go(i) {
        if (get().saving || i < 0 || i >= get().items.length) return;
        await show(i);
      },

      stop() {
        set({ phase: 'stopped', mark: null, message: null });
      },
    };
  });
}
