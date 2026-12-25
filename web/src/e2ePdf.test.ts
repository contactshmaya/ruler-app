// T-103: e2e/pdf.ts (the reader behind the carpenter e2e's PDF check) must read a string that Chromium splits over
// several text objects on one line – the Linux cloud trial's two misses: "$" and "2,080.00" from different fonts (en),
// and the Hebrew title's words, spaces and "–" from different fonts (he; reproduced on Windows by forcing that fallback
// with a unicode-range font, see the T-103 card). It must still miss a string that is really absent or different.
// Synthetic PDFs built here, shaped like Skia's (Type0 2-byte + simple 1-byte fonts with ToUnicode, flipped page
// matrix, one BT … ET per font run); no real document.
import { describe, expect, it } from 'vitest';
import he from '../messages/he.json';
import en from '../messages/en.json';

// imported by URL so the web tsc (no Node types) does not compile the Node-side e2e file; vitest runs it in Node
type Obj = { text: string; x: number; y: number; size: number };
type PdfMod = {
  readPdf: (b: unknown) => { text: string; pages: { text: string; objects: Obj[] }[] };
  pdfHas: (pdf: { text: string }, s: string) => boolean;
  joinLines: (o: Obj[]) => string;
};
const mod = (await import(/* @vite-ignore */ new URL('../e2e/pdf.ts', import.meta.url).href)) as PdfMod;
const NodeBuffer = (globalThis as unknown as { Buffer: { from: (s: string, enc: string) => unknown } }).Buffer;

const TITLE_HE = he.quote.estimate.titleCalc;
const TOTAL_EN = en.quote.estimate.total;

/** A run drawn with one font: `text` in drawing (left-to-right) order, at page point (x, y) of the CSS-px layout. */
interface Run { font: 'H' | 'L' | 'B'; x: number; y: number; size: number; text: string }

/** One-page PDF: H = Type0 font (2-byte codes), L and B = simple fonts (1-byte codes), each with its ToUnicode map.
 * Page matrix as Chromium writes it (0.24 scale + 3.125 = 0.75 pt per CSS px, y flipped). */
function makePdf(runs: Run[]): unknown {
  const codes: Record<Run['font'], Map<string, number>> = { H: new Map(), L: new Map(), B: new Map() };
  const hex = (n: number, w: number) => n.toString(16).toUpperCase().padStart(w, '0');
  const code = (f: Run['font'], ch: string) => {
    const m = codes[f];
    if (!m.has(ch)) m.set(ch, m.size + 3);
    return m.get(ch)!;
  };
  let content = '.24 0 0 -.24 0 792 cm\nq\n3.125 0 0 3.125 0 0 cm\n0 0 0 rg\n';
  for (const r of runs) {
    const w = r.font === 'H' ? 4 : 2;
    const s = [...r.text].map((ch) => hex(code(r.font, ch), w)).join('');
    content += `BT\n/F${r.font} ${r.size} Tf\n1 0 0 -1 0 0 Tm\n${r.x} ${-r.y} Td <${s}> Tj\nET\n`;
  }
  content += 'Q\n';
  const u16 = (ch: string) => [...ch].map((c) => hex(c.codePointAt(0)!, 4)).join('');
  const cmapOf = (f: Run['font']) => {
    const w = f === 'H' ? 4 : 2;
    const pairs = [...codes[f]].map(([ch, n]) => `<${hex(n, w)}> <${u16(ch)}>`).join('\n');
    return `/CIDInit /ProcSet findresource begin\nbegincmap\n${codes[f].size} beginbfchar\n${pairs}\nendbfchar\nendcmap\nend\n`;
  };
  const objs: string[] = [];
  const add = (body: string) => { objs.push(body); return objs.length; };
  const stream = (dict: string, data: string) => add(`<<${dict} /Length ${data.length}>> stream\n${data}\nendstream`);
  const fontNo: Record<string, number> = {};
  for (const f of ['H', 'L', 'B'] as const) {
    const tu = stream('', cmapOf(f));
    fontNo[f] = add(f === 'H'
      ? `<</Type /Font /Subtype /Type0 /BaseFont /SynthA /Encoding /Identity-H /ToUnicode ${tu} 0 R>>`
      : `<</Type /Font /Subtype /TrueType /BaseFont /Synth${f} /ToUnicode ${tu} 0 R>>`);
  }
  const cont = stream('', content);
  const pagesNo = objs.length + 2;
  const page = add(`<</Type /Page /Resources <</Font <</FH ${fontNo.H} 0 R /FL ${fontNo.L} 0 R /FB ${fontNo.B} 0 R>>>> `
    + `/MediaBox [0 0 612 792] /Contents ${cont} 0 R /Parent ${pagesNo} 0 R>>`);
  add(`<</Type /Pages /Count 1 /Kids [${page} 0 R]>>`);
  add(`<</Type /Catalog /Pages ${pagesNo} 0 R>>`);
  const body = objs.map((o, i) => `${i + 1} 0 obj\n${o}\nendobj\n`).join('');
  return NodeBuffer.from(`%PDF-1.4\n${body}trailer\n<</Root ${objs.length} 0 R>>\n%%EOF\n`, 'latin1');
}

const rev = (s: string) => [...s].reverse().join('');
/** The Hebrew title as Chromium draws it under font fallback: visual order, a run per word and per space / dash. */
function titleRuns(title: string, y = 46): Run[] {
  const vis = rev(title);
  const runs: Run[] = [];
  let x = 400;
  for (const piece of vis.match(/[֐-׿]+|[^֐-׿]+/g)!) {
    runs.push({ font: /[֐-׿]/.test(piece) ? 'H' : 'L', x, y, size: 24, text: piece });
    x += piece.length * 12;
  }
  return runs;
}
const totalRow = (amount: string | null, sign = '$', signY = 93.03): Run[] => [
  { font: 'L', x: 11, y: 92, size: 16, text: TOTAL_EN },
  { font: 'B', x: 48.64, y: signY, size: 20.8, text: sign },
  ...(amount === null ? [] : [{ font: 'L' as const, x: 60.22, y: 92, size: 16, text: amount }]),
];

describe('e2e PDF reader: text split over text objects (T-103)', () => {
  it('en: "$" and the figure in two fonts (two text objects, sign 1 px lower) read as one string', () => {
    const pdf = mod.readPdf(makePdf(totalRow('2,080.00')));
    expect(pdf.pages[0]!.objects.map((o) => o.text)).toEqual([TOTAL_EN, '$', '2,080.00']);   // really split
    expect(mod.pdfHas(pdf, '$2,080.00')).toBe(true);
    expect(mod.pdfHas(pdf, TOTAL_EN)).toBe(true);
  });

  it('he: the title in word / space / dash text objects (visual order) is found', () => {
    const runs = titleRuns(TITLE_HE);
    expect(runs.length).toBeGreaterThanOrEqual(9);                                            // really split
    const pdf = mod.readPdf(makePdf(runs));
    expect(pdf.pages[0]!.objects.length).toBe(runs.length);
    expect(mod.pdfHas(pdf, TITLE_HE)).toBe(true);
  });

  it('he: the same runs written right to left in the stream still read in visual order', () => {
    const pdf = mod.readPdf(makePdf(titleRuns(TITLE_HE).reverse()));
    expect(mod.pdfHas(pdf, TITLE_HE)).toBe(true);
  });

  it('positions follow the page matrix: page points, y up, size in points', () => {
    const o = mod.readPdf(makePdf(totalRow('2,080.00'))).pages[0]!.objects[0]!;
    expect(o.x).toBeCloseTo(11 * 0.75, 3);
    expect(o.y).toBeCloseTo(792 - 92 * 0.75, 3);
    expect(o.size).toBeCloseTo(16 * 0.75, 3);
  });
});

describe('e2e PDF reader: negative cases still fail the check (T-103)', () => {
  it('no amount: only the sign is drawn', () => {
    const pdf = mod.readPdf(makePdf(totalRow(null)));
    expect(mod.pdfHas(pdf, '$2,080.00')).toBe(false);
    expect(mod.pdfHas(pdf, '2,080.00')).toBe(false);
  });

  it('a different amount is not the amount', () => {
    for (const other of ['2,000.00', '2,080.0', '2080.00', '12,080.00x']) {
      const pdf = mod.readPdf(makePdf(totalRow(other)));
      expect(mod.pdfHas(pdf, '$2,080.00'), other).toBe(false);
    }
  });

  it('the sign on another line is not joined to the figure', () => {
    const pdf = mod.readPdf(makePdf(totalRow('2,080.00', '$', 140)));
    expect(mod.pdfHas(pdf, '$2,080.00')).toBe(false);
    expect(pdf.text).toContain('\n');
  });

  it('a wrong title fails: one word changed, a word missing, the words out of order, no title', () => {
    const words = TITLE_HE.split(' ');
    const wrong = [
      TITLE_HE.replace(words[0]!, `${words[0]!}ים`),
      words.filter((_, i) => i !== 1).join(' '),
      [words[1], words[0], ...words.slice(2)].join(' '),
      TITLE_HE.replace('–', '-'),
    ];
    for (const w of wrong) {
      expect(w).not.toBe(TITLE_HE);
      const pdf = mod.readPdf(makePdf(titleRuns(w)));
      expect(mod.pdfHas(pdf, TITLE_HE), w).toBe(false);
    }
    expect(mod.pdfHas(mod.readPdf(makePdf(totalRow('2,080.00'))), TITLE_HE)).toBe(false);
  });

  it('the title split over two lines is not one title', () => {
    const runs = titleRuns(TITLE_HE);
    const half = Math.floor(runs.length / 2);
    const pdf = mod.readPdf(makePdf(runs.map((r, i) => (i < half ? r : { ...r, y: r.y + 40 }))));
    expect(mod.pdfHas(pdf, TITLE_HE)).toBe(false);
  });

  it('an unreadable file still throws', () => {
    expect(() => mod.readPdf(NodeBuffer.from('not a pdf', 'latin1'))).toThrow();
  });

  it('joinLines keeps different baselines apart and joins one baseline left to right', () => {
    expect(mod.joinLines([
      { text: 'b', x: 20, y: 100, size: 12 }, { text: 'a', x: 10, y: 101, size: 12 },
      { text: 'c', x: 10, y: 80, size: 12 },
    ])).toBe('ab\nc\n');
  });
});
