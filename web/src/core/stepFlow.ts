// T-123 (D-276, design note 2026-12-26 "Adopt 4"): one question per step, with Previous / Next / Skip. Pure logic, no DOM.
// Each step holds one value. What the carpenter changes on a step is a draft until Next keeps it (the caller saves
// the kept value at once); Skip drops the step's draft and moves on, so the value stays what it was before (the old
// default, or what an earlier Next kept). Previous keeps every draft, so going back never loses what was typed.
// A step that may not be left blank has `skippable: false`: Skip does nothing there.

export interface StepDef<K extends string = string> { id: K; skippable: boolean }

export interface Flow<V extends Record<string, unknown>> {
  steps: readonly StepDef<Extract<keyof V, string>>[];
  at: number;                  // the step shown (0-based)
  values: V;                   // the kept values (start: the old defaults)
  drafts: Partial<V>;          // changed on screen, not kept yet
  done: boolean;               // Next or Skip on the last step
}

/** What Next kept: the step and its value, for the caller to save. null = nothing changed on that step. */
export type Kept<V extends Record<string, unknown>> = { [K in keyof V]: { id: K; value: V[K] } }[keyof V] | null;

export function startFlow<V extends Record<string, unknown>>(steps: readonly StepDef<Extract<keyof V, string>>[], values: V, at = 0): Flow<V> {
  if (!steps.length) throw new Error('a flow needs at least one step');
  for (const s of steps) if (!(s.id in values)) throw new Error(`no start value for step ${s.id}`);
  return { steps, at: Math.min(Math.max(0, at), steps.length - 1), values, drafts: {}, done: false };
}

export const currentStep = <V extends Record<string, unknown>>(f: Flow<V>) => f.steps[f.at]!;

/** The value a step shows: its draft if changed on screen, else the kept value. */
export function shown<V extends Record<string, unknown>, K extends keyof V>(f: Flow<V>, id: K): V[K] {
  return (id in f.drafts ? f.drafts[id] : f.values[id]) as V[K];
}

/** The carpenter changed the current step's value on screen (a draft, not kept yet). */
export function edit<V extends Record<string, unknown>, K extends keyof V>(f: Flow<V>, id: K, value: V[K]): Flow<V> {
  if (f.done || (currentStep(f).id as keyof V) !== id) return f;
  return { ...f, drafts: { ...f.drafts, [id]: value } };
}

const advance = <V extends Record<string, unknown>>(f: Flow<V>): Flow<V> =>
  (f.at >= f.steps.length - 1 ? { ...f, done: true } : { ...f, at: f.at + 1 });

/** Next: the step's draft is kept (returned for the caller to save) and the next step shows. */
export function next<V extends Record<string, unknown>>(f: Flow<V>): { flow: Flow<V>; kept: Kept<V> } {
  if (f.done) return { flow: f, kept: null };
  const id = currentStep(f).id as keyof V;
  if (!(id in f.drafts)) return { flow: advance(f), kept: null };
  const value = f.drafts[id] as V[keyof V];
  const drafts = { ...f.drafts };
  delete drafts[id];
  const same = Object.is(value, f.values[id]) || JSON.stringify(value) === JSON.stringify(f.values[id]);
  return { flow: advance({ ...f, values: { ...f.values, [id]: value }, drafts }), kept: same ? null : ({ id, value } as Kept<V>) };
}

export const canSkip = <V extends Record<string, unknown>>(f: Flow<V>) => !f.done && currentStep(f).skippable;

/** Skip: the step's draft is dropped, its value stays as it was, and the next step shows. */
export function skip<V extends Record<string, unknown>>(f: Flow<V>): Flow<V> {
  if (!canSkip(f)) return f;
  const id = currentStep(f).id as keyof V;
  const drafts = { ...f.drafts };
  delete drafts[id];
  return advance({ ...f, drafts });
}

export const canGoBack = <V extends Record<string, unknown>>(f: Flow<V>) => !f.done && f.at > 0;

/** Previous: one step back; drafts stay (nothing typed is lost, nothing is kept either). */
export function prev<V extends Record<string, unknown>>(f: Flow<V>): Flow<V> {
  return canGoBack(f) ? { ...f, at: f.at - 1 } : f;
}

export const isLast = <V extends Record<string, unknown>>(f: Flow<V>) => f.at === f.steps.length - 1;

/** "Step 2 of 7" (1-based). */
export const progress = <V extends Record<string, unknown>>(f: Flow<V>) => ({ n: f.at + 1, of: f.steps.length });
