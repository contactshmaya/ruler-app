// T-116 (D-268 point 4): the estimate signed by hand on the printed page, then marked "signed on paper" by the carpenter.
// The paper copy unlocks exactly what a screen signature unlocks (D-90 / D-124 / D-159: measuring, openings, the
// ordering sheet's signed state, the area comparison), and the signed copy records how it was signed. Synthetic numbers
// and a synthetic name only; no DOM.
import { describe, expect, it } from 'vitest';
import {
  dayAtNoon, dayInputText, dayOf, emptyJobQuote, parseDayInput, paymentsTaxNote, emptySettings, orderSheetAsk, paperMissing, paperSnapshot, quoteChrome, quoteIsSigned,
  signedDay, signMethod, signSnapshot, simpleQuote, variance, type JobQuote, type QuoteStep, type Signed,
} from './quoteFlow';

const TEXTS = { taxLabel: 'VAT', payments: ['deposit', 'delivery', 'end'] as [string, string, string], exclusions: ['worktop'] };
const S = emptySettings(TEXTS, 'IL');
const r = simpleQuote(S, { lines: [{ label: 'Synthetic fronts', amount: 2000 }] });
if (!r.ok) throw new Error('synthetic quote');
const view = r.view;
const NOW = new Date(2026, 11, 26, 15, 30);                       // 26 Dec 2026, 15:30 on this device's clock
const NAME = 'Synthetic Customer';
const base: JobQuote = { ...emptyJobQuote(), kind: 'simple', scales: { p1: { frontId: 'D1', widthMm: 600 } }, simple: { lines: [{ label: 'Synthetic fronts', amount: 2000 }] } };

describe('T-116: signed on paper', () => {
  it('the paper copy is the screen copy (price, area, units, name) marked "paper", with its day and no strokes', () => {
    const screen = signSnapshot('simple', view, null, 2.5, NAME, [[[0, 0], [1, 1]]], NOW, 'mm');
    const paper = paperSnapshot('simple', view, null, 2.5, ` ${NAME} `, '2026-12-24', NOW, 'mm')!;
    expect(paper).not.toBeNull();
    expect(screen.method).toBe('screen');
    expect(paper.method).toBe('paper');
    expect(paper.strokes).toEqual([]);
    expect(paper.paperDay).toBe('2026-12-24');
    expect(paper.markedAt).toBe(NOW.toISOString());
    for (const k of ['name', 'kind', 'beforeTax', 'total', 'package', 'area', 'units', 'areaUnit'] as const) expect(paper[k]).toEqual(screen[k]);
    // every date shown from it is the paper's day, never the day it was marked
    expect(dayOf(new Date(paper.at))).toBe('2026-12-24');
    expect(dayOf(signedDay(paper))).toBe('2026-12-24');
    expect(dayOf(signedDay(screen))).toBe('2026-12-26');
  });

  it('the method is recorded: screen, paper, and a copy from before T-116 (no mark) counts as screen', () => {
    const old = { at: '2026-12-17T10:00:00Z', name: NAME, kind: 'simple', strokes: [[[0, 0], [1, 1]]], beforeTax: 1, total: 1, package: null, area: null } as Signed;
    expect(signMethod(old)).toBe('screen');
    expect(signMethod(signSnapshot('simple', view, null, null, NAME, [[[0, 0], [1, 1]]], NOW))).toBe('screen');
    expect(signMethod(paperSnapshot('simple', view, null, null, NAME, '2026-12-26', NOW)!)).toBe('paper');
    // it is kept in the job quote's own JSON (the device copy; no new column): a round trip keeps it
    const q: JobQuote = { ...base, signed: paperSnapshot('simple', view, null, null, NAME, '2026-12-26', NOW) };
    const back = JSON.parse(JSON.stringify(q)) as JobQuote;
    expect(back.signed).toMatchObject({ method: 'paper', paperDay: '2026-12-26', name: NAME });
  });

  it('saving needs the customer\'s name and a real day on the paper, today or earlier', () => {
    expect(paperMissing('', '2026-12-26', NOW)).toEqual(['name']);
    expect(paperMissing('   ', '', NOW)).toEqual(['name', 'date']);
    expect(paperMissing(NAME, '2026-12-27', NOW)).toEqual(['date']);          // after today
    expect(paperMissing(NAME, '2026-02-30', NOW)).toEqual(['date']);          // no such day
    expect(paperMissing(NAME, '26.12.2026', NOW)).toEqual(['date']);
    expect(paperMissing(NAME, '2026-12-26', NOW)).toEqual([]);
    expect(paperMissing(NAME, '2025-01-31', NOW)).toEqual([]);
    expect(paperSnapshot('simple', view, null, null, '', '2026-12-26', NOW)).toBeNull();
    expect(paperSnapshot('simple', view, null, null, NAME, '2026-12-27', NOW)).toBeNull();
    expect(dayAtNoon('2026-12-24')!.getHours()).toBe(12);
    expect(dayAtNoon('2026-13-01')).toBeNull();
  });

  it('paper unlocks exactly what the screen signature unlocks (measuring, openings, ordering sheet, area comparison)', () => {
    const unsigned = base;
    const screen: JobQuote = { ...base, signed: signSnapshot('simple', view, null, 2.5, NAME, [[[0, 0], [1, 1]]], NOW, 'mm') };
    const paper: JobQuote = { ...base, signed: paperSnapshot('simple', view, null, 2.5, NAME, '2026-12-24', NOW, 'mm') };
    const gate = (q: JobQuote) => {
      const steps: QuoteStep[] = ['measure', 'openings'];
      return {
        signed: quoteIsSigned(q),
        chrome: steps.map((st) => { const c = quoteChrome('simple', false, st, quoteIsSigned(q)); return { show: c.show, locked: c.locked }; }),
        measurer: quoteChrome('simple', true, 'openings', quoteIsSigned(q)).show,
        order: orderSheetAsk(q, 'p1'),
        variance: variance(S, [], q) !== null,
      };
    };
    expect(gate(unsigned).signed).toBe(false);
    expect(gate(unsigned).chrome[1]!.show).toBe('measure');                 // openings shut before any signature
    expect(gate(screen).signed).toBe(true);
    expect(gate(screen).chrome[1]).toEqual({ show: 'openings', locked: [] });
    expect(gate(paper)).toEqual(gate(screen));                              // the same unlocks, nothing more, nothing less
    expect(gate(paper)).not.toEqual(gate(unsigned));
    const ask = orderSheetAsk(paper, 'p1');
    expect(ask && ask.ok && ask.ask.final_quote_signed).toBe(true);
  });
});

describe('T-116 r2 (owner 5): the paper day field in the quote\'s country order, the same on every device', () => {
  it('Israel: 26/12/2026; US: 12/26/2026 (not the browser\'s own date picker order)', () => {
    expect(dayInputText('2026-12-26', 'IL')).toBe('26/12/2026');
    expect(dayInputText('2026-12-26', 'US')).toBe('12/26/2026');
    expect(dayInputText('2026-03-04', 'IL')).toBe('04/03/2026');
    expect(dayInputText('nonsense', 'IL')).toBe('');
  });
  it('what is typed reads back in the same order; anything else is not a day', () => {
    expect(parseDayInput('26/12/2026', 'IL')).toBe('2026-12-26');
    expect(parseDayInput('4.3.2026', 'IL')).toBe('2026-03-04');
    expect(parseDayInput(' 04-03-2026 ', 'IL')).toBe('2026-03-04');
    expect(parseDayInput('12/26/2026', 'US')).toBe('2026-12-26');
    expect(parseDayInput('3/4/2026', 'US')).toBe('2026-03-04');
    expect(parseDayInput('12/26/2026', 'IL')).toBeNull();                   // month 26
    expect(parseDayInput('26/12/2026', 'US')).toBeNull();
    expect(parseDayInput('31/02/2026', 'IL')).toBeNull();                   // no such day
    expect(parseDayInput('2026-12-26', 'IL')).toBeNull();
    expect(parseDayInput('', 'IL')).toBeNull();
    for (const c of ['IL', 'US'] as const) expect(parseDayInput(dayInputText('2026-12-26', c), c)).toBe('2026-12-26');
    // the form saves only a typed day that is real and not after today
    expect(paperMissing(NAME, parseDayInput('27/12/2026', 'IL') ?? '', NOW)).toEqual(['date']);
    expect(paperMissing(NAME, parseDayInput('26/12/2026', 'IL') ?? '', NOW)).toEqual([]);
  });
});

describe('T-116 r2 (owner 4): the payment schedule says whether the tax is in its amounts', () => {
  it('included in the total: VAT at a set rate, or prices that include it; before: rate not set; nothing: 0 % or no tax', () => {
    expect(paymentsTaxNote({ mode: 'add', ratePct: 18 }, 'IL')).toEqual({ note: 'incl', kind: 'vat' });
    expect(paymentsTaxNote({ mode: 'add', ratePct: 7.25 }, 'US')).toEqual({ note: 'incl', kind: 'sales' });
    expect(paymentsTaxNote({ mode: 'included', ratePct: 18 }, 'IL')).toEqual({ note: 'incl', kind: 'vat' });
    expect(paymentsTaxNote({ mode: 'included', ratePct: null }, 'US')).toEqual({ note: 'incl', kind: 'sales' });
    expect(paymentsTaxNote({ mode: 'add', ratePct: null }, 'US')).toEqual({ note: 'before', kind: 'sales' });
    expect(paymentsTaxNote({ mode: 'add', ratePct: null }, 'IL')).toEqual({ note: 'before', kind: 'vat' });
    expect(paymentsTaxNote({ mode: 'add', ratePct: 0 }, 'US')).toBeNull();
    expect(paymentsTaxNote({ mode: 'none', ratePct: 18 }, 'IL')).toBeNull();
  });
  it('the schedule that view.payments splits is the same total the note speaks about', () => {
    const il = simpleQuote(S, { lines: [{ label: 'Synthetic fronts', amount: 1000 }] });
    if (!il.ok) throw new Error();
    const sum = il.view.payments.reduce((a, p) => a + p.amount, 0);
    expect(Math.round(sum * 100) / 100).toBe(il.view.total);
    expect(paymentsTaxNote(il.view.tax, 'IL')?.note).toBe(il.view.tax.amount > 0 ? 'incl' : il.view.tax.ratePct === null ? 'before' : undefined);
  });
});

