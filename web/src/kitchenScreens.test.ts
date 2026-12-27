// T-042 P1b: (1) Vera's P1 delta note 2 – the Kitchen screen's "best photo" label gets the job's scales (rendered to
// markup from the screen's own SizeFrom part, reading the quote store as the screen does); (2) the kitchen numbers'
// look on the quote screens (T-137: the number alone, no W/B code beside it; the code only for a front not yet
// numbered); (3) app-CLAUDE §6a – the kitchen's device copies go when the login ends, like the map copies, the job
// quotes stay (D-201). The app's own singletons on a stub device store and a stub fetch. Synthetic maps only.
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { MapSpec } from './core/schema';
import { emptyKitchen, link, syncKitchen } from './core/kitchen';
import type { PhotoMap } from './core/quoteFlow';
import { kitchenCopyKeys } from './core/account';
// @ts-expect-error -- no Node types in this web project; vitest runs in Node
import { readFileSync } from 'node:fs';

const mem = new Map<string, string>();
const ls = {
  get length() { return mem.size; },
  key: (i: number) => [...mem.keys()][i] ?? null,
  getItem: (k: string) => mem.get(k) ?? null,
  setItem: (k: string, v: string) => void mem.set(k, v),
  removeItem: (k: string) => void mem.delete(k),
  clear: () => mem.clear(),
};
vi.stubGlobal('localStorage', ls);
const { default: i18next } = await import('./ui/i18n');
const { SizeFrom } = await import('./ui/shell/Kitchen');
const { FrontName, labelText } = await import('./ui/quote/common');

function mk(rects: [string, number, number, number, number][]): MapSpec {
  const lines: MapSpec['lines'] = {};
  const fronts = rects.map(([id, x0, y0, x1, y1]) => {
    lines[`${id}t`] = [[0, y0], [10, y0]]; lines[`${id}b`] = [[0, y1], [10, y1]];
    lines[`${id}l`] = [[x0, 0], [x0, 10]]; lines[`${id}r`] = [[x1, 0], [x1, 10]];
    return { id, type: 'front', kind: 'door', sides: [`${id}t`, `${id}r`, `${id}b`, `${id}l`] };
  });
  return { lines, fronts } as MapSpec;
}

describe('the Kitchen screen\'s "best photo" uses the job\'s scales (Vera P1 note 2)', () => {
  // the same door: cut by the edge in p1, whole and straight on in p2 – p2 shows it best, but only p1 has a scale
  const maps: PhotoMap[] = [
    { photo: 'p1', w: 1000, h: 800, map: mk([['A', 100, 400, 400, 750], ['B', 700, 400, 1100, 750]]) },
    { photo: 'p2', w: 1000, h: 800, map: mk([['A', 100, 400, 500, 750], ['C', 600, 400, 900, 750]]) },
  ];
  const doc = link(syncKitchen(emptyKitchen(), maps, ['p1', 'p2']), { photo: 'p1', front: 'B' }, { photo: 'p2', front: 'A' });
  const front = doc.fronts.find((f) => f.sightings.length === 2)!;
  const photoNo = new Map([['p1', 1], ['p2', 2]]);
  let scales: Record<string, { frontId: string; widthMm: number }> | undefined;
  const render = () => renderToStaticMarkup(createElement(SizeFrom, { doc, front, maps, scales, photoNo, onSave: () => {} }));
  const best = (html: string) => /data-k-size-best="([^"]+)"[^>]*>([^<]*)</.exec(html)!;

  it('with a scale only on photo 1: the label names photo 1 (the photo the quote sizes from)', async () => {
    await i18next.changeLanguage('en');
    scales = { p1: { frontId: 'A', widthMm: 600 } };
    const [, photo, text] = best(render());
    expect(photo).toBe('p1');
    expect(text).toBe(i18next.t('shell.kitchen.sizeBest', { n: 1 }));
  });

  it('with no scale anywhere: the best-shown photo, photo 2', () => {
    scales = {};
    expect(best(render())[1]).toBe('p2');
    scales = undefined;
    expect(best(render())[1]).toBe('p2');
  });

  it('wiring: the screen gives its SizeFrom the job quote\'s scales (the same ones the quote sizes with)', () => {
    const code = (readFileSync(new URL('./ui/shell/Kitchen.tsx', import.meta.url), 'utf8') as string).replace(/\r\n/g, '\n');
    expect(code).toMatch(/<SizeFrom [^>]*scales=\{st\.quote\?\.scales\}/);
    expect(code).toMatch(/const best = autoSighting\(front, maps, scales\);/);
    expect(code.match(/autoSighting\(/g)!.length).toBe(1);                   // no other "best photo" choice on the screen
  });
});

describe('the Kitchen chips: the number alone (T-137 b; before: "7Dr", owner\'s eye P1b FIX 3)', () => {
  it('no kind letters on the chip; the kind in words (the aria label); no second set of letters', async () => {
    const code = (readFileSync(new URL('./ui/shell/Kitchen.tsx', import.meta.url), 'utf8') as string);
    expect(code).toContain("<span className=\"num\">{kf?.gid}{q ? '?' : ''}</span>");
    expect(code).not.toMatch(/quote\.kindShort/);
    expect(code).toMatch(/kind: t\(`shell\.kitchen\.kind\.\$\{f\.kind\}`\)/);
    expect(code).not.toMatch(/shell\.kitchen\.letter/);
    for (const lang of ['en', 'he']) {
      await i18next.changeLanguage(lang);
      expect(i18next.exists('shell.kitchen.letter.drawer')).toBe(false);
    }
    await i18next.changeLanguage('en');
    expect(i18next.t('quote.kindShort.drawer')).toBe('Dr');
  });
});

describe('a front\'s name on the quote screens (D-211)', () => {
  const t = i18next.t.bind(i18next);
  it('T-137: the kitchen number alone – no W/B code beside it (also in Hebrew)', async () => {
    for (const lang of ['en', 'he']) {
      await i18next.changeLanguage(lang);
      const html = renderToStaticMarkup(createElement(FrontName, { l: { kind: 'door', code: 'B2', gid: 7 } }));
      expect(html).toBe('<bdi dir="ltr" class="fname" data-gid="7"><b>7</b></bdi>');
    }
    expect(labelText(t, { kind: 'door', code: 'B2', gid: 7 })).toBe('7');
    expect(labelText(t, { kind: 'plinth', code: '', gid: 9 })).toBe('9');
  });

  it('a front not numbered yet (drawn a moment ago): its code, else the fallback', () => {
    expect(renderToStaticMarkup(createElement(FrontName, { l: { kind: 'door', code: 'B2' } }))).toBe('B2');
    expect(labelText(t, { kind: 'door', code: 'B2' })).toBe('B2');
    expect(labelText(t, null, 'F3')).toBe('F3');
  });
});

describe('the kitchen\'s device copies go when the login ends (app-CLAUDE §6a, like the map copies)', () => {
  beforeEach(() => {
    mem.clear();
    vi.stubGlobal('fetch', async () => Response.json({ reason: 'NOT_FOUND' }, { status: 404 }));
  });
  afterEach(() => { vi.unstubAllGlobals(); vi.stubGlobal('localStorage', ls); });

  it('picks only kitchen copies of that login (its own, the ones tied to it, untied ones); never quotes or others', () => {
    const keys = ['ruler.quote.u1.kitchen.j1', 'ruler.quote.u1.job.j1', 'ruler.quote.u2.kitchen.j9', 'ruler.quote.none.u1.kitchen.j2',
      'ruler.quote.none.u2.kitchen.j3', 'ruler.quote.none.kitchen.j4', 'ruler.quote.u1.settings'];
    expect(kitchenCopyKeys(keys, 'u1')).toEqual(['ruler.quote.u1.kitchen.j1', 'ruler.quote.none.u1.kitchen.j2', 'ruler.quote.none.kitchen.j4']);
    expect(kitchenCopyKeys(keys, null)).toEqual(['ruler.quote.none.kitchen.j4']);
  });

  it('the logout button: synced or not, the kitchen copy goes (the map stores drop unsynced edits too); quotes stay', async () => {
    const { auth } = await import('./ui/shell/deps');
    const { signOutAndForget } = await import('./ui/quote/deps');
    await auth.verifyCode('carpenter-a@example.test', '123456');
    const u = (await auth.session())!.userId;
    mem.set(`ruler.quote.${u}.kitchen.j1`, JSON.stringify({ doc: emptyKitchen(), base: 3 }));   // an edit not synced yet
    mem.set(`ruler.quote.${u}.job.j1`, '{"scales":{}}');
    mem.set('ruler.quote.other-user.kitchen.j7', '{}');
    expect(await signOutAndForget()).toBe(true);
    expect(mem.has(`ruler.quote.${u}.kitchen.j1`)).toBe(false);
    expect(mem.get(`ruler.quote.${u}.job.j1`)).toBe('{"scales":{}}');          // D-201: the job quote stays whole
    expect(mem.has('ruler.quote.other-user.kitchen.j7')).toBe(true);           // another login's copy is not touched
  });

  it('a login that ended from outside (expiry, refusal): the shell\'s no-session effect removes the last login\'s copies', async () => {
    const { forgetOpenQuoteHere } = await import('./ui/quote/deps');
    mem.set('ruler.lastLogin', 'u5');
    mem.set('ruler.quote.u5.kitchen.j1', '{}');
    mem.set('ruler.quote.u5.job.j1', '{}');
    forgetOpenQuoteHere();
    expect([...mem.keys()].sort()).toEqual(['ruler.lastLogin', 'ruler.quote.u5.job.j1']);
  });
});

describe('T-044 one photo number on every screen (Vera, P1b: the PDF said "Photo 2", the Drawing "Photo 1")', () => {
  const read = (f: string) => (readFileSync(new URL(f, import.meta.url), 'utf8') as string).replace(/\r\n/g, '\n');
  it('the quote\'s photo tabs, the drawing heading and the measuring groups number a photo by the job\'s photo list', () => {
    for (const f of ['Scale', 'Openings', 'Elevation', 'Measure']) {
      const code = read(`./ui/quote/${f}.tsx`);
      expect(code, f).toMatch(/t\('shell\.photo', \{ n: photoNo\.get\((m|pm)\.photo\) \?\? 0 \}\)/);
      expect(code, f).not.toMatch(/'shell\.photo', \{ n: p?i \+ 1 \}/);           // never the place among the mapped photos
    }
    expect(read('./ui/quote/Elevation.tsx')).toMatch(/const n = pm \? photoNo\.get\(pm\.photo\) \?\? 0 : 0;/);
    expect(read('./ui/quote/Elevation.tsx')).not.toMatch(/maps\.indexOf\(pm\)/);
    // the numbers come from the job's photo list (every photo, in its order), the same list the Kitchen screen numbers
    expect(read('./ui/quote/common.tsx')).toMatch(/photoNumbers\(mine \? st\.photos\.map\(\(x\) => x\.photo_id\) : \[\]\)/);
    expect(read('./ui/shell/Kitchen.tsx')).toMatch(/photoNumbers\(photos\.map\(\(p\) => p\.photo_id\)\)/);
  });
});

describe('T-044 tappable chips are full touch targets (app CLAUDE 6a: >= 44 px)', () => {
  const read = (f: string) => (readFileSync(new URL(f, import.meta.url), 'utf8') as string).replace(/\r\n/g, '\n');
  it('the tap size sits in the shared chip style, after the base chip (load order can no longer shrink it to 28 px)', () => {
    const shell = read('./ui/shell/shell.css');
    const base = shell.indexOf('.shell .chip {'), tap = shell.indexOf('.shell .chip-tap {');
    expect(base).toBeGreaterThan(-1);
    expect(tap).toBeGreaterThan(base);
    expect(shell.slice(tap, shell.indexOf('}', tap))).toMatch(/min-height: var\(--t-min\)/);
    expect(shell).toMatch(/--t-min: 44px/);
    // no second chip-tap size anywhere (the T-043 one-off for "Mark a tile" is gone)
    expect(read('./ui/quote/quote.css')).not.toMatch(/\.chip-tap/);
  });
  it('FIX a: the shell\'s segmented style is scoped to the preview toggle, so it never overrides the quote\'s .seg / .seg-dark', () => {
    const shell = read('./ui/shell/shell.css');
    expect(shell).not.toMatch(/^\.shell \.seg(?!\.seg-tag|-tag)[ {]/m);                 // no rule for every .seg
    expect(shell).toMatch(/\.shell \.seg\.seg-tag \{/);
    expect(read('./ui/shell/Preview.tsx')).toMatch(/className="seg seg-tag"/);
  });
  it('every photo tab and material chip on the quote screens is a chip-tap', () => {
    for (const f of ['Scale', 'Openings', 'Elevation', 'Price']) {
      const code = read(`./ui/quote/${f}.tsx`);
      const chips = [...code.matchAll(/role="(tab|radio)"[^>]*className=\{`chip([^$`]*)/g)];
      expect(chips.length, f).toBeGreaterThan(0);
      for (const c of chips) expect(c[2], f).toMatch(/^ chip-tap/);
    }
  });
});

