// T-123 (D-276 "Adopt 4"): one question per step – Next keeps, Skip leaves the old value, Previous loses nothing.
import { describe, expect, it } from 'vitest';
import { canGoBack, canSkip, currentStep, edit, isLast, next, prev, progress, shown, skip, startFlow } from './stepFlow';
import {
  DEFAULT_COLOUR, DOOR_MODELS, freeMaterialId, JOB_COLOURS, JOB_STEPS, jobSetupStart, PRICE_STEPS, priceSetupPatch, priceSetupStart,
  readLook, setupPending, startColour,
} from './setupSteps';
import { emptySettings, type QuoteSettings } from './quoteFlow';
import { accountDeviceKeys, orphanMoves, orphanOwner } from './account';

type V = { a: string; b: number | null; c: boolean };
const STEPS = [{ id: 'a', skippable: true }, { id: 'b', skippable: true }, { id: 'c', skippable: false }] as const;
const start = () => startFlow<V>(STEPS, { a: 'old', b: 5, c: false });

describe('step flow (core/stepFlow.ts)', () => {
  it('starts on the first step with the old values; Previous is off there', () => {
    const f = start();
    expect(currentStep(f).id).toBe('a');
    expect(progress(f)).toEqual({ n: 1, of: 3 });
    expect(canGoBack(f)).toBe(false);
    expect(prev(f)).toBe(f);
    expect(shown(f, 'a')).toBe('old');
  });

  it('Next keeps the changed value and hands it to the caller to save', () => {
    const f = edit(start(), 'a', 'new');
    expect(shown(f, 'a')).toBe('new');
    expect(f.values.a).toBe('old');                  // a draft until Next
    const r = next(f);
    expect(r.kept).toEqual({ id: 'a', value: 'new' });
    expect(r.flow.values.a).toBe('new');
    expect(currentStep(r.flow).id).toBe('b');
    expect(progress(r.flow)).toEqual({ n: 2, of: 3 });
  });

  it('Next with nothing changed (or changed back) keeps nothing', () => {
    expect(next(start()).kept).toBeNull();
    expect(next(edit(start(), 'a', 'old')).kept).toBeNull();
  });

  it('Skip leaves the old default and drops what was typed', () => {
    const f = skip(edit(start(), 'a', 'typed'));
    expect(f.values.a).toBe('old');
    expect(shown(f, 'a')).toBe('old');
    expect(currentStep(f).id).toBe('b');
    const g = skip(edit(f, 'b', null));               // a blank typed then skipped: still the old 5
    expect(g.values.b).toBe(5);
  });

  it('Skip does nothing on a step that may not be left blank', () => {
    const f = skip(skip(start()));
    expect(currentStep(f).id).toBe('c');
    expect(canSkip(f)).toBe(false);
    expect(skip(f)).toBe(f);
  });

  it('Previous goes back and keeps every draft and every kept value', () => {
    let f = next(edit(start(), 'a', 'kept')).flow;
    f = edit(f, 'b', 9);
    f = prev(f);
    expect(currentStep(f).id).toBe('a');
    expect(shown(f, 'a')).toBe('kept');
    f = next(f).flow;
    expect(shown(f, 'b')).toBe(9);                    // the typed 9 is still there
    expect(f.values.b).toBe(5);                       // but not kept until Next
  });

  it('Skip after an earlier Next keeps what that Next kept (skip = no change from now)', () => {
    let f = next(edit(start(), 'a', 'kept')).flow;
    f = prev(f);
    f = skip(edit(f, 'a', 'other'));
    expect(f.values.a).toBe('kept');
  });

  it('Next (or Skip) on the last step ends the flow; nothing moves after that', () => {
    let f = skip(skip(start()));
    expect(isLast(f)).toBe(true);
    const r = next(edit(f, 'c', true));
    expect(r.flow.done).toBe(true);
    expect(r.kept).toEqual({ id: 'c', value: true });
    f = r.flow;
    expect(next(f).flow).toBe(f);
    expect(prev(f)).toBe(f);
    expect(edit(f, 'c', false)).toBe(f);
    const s = startFlow<V>([{ id: 'a', skippable: true }], { a: 'x', b: null, c: false });
    expect(skip(s).done).toBe(true);
  });

  it('only the current step can be edited', () => {
    const f = start();
    expect(edit(f, 'b', 1)).toBe(f);
  });

  it('a flow needs steps and a start value for each', () => {
    expect(() => startFlow<V>([], { a: '', b: null, c: false })).toThrow();
    expect(() => startFlow([{ id: 'z', skippable: true }], {} as Record<string, unknown>)).toThrow();
  });
});

describe('job setup steps (name, door style, colour)', () => {
  it('three skippable steps; skipping all creates a job with no name and no look', () => {
    expect(JOB_STEPS.map((s) => s.id)).toEqual(['name', 'model', 'colour']);
    let f = startFlow(JOB_STEPS, jobSetupStart());
    f = skip(skip(skip(f)));
    expect(f.done).toBe(true);
    expect(f.values).toEqual({ name: '', model: null, colour: null });
  });

  it('values chosen on the grid are kept', () => {
    let f = startFlow(JOB_STEPS, jobSetupStart());
    f = next(edit(f, 'name', 'Kitchen A')).flow;
    f = next(edit(f, 'model', 'frame')).flow;
    f = next(edit(f, 'colour', JOB_COLOURS[2]![0])).flow;
    expect(f.done).toBe(true);
    expect(f.values).toEqual({ name: 'Kitchen A', model: 'frame', colour: '#E8E4DA' });
  });

  it('a stored look is read safely: unknown style or colour = not chosen; the preview starts with the default', () => {
    expect(readLook({ model: 'groove', colour: '#2F3E4E' })).toEqual({ model: 'groove', colour: '#2F3E4E' });
    expect(readLook({ model: 'gothic', colour: '#123456' })).toEqual({ model: null, colour: null });
    expect(readLook(null)).toEqual({ model: null, colour: null });
    expect(readLook('x')).toEqual({ model: null, colour: null });
    expect(startColour(null)).toBe(DEFAULT_COLOUR);
    expect(startColour({ model: null, colour: null })).toBe(DEFAULT_COLOUR);
    expect(startColour({ model: 'flat', colour: '#B85C4A' })).toBe('#B85C4A');
    expect(DEFAULT_COLOUR).toBe('#4F7A6A');            // the preview's first colour before T-123
    expect(DOOR_MODELS).toEqual(['flat', 'frame', 'groove', 'handleless']);
  });

  it('the job look lives under the login prefix (the account delete removes it; an orphan moves in at the next login)', () => {
    expect(accountDeviceKeys(['ruler.quote.u1.look.j1', 'ruler.quote.u2.look.j1'], 'u1')).toEqual(['ruler.quote.u1.look.j1']);
    expect(orphanOwner('ruler.quote.none.look.j1')).toBeNull();
    expect(orphanMoves(['ruler.quote.none.u1.look.j1'], 'u1')).toEqual([{ from: 'ruler.quote.none.u1.look.j1', to: 'ruler.quote.u1.look.j1', name: 'look.j1' }]);
  });
});

describe('first-run pricing steps', () => {
  const TEXTS = { taxLabel: 'VAT', salesTaxLabel: 'Sales tax', payments: ['a', 'b', 'c'] as [string, string, string], exclusions: ['x'] };
  const base = (): QuoteSettings => ({ ...emptySettings(TEXTS, 'IL'), setup: 'pending' });

  it('pending only for settings made by this build; settings saved before T-123 (no mark) count as set up', () => {
    expect(setupPending(base())).toBe(true);
    const { setup: _gone, ...old } = base();
    expect(setupPending(old as QuoteSettings)).toBe(false);
    expect(setupPending({ ...base(), setup: 'done' })).toBe(false);
  });

  it('ten skippable questions (T-130: the side panel price after installation); the start values are the settings as they are', () => {
    expect(PRICE_STEPS.map((s) => s.id)).toEqual(['kind', 'method', 'material', 'handles', 'hinges', 'delivery', 'install', 'sidePanel', 'profit', 'tax']);
    expect(PRICE_STEPS.every((s) => s.skippable)).toBe(true);
    const v = priceSetupStart(base());
    expect(v).toMatchObject({ kind: 'calculated', method: null, material: { name: '', ratePerArea: 0 }, handles: null, hinges: null, sidePanel: null, profit: 0, tax: 18 });
    expect(priceSetupStart({ ...base(), sidePanelPrice: 140 }).sidePanel).toBe(140);
  });

  it('skipping every step changes nothing (each value stays the old default)', () => {
    const s = base();
    let f = startFlow(PRICE_STEPS, priceSetupStart(s));
    while (!f.done) { const r = next(f); expect(r.kept).toBeNull(); f = skip(f); }   // nothing changed: nothing to save
    expect(f.values).toEqual(priceSetupStart(s));
  });

  it('each kept step makes the same change the full form makes', () => {
    const s = base();
    expect(priceSetupPatch(s, 'kind', 'simple', 'm1')).toEqual({ defaultKind: 'simple' });
    expect(priceSetupPatch(s, 'method', 12, 'm1')).toEqual({ perFrontFee: 12 });
    expect(priceSetupPatch(s, 'handles', 30, 'm1')).toEqual({ hardware: { hingesPerDoor: null, handlePerFront: 30 } });
    expect(priceSetupPatch(s, 'hinges', null, 'm1')).toEqual({ hardware: { hingesPerDoor: null, handlePerFront: null } });
    expect(priceSetupPatch(s, 'delivery', { mode: 'percentOfMaterial', pct: 4 }, 'm1')).toEqual({ delivery: { mode: 'percentOfMaterial', pct: 4 } });
    expect(priceSetupPatch(s, 'install', { mode: 'perFront', rate: 80 }, 'm1')).toEqual({ install: { mode: 'perFront', rate: 80 } });
    expect(priceSetupPatch(s, 'sidePanel', 140, 'm1')).toEqual({ sidePanelPrice: 140 });
    expect(priceSetupPatch(s, 'sidePanel', null, 'm1')).toEqual({ sidePanelPrice: null });
    expect(priceSetupPatch(s, 'profit', 20, 'm1')).toEqual({ profitPct: 20 });
    expect(priceSetupPatch(s, 'tax', null, 'm1')).toEqual({ tax: { ...s.tax, ratePct: null } });
  });

  it('the material step fills row 1 (a new id when there is none), keeps the other rows, picks a kept material', () => {
    const s = base();
    expect(freeMaterialId(s)).toBe('m1');
    expect(priceSetupPatch(s, 'material', { name: 'Oak', ratePerArea: 500 }, freeMaterialId(s)))
      .toEqual({ materials: [{ id: 'm1', name: 'Oak', ratePerArea: 500 }], activeMaterial: 'm1' });
    const two: QuoteSettings = { ...s, materials: [{ id: 'm1', name: 'A', ratePerArea: 1 }, { id: 'm2', name: 'B', ratePerArea: 2 }], activeMaterial: 'm2' };
    expect(freeMaterialId(two)).toBe('m3');
    expect(priceSetupPatch(two, 'material', { name: 'C', ratePerArea: 3 }, 'm3'))
      .toEqual({ materials: [{ id: 'm1', name: 'C', ratePerArea: 3 }, { id: 'm2', name: 'B', ratePerArea: 2 }], activeMaterial: 'm2' });
    // a blank row 1 is dropped, as in the form; the chosen material moves to a kept one
    const one: QuoteSettings = { ...s, materials: [{ id: 'm1', name: 'A', ratePerArea: 1 }], activeMaterial: 'm1' };
    expect(priceSetupPatch(one, 'material', { name: '', ratePerArea: 0 }, 'm2')).toEqual({ materials: [], activeMaterial: '' });
  });

  it('Next on a step saves only that step: the steps before it are not saved again', () => {
    const s = base();
    let f = startFlow(PRICE_STEPS, priceSetupStart(s));
    f = skip(f);                                                    // kind: skipped
    const r = next(edit(f, 'method', 15));
    expect(r.kept).toEqual({ id: 'method', value: 15 });
    expect(priceSetupPatch(s, r.kept!.id, r.kept!.value as number, 'm1')).toEqual({ perFrontFee: 15 });
    expect(r.flow.values.kind).toBe('calculated');
  });
});
