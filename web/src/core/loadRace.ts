// T-155: one guard for "load, then apply" in the stores (no DOM). Two loads of the same thing can overlap (two screens
// open the same job, a quick switch back and forth) and an edit can land while a load runs. Only the newest load may
// apply its answer, and an edit made while it ran is newer than what it read: it stays. (T-153 fixed this for the
// quote in core/quoteStore; T-155 uses the same guard for the maps, the settings and the editor's map.)

export interface LoadTicket<K> {
  /** No newer load started (and no drop) since this one. */
  latest(): boolean;
  /** An edit was made since this load started, or its save is still on its way (of `key`, or of anything when no key is
   * given): the load read a copy older than what is on screen. */
  edited(key?: K): boolean;
}

export interface LoadRace<K> {
  /** A load starts: its ticket says, when the answer comes, whether it may still apply it. */
  start(): LoadTicket<K>;
  /** An edit was made (of `key`, when the edits are kept per item). */
  edit(key?: K): void;
  /** An edit whose save is on its way: until it lands (or fails), every load counts it as edited – one that started
   * before the save landed may have read the older copy. Returns the save itself. T-155 r3: a save that answers
   * `false` did not land (the edit is unsaved, its store retries): the edit stays kept by every load until a newer edit
   * of the same item or `forget` – the engine's older copy never replaces it. */
  saving<T>(save: Promise<T>, key?: K): Promise<T>;
  /** Whatever is loading now must apply nothing (logout, the job was deleted). */
  drop(): void;
  /** T-155 r3: logout / the job left: as `drop`, and no save still on its way or unsaved edit of before holds back a
   * later load (nothing of one session reaches the next). */
  forget(): void;
}

export function loadRace<K = string>(): LoadRace<K> {
  let loads = 0;
  let edits = 0;
  let gen = 0;                                       // bumped by forget: older saves change nothing any more
  const lastEdit = new Map<K, number>();   // item → the edit count when it was last edited
  const open = new Map<K | undefined, number>();   // saves on their way, per item (undefined = all of them)
  const unsaved = new Set<K>();                      // r3: items whose last edit's save did not land
  const bump = (key: K | undefined, by: number) => {
    for (const k of key === undefined ? [undefined] : [key, undefined]) open.set(k, (open.get(k) ?? 0) + by);
  };
  const edit = (key?: K) => {
    edits += 1;
    if (key !== undefined) { lastEdit.set(key, edits); unsaved.delete(key); }
  };
  return {
    start() {
      const n = ++loads;
      const e0 = edits;
      return {
        latest: () => n === loads,
        edited: (key) => (open.get(key) ?? 0) > 0 || (key !== undefined && unsaved.has(key))
          || (key === undefined ? edits !== e0 : (lastEdit.get(key) ?? 0) > e0),
      };
    },
    edit,
    saving(save, key) {
      edit(key);
      bump(key, 1);
      const g = gen;
      const mine = edits;   // this edit's number: a newer edit of the item decides for it
      // landed or failed: an edit again, so a load that started while it ran still keeps what is on screen
      const done = (v?: unknown) => {
        if (g !== gen) return;                         // forgotten meanwhile (logout): nothing of it stays
        bump(key, -1);
        const newest = key === undefined || lastEdit.get(key) === mine;
        edit(key);
        if (v === false && key !== undefined && newest) unsaved.add(key);   // r3: not landed – keep the edit
      };
      return save.then((v) => { done(v); return v; }, (e: unknown) => { done(); throw e; });
    },
    drop() { loads += 1; },
    forget() {
      loads += 1;
      gen += 1;
      open.clear();
      unsaved.clear();
    },
  };
}
