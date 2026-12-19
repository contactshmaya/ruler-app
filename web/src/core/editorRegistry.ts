// One editor store per photo for the Quote's tabs (T-009d round 2, Vera): the Openings tab and the Drawing tab's
// W / B switch read and write the same store, so neither saves an old copy of the map over the other's edits. Before a
// tab uses it, the store is refreshed from the engine once its own edits are saved (the map editor may have changed
// the map meanwhile) – unless the engine still has the version the store knows, so undo survives a tab change. No DOM: the ui gives `make` (the cloud editor api + store).
import { whenSaved, type EditorStore } from './store';

export interface EditorRegistry {
  /** The photo's store with the engine's current map: made and opened the first time; later its pending edits are
   * saved first, then the map is read again. When the map can't be loaded the store has no map (its message says
   * why) and is not kept, so the next open tries again. */
  open(photo: string): Promise<EditorStore>;
  /** Logout: every store is dropped (no map of this login stays in memory). */
  clear(): void;
  /** T-025: a deleted photo's store is dropped (its map leaves memory). */
  drop(photo: string): void;
}

/** isCurrent (optional): true when the engine's map is still the version this store last loaded or saved – then the
 * store is not read again and its undo history stays (T-009d r3: a W / B tap can be undone after a tab change). */
export function createEditorRegistry(make: (photo: string) => EditorStore,
  isCurrent?: (photo: string, st: EditorStore) => Promise<boolean>): EditorRegistry {
  const stores = new Map<string, { st: EditorStore; loaded: Promise<void>; opened: boolean }>();
  const chains = new Map<string, Promise<unknown>>();   // one open at a time per photo
  return {
    open(photo) {
      const run = async (): Promise<EditorStore> => {
        let e = stores.get(photo);
        if (!e) {
          const st = make(photo);
          e = { st, loaded: st.getState().loadKitchens(), opened: false };
          stores.set(photo, e);
        }
        await e.loaded;
        await whenSaved(e.st);                       // never read over edits still on their way to the engine
        if (e.st.getState().unsaved > 0) return e.st;   // a failed save stays (retried): keep its map, never read over it
        if (e.opened && e.st.getState().map && isCurrent && await isCurrent(photo, e.st).catch(() => false)) return e.st;
        await e.st.getState().open(photo, 'agent');
        if (!e.st.getState().map) stores.delete(photo); else e.opened = true;
        return e.st;
      };
      const next = (chains.get(photo) ?? Promise.resolve()).then(run, run);
      chains.set(photo, next.catch(() => undefined));
      return next;
    },
    clear() { stores.clear(); chains.clear(); },
    drop(photo) { stores.delete(photo); chains.delete(photo); },
  };
}
