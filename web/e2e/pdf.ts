// A small reader for the PDF Chromium prints (page.pdf, Skia's PDF writer): pages, their paper size and their text.
// Enough for the quote check (T-032) and nothing more: plain objects (no object streams), Flate streams, Type0 fonts
// with Identity-H 2-byte codes or simple fonts with 1-byte codes, each with a ToUnicode CMap. No new package (D-198
// allows Playwright only). Throws when the file is not such a PDF, so a test can never pass on an unreadable file.
import { inflateSync } from 'node:zlib';

interface Obj { dict: string; data: Buffer | null }
/** One BT … ET text object: its text, where its first glyph sits (page space) and its font size there. */
export interface PdfTextObject { text: string; x: number; y: number; size: number }
export interface PdfPage { width: number; height: number; text: string; objects: PdfTextObject[] }
export interface Pdf { bytes: Buffer; pages: PdfPage[]; text: string }

function objects(b: Buffer): Map<number, Obj> {
  const s = b.toString('latin1');
  const out = new Map<number, Obj>();
  const re = /(\d+)\s+0\s+obj\b/g;
  let m: RegExpExecArray | null;
  while ((m = re.exec(s))) {
    const start = m.index + m[0].length;
    const end = s.indexOf('endobj', start);
    if (end < 0) break;
    const body = s.slice(start, end);
    const si = body.search(/\bstream\r?\n/);
    if (si < 0) { out.set(Number(m[1]), { dict: body, data: null }); re.lastIndex = end; continue; }
    const dict = body.slice(0, si);
    const from = start + si + body.slice(si).match(/^stream\r?\n/)![0].length;
    const len = dict.match(/\/Length\s+(\d+)(?!\s+0\s+R)/);
    const to = len ? from + Number(len[1]) : start + body.lastIndexOf('endstream');
    let data = b.subarray(from, to);
    if (/\/FlateDecode/.test(dict)) data = inflateSync(data);
    out.set(Number(m[1]), { dict, data });
    re.lastIndex = end;
  }
  return out;
}

const ref = (dict: string, key: string): number | null => {
  const m = dict.match(new RegExp(`/${key}\\s+(\\d+)\\s+0\\s+R`));
  return m ? Number(m[1]) : null;
};

/** ToUnicode CMap → code (hex, upper case) → text. */
function cmap(text: string): Map<string, string> {
  const map = new Map<string, string>();
  const u16 = (hex: string) => {
    const units: number[] = [];
    for (let i = 0; i + 4 <= hex.length; i += 4) units.push(parseInt(hex.slice(i, i + 4), 16));
    return String.fromCharCode(...units);
  };
  for (const block of text.matchAll(/beginbfchar([\s\S]*?)endbfchar/g)) {
    for (const p of block[1]!.matchAll(/<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]*)>/g)) map.set(p[1]!.toUpperCase(), u16(p[2]!));
  }
  for (const block of text.matchAll(/beginbfrange([\s\S]*?)endbfrange/g)) {
    for (const p of block[1]!.matchAll(/<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*(<[0-9A-Fa-f]*>|\[[^\]]*\])/g)) {
      const a = parseInt(p[1]!, 16), z = parseInt(p[2]!, 16), w = p[1]!.length;
      const key = (n: number) => n.toString(16).toUpperCase().padStart(w, '0');
      if (p[3]!.startsWith('[')) {
        const list = [...p[3]!.matchAll(/<([0-9A-Fa-f]*)>/g)].map((x) => x[1]!);
        for (let c = a; c <= z; c++) map.set(key(c), u16(list[c - a] ?? ''));
      } else {
        const first = p[3]!.slice(1, -1);
        const base = parseInt(first.slice(-4), 16);
        for (let c = a; c <= z; c++) map.set(key(c), u16(first.slice(0, -4) + (base + c - a).toString(16).padStart(4, '0')));
      }
    }
  }
  return map;
}

type Font = { width: number; map: Map<string, string> };
type M = [number, number, number, number, number, number];
const mul = (a: M, b: M): M => [a[0] * b[0] + a[1] * b[2], a[0] * b[1] + a[1] * b[3], a[2] * b[0] + a[3] * b[2],
  a[2] * b[1] + a[3] * b[3], a[4] * b[0] + a[5] * b[2] + b[4], a[4] * b[1] + a[5] * b[3] + b[5]];

/** The text objects of one content stream, in stream order. Tracks q/Q/cm and Tm/Td/TD/T* so each object knows where
 * its first glyph is; within one object the shown strings are joined as before (no separator). */
function textObjects(s: string, names: Map<string, number>, fontOf: (n: number) => Font): PdfTextObject[] {
  const out: PdfTextObject[] = [];
  const stack: M[] = [];
  let ctm: M = [1, 0, 0, 1, 0, 0];
  let tlm: M = [1, 0, 0, 1, 0, 0];
  let lead = 0, size = 0;
  let font: Font | null = null;
  let cur: PdfTextObject | null = null;
  const nums: number[] = [];
  const show = (hex: string) => {
    if (!cur || !font) return;
    let t = '';
    const h = hex.toUpperCase();
    for (let i = 0; i + font.width <= h.length; i += font.width) t += font.map.get(h.slice(i, i + font.width)) ?? '';
    if (!t) return;
    if (!cur.text) {   // the object's place = where its first glyph is drawn
      const m = mul(tlm, ctm);
      cur.x = m[4]; cur.y = m[5]; cur.size = Math.abs(size) * Math.sqrt(Math.abs(m[0] * m[3] - m[1] * m[2]));
    }
    cur.text += t;
  };
  const move = (tx: number, ty: number) => { tlm = mul([1, 0, 0, 1, tx, ty], tlm); };
  // tokens: dicts / arrays brackets, hex strings, (literal) strings (skipped), names, numbers, operators
  const re = /<<|>>|<([0-9A-Fa-f\s]*)>|\((?:\\.|[^\\)])*\)|\/([^\s/<>[\]()]+)|([-+]?(?:\d+\.?\d*|\.\d+))|([A-Za-z'"*]+)|[[\]]/g;
  let lastName = '';
  for (const m of s.matchAll(re)) {
    if (m[1] !== undefined) { show(m[1].replace(/\s/g, '')); continue; }
    if (m[2] !== undefined) { lastName = m[2]; continue; }
    if (m[3] !== undefined) { nums.push(Number(m[3])); continue; }
    const op = m[4];
    if (op === undefined) continue;
    const a = nums.splice(0);
    switch (op) {
      case 'q': stack.push(ctm); break;
      case 'Q': ctm = stack.pop() ?? [1, 0, 0, 1, 0, 0]; break;
      case 'cm': if (a.length >= 6) ctm = mul(a.slice(-6) as M, ctm); break;
      case 'BT': tlm = [1, 0, 0, 1, 0, 0]; cur = { text: '', x: 0, y: 0, size: 0 }; break;
      case 'ET': if (cur?.text) out.push(cur); cur = null; break;
      case 'Tf': { const fn = names.get(lastName); font = fn !== undefined ? fontOf(fn) : null; size = a.at(-1) ?? 0; break; }
      case 'Tm': if (a.length >= 6) tlm = a.slice(-6) as M; break;
      case 'Td': if (a.length >= 2) move(a.at(-2)!, a.at(-1)!); break;
      case 'TD': if (a.length >= 2) { lead = -a.at(-1)!; move(a.at(-2)!, a.at(-1)!); } break;
      case 'TL': lead = a.at(-1) ?? 0; break;
      case 'T*': case "'": case '"': move(0, -lead); break;
      default: break;
    }
  }
  if (cur?.text) out.push(cur);
  return out;
}

/** T-103: page text with one line per baseline. Consecutive text objects whose baselines are within 0.3 × the smaller
 * font size are one line, joined left to right with no separator; any other change of line is a newline. Chromium
 * starts a new text object at every font change, so a font fallback (Linux: "$" in one face, "2,080.00" in another;
 * Hebrew words in one face, spaces and "–" in another) no longer cuts a string apart. Nothing else is joined: text on
 * another line stays on its own line. */
export function joinLines(objects: PdfTextObject[]): string {
  const lines: PdfTextObject[][] = [];
  for (const o of objects) {
    const line = lines.at(-1);
    const prev = line?.at(-1);
    if (line && prev && Math.abs(o.y - prev.y) <= 0.3 * Math.min(o.size, prev.size)) line.push(o);
    else lines.push([o]);
  }
  return lines.map((l) => [...l].sort((p, q) => p.x - q.x).map((o) => o.text).join('') + '\n').join('');
}

/** The quote check (T-032 step 6): the PDF text holds `s` as written, or reversed (Chromium writes Hebrew runs in
 * visual order). Exact match only: no case folding, no space or digit loosening. */
export function pdfHas(pdf: Pdf, s: string): boolean {
  return pdf.text.includes(s) || pdf.text.includes([...s].reverse().join(''));
}

export function readPdf(bytes: Buffer): Pdf {
  if (bytes.subarray(0, 5).toString('latin1') !== '%PDF-') throw new Error('not a PDF');
  const objs = objects(bytes);
  const fonts = new Map<number, Font>();
  const fontOf = (n: number) => {
    if (!fonts.has(n)) {
      const d = objs.get(n)?.dict ?? '';
      const tu = ref(d, 'ToUnicode');
      const map = tu !== null && objs.get(tu)?.data ? cmap(objs.get(tu)!.data!.toString('latin1')) : new Map<string, string>();
      fonts.set(n, { width: /\/Subtype\s*\/Type0/.test(d) ? 4 : 2, map });
    }
    return fonts.get(n)!;
  };
  const pageNos = [...objs.entries()].filter(([, o]) => /\/Type\s*\/Page(?!s)\b/.test(o.dict)).map(([n]) => n);
  // page order: the Kids list of the page tree
  const kids = [...objs.values()].find((o) => /\/Type\s*\/Pages\b/.test(o.dict))?.dict.match(/\/Kids\s*\[([^\]]*)\]/)?.[1] ?? '';
  const order = [...kids.matchAll(/(\d+)\s+0\s+R/g)].map((k) => Number(k[1]));
  const pages: PdfPage[] = [];
  for (const n of order.length ? order : pageNos) {
    const d = objs.get(n)!.dict;
    const mb = d.match(/\/MediaBox\s*\[\s*([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s*\]/);
    if (!mb) throw new Error(`page ${n} has no MediaBox`);
    const resN = ref(d, 'Resources');
    const res = resN !== null ? objs.get(resN)!.dict : d.match(/\/Resources\s*(<<[\s\S]*)/)?.[1] ?? '';
    const fontDictN = ref(res, 'Font');
    const fontDict = fontDictN !== null ? objs.get(fontDictN)!.dict : res.match(/\/Font\s*<<([\s\S]*?)>>/)?.[1] ?? '';
    const names = new Map([...fontDict.matchAll(/\/([^\s/<>[\]]+)\s+(\d+)\s+0\s+R/g)].map((x) => [x[1]!, Number(x[2])]));
    const contents = d.match(/\/Contents\s*(\[[^\]]*\]|\d+\s+0\s+R)/)?.[1] ?? '';
    const texts: PdfTextObject[] = [];
    for (const c of contents.matchAll(/(\d+)\s+0\s+R/g)) {
      texts.push(...textObjects(objs.get(Number(c[1]))?.data?.toString('latin1') ?? '', names, fontOf));
    }
    const text = joinLines(texts);
    pages.push({ width: Number(mb[3]) - Number(mb[1]), height: Number(mb[4]) - Number(mb[2]), text, objects: texts });
  }
  if (!pages.length) throw new Error('no pages');
  return { bytes, pages, text: pages.map((p) => p.text).join('\n') };
}

/** T-044: the literal strings an engine PDF (reportlab: ASCII85 + Flate page streams, built-in Helvetica) shows with
 * `(…) Tj` – enough to find an English label such as "Photo 2". Throws when no stream decodes. */
export function engineStrings(bytes: Buffer): string[] {
  const s = bytes.toString('latin1');
  const out: string[] = [];
  let decoded = 0;
  for (const m of s.matchAll(/\/ASCII85Decode \/FlateDecode \][^>]*>>\s*stream\r?\n([\s\S]*?)endstream/g)) {
    let a = m[1]!.replace(/\s/g, '');
    if (a.startsWith('<~')) a = a.slice(2);
    if (a.endsWith('~>')) a = a.slice(0, -2);
    const raw: number[] = [];
    for (let i = 0; i < a.length;) {
      if (a[i] === 'z') { raw.push(0, 0, 0, 0); i++; continue; }
      const g = a.slice(i, i + 5); i += 5;
      const pad = 5 - g.length;
      let v = 0;
      for (const ch of g.padEnd(5, 'u')) v = v * 85 + (ch.charCodeAt(0) - 33);
      raw.push(...[(v >>> 24) & 255, (v >>> 16) & 255, (v >>> 8) & 255, v & 255].slice(0, 4 - pad));
    }
    const ops = inflateSync(Buffer.from(raw)).toString('latin1');
    decoded++;
    for (const t of ops.matchAll(/\(((?:\\.|[^\\)])*)\)\s*Tj/g)) out.push(t[1]!.replace(/\\(.)/g, '$1'));
  }
  if (!decoded) throw new Error('no engine page stream');
  return out;
}

