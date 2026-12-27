// D-96 three not-quoted classes, D-97 editor versions, D-101 feedback without a kitchen. Synthetic maps only.
import { describe, expect, it } from 'vitest';
import en from '../../messages/en.json';
import he from '../../messages/he.json';
import type { Api } from './api';
import { classChoices, migrateMap, NOT_QUOTED_REASONS, notQuotedClass, paintsFront, quoteChoice, quoteClass, setQuoteClass } from './classes';
import { editionFrom, featuresOf, messageFor } from './edition';
import { inQuote, partsToCheck } from './quote';
import { parseMap, type Front, type MapSpec } from './schema';
import { createEditorStore } from './store';

const SIDES: Front['sides'] = ['T', 'R', 'B', 'L'];
const LINES: MapSpec['lines'] = { T: [[0, 0], [100, 0]], R: [[100, 0], [100, 100]], B: [[0, 100], [100, 100]], L: [[0, 0], [0, 100]] };
const door = (id: string, extra: Partial<Front> = {}): Front => ({ id, type: 'front', kind: 'door', sides: SIDES, ...extra });

describe('D-96 classes', () => {
  it('class, painting and quoting of each kind of front', () => {
    expect(quoteClass(door('A'))).toBe('quoted');
    expect(quoteClass(door('A', { quote: false, not_quoted: 'paint_only' }))).toBe('paintOnly');
    expect(quoteClass(door('A', { quote: false, not_quoted: 'not_replaced' }))).toBe('notReplaced');
    expect(quoteClass(door('A', { quote: false }))).toBe('notReplaced');                       // old map, unmigrated
    expect(quoteClass({ id: 'F', type: 'appliance', kind: 'appliance', sides: SIDES })).toBe('notFront');
    // D-119: an appliance / other part with an (unmigrated) quote:true mark is still neither quoted nor painted
    const marked: Front = { id: 'F', type: 'appliance', kind: 'appliance', sides: SIDES, quote: true };
    const frame: Front = { id: 'X', type: 'frame', sides: SIDES, quote: true };
    expect([quoteClass(marked), quoteClass(frame)]).toEqual(['notFront', 'notFront']);   // D-119: never quoted
    expect([inQuote(marked), inQuote(frame)]).toEqual([false, false]);
    expect([paintsFront(marked), paintsFront(frame)]).toEqual([false, false]);
    expect(paintsFront(door('A'))).toBe(true);
    expect(paintsFront(door('A', { quote: false, not_quoted: 'paint_only' }))).toBe(true);
    expect(paintsFront(door('A', { quote: false, not_quoted: 'not_replaced' }))).toBe(false);
    expect(paintsFront(door('A', { quote: false }))).toBe(false);
    expect(paintsFront({ id: 'G', type: 'glass', kind: 'door', sides: SIDES, not_quoted: 'paint_only' })).toBe(false);
    expect(inQuote(door('A', { quote: false, not_quoted: 'paint_only' }))).toBe(false);
    expect(classChoices(door('A'))).toEqual(['quoted', 'paintOnly', 'notReplaced', 'notFront']);
    expect(classChoices({ id: 'P', type: 'plinth', kind: 'plinth', sides: SIDES })).toEqual([]);
  });

  it('setQuoteClass sets and clears the marks', () => {
    const m: MapSpec = { lines: LINES, fronts: [door('A')] };
    const p = setQuoteClass(m, 'A', 'paintOnly');
    expect(p.fronts[0]).toMatchObject({ quote: false, not_quoted: 'paint_only' });
    expect(setQuoteClass(p, 'A', 'notReplaced').fronts[0]).toMatchObject({ quote: false, not_quoted: 'not_replaced' });
    const back = setQuoteClass(p, 'A', 'quoted').fronts[0]!;
    expect('quote' in back || 'not_quoted' in back).toBe(false);
    expect(parseMap(p).ok).toBe(true);
    expect(parseMap({ lines: LINES, fronts: [door('A', { not_quoted: 'maybe' as never })] }).ok).toBe(false);
  });

  it('T-131 part 1: in quote / not in quote / not a front, and the two reasons out of the quote', () => {
    expect(['quoted', 'paintOnly', 'notReplaced', 'notFront'].map((c) => quoteChoice(c as never)))
      .toEqual(['quoted', 'notQuoted', 'notQuoted', 'notFront']);
    expect(NOT_QUOTED_REASONS).toEqual(['notReplaced', 'paintOnly']);            // "not our work" first: the default
    expect(notQuotedClass('quoted')).toBe('notReplaced');                       // not in quote = not painted (old look)
    expect(notQuotedClass(null)).toBe('notReplaced');
    expect(notQuotedClass('paintOnly')).toBe('paintOnly');                      // a reason already set is kept
    expect(notQuotedClass('notReplaced')).toBe('notReplaced');
    // old maps: plain quote false keeps today's look (not ours: not painted)
    expect(quoteClass(door('A', { quote: false }))).toBe('notReplaced');
    expect(paintsFront(door('A', { quote: false }))).toBe(false);
    for (const [k, v] of [['notReplaced', 'not_replaced'], ['paintOnly', 'paint_only']] as const) {
      const m = setQuoteClass({ lines: LINES, fronts: [door('A'), { id: 'P', type: 'panel', kind: 'panel', sides: SIDES }] }, 'P', k);
      expect(m.fronts[1]).toMatchObject({ quote: false, not_quoted: v });
      expect(paintsFront(m.fronts[1]!)).toBe(k === 'paintOnly');
      expect(parseMap(m).ok).toBe(true);
    }
    for (const lang of [en, he] as Record<string, any>[]) {
      for (const k of ['notQuoted', 'why', 'hintNotReplaced', 'hintPaintOnly']) expect(lang.quoteClass[k]).toBeTruthy();
      for (const r of NOT_QUOTED_REASONS) expect(lang.quoteClass.reason[r]).toBeTruthy();
      expect(lang.quote.paintedNotPriced).toContain('{{n}}');
      expect(lang.quote.paintedNotPriced_one).toBeTruthy();
      expect(lang.quoteClass.hintPaintOnly).not.toMatch(/measure on site|למדידה באתר/);   // r2: no such quote line any more
    }
  });

  it('a paint-only front is not listed to check (it is not quoted)', () => {
    const m: MapSpec = { lines: LINES, fronts: [door('A', { quote: false, not_quoted: 'paint_only', behind: ['X'] })], no_plinth: true };
    expect(partsToCheck(m, null)).toEqual([]);
  });

  it('migration of a map saved before D-96 (idempotent; same as server migrate_map)', () => {
    const old: MapSpec = {
      lines: LINES,
      fronts: [
        door('OLD', { quote: false }), door('IN'), door('STALE', { quote: true, not_quoted: 'paint_only' }),
        { id: 'FR', type: 'appliance', kind: 'appliance', sides: SIDES, quote: true },
        { id: 'PL', type: 'plinth', kind: 'plinth', sides: SIDES, quote: false },
        { id: 'XF', type: 'frame', sides: SIDES, quote: true },
      ],
    };
    const r = migrateMap(old);
    expect(r.changed.sort()).toEqual(['FR', 'OLD', 'STALE', 'XF']);
    const f = Object.fromEntries(r.map.fronts.map((x) => [x.id, x]));
    expect(f.OLD!.not_quoted).toBe('not_replaced');
    expect(f.STALE!.not_quoted).toBeUndefined();
    // D-119: an appliance / other part loses quote:true, and the map keeps a note of it (not silent)
    expect('quote' in f.FR! || 'quote' in f.XF!).toBe(false);
    expect(r.map.quote_moved_out).toEqual(['FR', 'XF']);
    expect(old.fronts[3]!.quote).toBe(true);                      // the input map is not changed
    // every other quote mark survives the migration
    expect(r.map.fronts.filter((x) => !['FR', 'XF'].includes(x.id)).map((x) => x.quote))
      .toEqual(old.fronts.filter((x) => !['FR', 'XF'].includes(x.id)).map((x) => x.quote));
    expect(f.PL).toBe(old.fronts[4]);                             // untouched fronts keep their object
    expect(f.IN).toBe(old.fronts[1]);
    // nothing painted or quoted differently after the migration
    expect(r.map.fronts.map(paintsFront)).toEqual(old.fronts.map(paintsFront));
    expect(r.map.fronts.map(quoteClass)).toEqual(old.fronts.map(quoteClass));
    const again = migrateMap(r.map);
    expect(again.changed).toEqual([]);
    expect(again.map).toBe(r.map);
  });

  it('D-119: a new moved-out part joins the note once; quote:false on an appliance is kept; same as the server', () => {
    const m: MapSpec = {
      lines: LINES, quote_moved_out: ['FR'],
      fronts: [
        { id: 'FR', type: 'appliance', kind: 'appliance', sides: SIDES, quote: true },
        { id: 'OV', type: 'appliance', kind: 'appliance', sides: SIDES, quote: false },
        { id: 'RC', type: 'recess', sides: SIDES, quote: true },
        { id: 'G', type: 'glass', kind: 'door', sides: SIDES, quote: true },        // glass may still be replaced
      ],
    };
    const r = migrateMap(m);
    expect(r.changed).toEqual(['FR', 'RC']);
    expect(r.map.quote_moved_out).toEqual(['FR', 'RC']);
    expect(r.map.fronts.map((x) => x.quote)).toEqual([undefined, false, undefined, true]);
    expect(r.map.fronts.map(quoteClass)).toEqual(['notFront', 'notFront', 'notFront', 'quoted']);
  });
});

function fakeApi(map: MapSpec) {
  const saved: MapSpec[] = [];
  const notes: object[] = [];
  const api = {
    kitchens: async () => [{ id: 'k1', maps: ['agent', 'hand'], edits: [] }],
    photoUrl: () => '',
    getMap: async () => structuredClone(map),
    saveMap: async (_k: string, _b: string, m: MapSpec) => { saved.push(m); },
    log: async () => {},
    feedback: async (n: object) => { notes.push(n); },
    history: async () => [],
    getSet: async () => ({ path: 'C:/a', name: 'a', kitchens: 1, recent: [] }),
  } as unknown as Api;
  return { api, saved, notes };
}

describe('store: classes, migration on open, precise default per version', () => {
  it('an old map opens migrated; setClass is one logged edit; notFront makes an appliance', async () => {
    const { api, saved } = fakeApi({ lines: LINES, fronts: [door('A', { quote: false }), door('B')] });
    const s = createEditorStore(api, () => 0);
    await s.getState().loadKitchens();
    await s.getState().open('k1', 'agent');
    expect(s.getState().map!.fronts[0]!.not_quoted).toBe('not_replaced');
    s.getState().selectFront('B');
    s.getState().setClass('paintOnly');
    expect(quoteClass(s.getState().map!.fronts[1]!)).toBe('paintOnly');
    s.getState().setQuote(true);                                  // the old switch still works and clears the reason
    expect(s.getState().map!.fronts[1]!.not_quoted).toBeUndefined();
    s.getState().setQuote(false);
    expect(quoteClass(s.getState().map!.fronts[1]!)).toBe('notReplaced');
    s.getState().setClass('paintOnly');
    s.getState().setClass('notFront');
    const b = s.getState().map!.fronts[1]!;
    expect(b.type).toBe('appliance');
    expect(b.quote).toBeUndefined();                              // "Not a front" clears every quote mark
    expect(b.not_quoted).toBeUndefined();
    expect(quoteClass(b)).toBe('notFront');
    await new Promise((r) => setTimeout(r, 0));
    expect(saved.length).toBe(5);
  });

  it('"Not a front" on a door explicitly marked quote:true gives an appliance that is neither quoted nor painted', async () => {
    const { api } = fakeApi({ lines: LINES, fronts: [door('A', { quote: true }), door('B', { quote: false, not_quoted: 'paint_only' })] });
    const s = createEditorStore(api, () => 0);
    await s.getState().loadKitchens();
    await s.getState().open('k1', 'agent');
    for (const id of ['A', 'B']) {
      s.getState().selectFront(id);
      s.getState().setClass('notFront');
      const f = s.getState().map!.fronts.find((x) => x.id === id)!;
      expect(f.type).toBe('appliance');
      expect('quote' in f || 'not_quoted' in f).toBe(false);
      expect([quoteClass(f), inQuote(f), paintsFront(f)]).toEqual(['notFront', false, false]);
    }
    s.getState().undo();                                          // one undo step each
    expect(s.getState().map!.fronts[1]!.not_quoted).toBe('paint_only');
  });

  it('D-119/D-139: opening an old map records the moved-out parts in the data note (no banner, no dismiss); no quote switch for them', async () => {
    const { api, saved } = fakeApi({ lines: LINES, fronts: [door('A'), { id: 'F', type: 'appliance', kind: 'appliance', sides: SIDES, quote: true }] });
    const s = createEditorStore(api, () => 0);
    await s.getState().loadKitchens();
    await s.getState().open('k1', 'agent');
    expect(s.getState().map!.quote_moved_out).toEqual(['F']);
    expect('quote' in s.getState().map!.fronts[1]!).toBe(false);
    s.getState().selectFront('F');
    const before = s.getState().map;
    s.getState().setQuote(true);                                  // no switch for an appliance: nothing happens
    expect(s.getState().map).toBe(before);
    expect('dismissMovedOut' in s.getState()).toBe(false);       // D-139: no "Got it" action
    await new Promise((r) => setTimeout(r, 0));
    expect(saved.length).toBe(0);                                 // opening alone writes nothing
    expect(s.getState().map!.quote_moved_out).toEqual(['F']);    // the data note stays
  });

  it('D-119: making a quoted door an appliance clears its mark without a moved-out note', async () => {
    const { api } = fakeApi({ lines: LINES, fronts: [door('A', { quote: true })] });
    const s = createEditorStore(api, () => 0);
    await s.getState().loadKitchens();
    await s.getState().open('k1', 'agent');
    s.getState().selectFront('A');
    s.getState().setKind('appliance');
    const m = s.getState().map!;
    expect('quote' in m.fronts[0]!).toBe(false);
    expect(m.quote_moved_out).toBeUndefined();
    s.getState().setKind('door');
    expect(inQuote(s.getState().map!.fronts[0]!)).toBe(true);
  });

  it('precise mapping default comes from the editor version', async () => {
    const { api } = fakeApi({ lines: LINES, fronts: [door('A')] });
    const internal = createEditorStore(api, () => 0, { preciseFor: featuresOf('internal').preciseFor });
    await internal.getState().loadKitchens();
    await internal.getState().open('k1', 'hand');
    expect(internal.getState().precise).toBe(true);
    const carpenter = createEditorStore(api, () => 0, { preciseFor: featuresOf('carpenter').preciseFor });
    await carpenter.getState().loadKitchens();
    await carpenter.getState().open('k1', 'hand');
    expect(carpenter.getState().precise).toBe(false);
    expect(carpenter.getState().edgeOnly).toBe(false);
  });
});

describe('D-97 editor versions', () => {
  it('URL flag, default and the options each version shows', () => {
    expect(editionFrom('')).toBe('internal');
    expect(editionFrom('?edition=carpenter')).toBe('carpenter');
    expect(editionFrom('?x=1&edition=internal', 'carpenter')).toBe('internal');
    expect(editionFrom('?edition=boss', 'carpenter')).toBe('carpenter');
    expect(editionFrom('?edition=%E0%A4%A', 'carpenter')).toBe('carpenter');      // malformed: ignored
    const c = featuresOf('carpenter');
    expect([c.mapSource, c.folders, c.ownerCheck, c.agentAppliances, c.serverDetails, c.straighten]).toEqual([false, false, false, false, false, false]);
    const i = featuresOf('internal');
    expect([i.mapSource, i.folders, i.ownerCheck, i.agentAppliances, i.serverDetails, i.straighten]).toEqual([true, true, true, true, true, true]);
  });

  it('carpenter messages never name the local server, and exist in both languages', () => {
    for (const code of ['error.engineDown', 'error.save', 'error.feedback']) {
      expect(messageFor(code, 'internal')).toBe(code);
      const k = messageFor(code, 'carpenter');
      expect(k).not.toBe(code);
      for (const m of [en, he]) {
        const text = k.split('.').reduce<unknown>((o, p) => (o as Record<string, unknown>)?.[p], m);
        expect(typeof text).toBe('string');
        expect(text as string).not.toMatch(/start-editor|local|מקומי/i);
      }
    }
    expect(messageFor('info.finished', 'carpenter')).toBe('info.finished');
  });
});
