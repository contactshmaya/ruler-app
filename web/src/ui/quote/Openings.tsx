// @NATIVE_MIGRATION layout: ResizeObserver + getBoundingClientRect give the drawing's on-screen scale (the size labels' 11 px floor, T-045); matchMedia + the scroll box's place give the sideways phone's room above the bottom bar (T-050 F3b); native: onLayout of the drawing view + useWindowDimensions.
// D-159: the Quote's Openings tab (addendum 2026-12-18): after the customer signed, the carpenter – or the measurer,
// sizes only, never money (D-146) – sets each front's opening, hinges and handle on a schematic drawing of the fronts
// (no photo). The map is edited through the editor store (one undo step per tap, saved to the engine at once); the
// guess runs the first time the tab opens. An unset handle draws nothing; ordering only warns (Q13).
import { useEffect, useMemo, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useStore } from 'zustand';
import { Check, PenLine } from 'lucide-react';
import { go } from '../../adapters/nav';
import { quads } from '../../core/geom';
import { frontKind } from '../../core/ops';
import { firstRowWidth, handlesNotSet, isSet, labelRows, needsOpening, openingSymbols, rowGuess, sidewaysInchRow, sizeLabelFit, SIZE_CHAR_W, toConfirm, type Sym } from '../../core/openings';
import {
  frontLabels, isMeasured, measureKey, mmPerPx, openingCounts, photoSizes, quoteUnits, type JobQuote, type PhotoMap, type QuoteKind,
} from '../../core/quoteFlow';
import type { Front, MapSpec, Pt } from '../../core/schema';
import type { EditorStore } from '../../core/store';
import type { Units } from '../../core/numbers';
import { ReasonBanner } from '../shell/parts';
import { ActionBar, CodesKey, labelText, OpeningsWarn, quoteWord, RowGuessBar, useSizes } from './common';
import { quoteEditors, quoteStore } from './deps';
import OpeningsPanel, { type ShownSize } from './OpeningsPanel';

export default function Openings({ job, q, maps, photoNo, kind, measurer, update }:
  { job: string; q: JobQuote; maps: PhotoMap[]; photoNo: ReadonlyMap<string, number>; kind: QuoteKind; measurer: boolean; update: (f: (q: JobQuote) => JobQuote) => Promise<void> }) {
  const { t } = useTranslation();
  const [photo, setPhoto] = useState<string | null>(maps[0]?.photo ?? null);
  const pm = maps.find((m) => m.photo === photo) ?? maps[0] ?? null;
  const counts = useMemo(() => openingCounts(maps), [maps]);
  // T-050 F3b (c, owner's eye): on a phone (upright or sideways) the photo's counts sit beside the photo tabs, not on a
  // line of their own above the drawing (it was nearly empty, A4), so the drawing's top row gets that height
  const countsInTabs = useMedia(PHONE_LAYOUT) && maps.length > 1;

  if (!q.signed) {   // display only: core (quoteChrome, the editor store) refuses Openings before signing
    return (
      <div className="content"><div className="wrap">
        <div className="banner banner-info"><div className="banner-text vstack">
          <b>{t(quoteWord('quote.measure.notSigned', kind))}</b>
          {/* measurer mode: no way to the customer's estimate (money, D-146) */}
          {!measurer && <div><button type="button" className="btn btn-primary" onClick={() => go({ name: 'quote', job, step: 'estimate' })}><PenLine size={18} />{t(quoteWord('quote.measure.toEstimate', kind))}</button></div>}
        </div></div>
      </div></div>
    );
  }
  return (
    <>
      <div className="content">
        {maps.length > 1 && (
          <div className="hstack tabs" role="tablist">
            {maps.map((m) => (
              <button key={m.photo} type="button" role="tab" aria-selected={m.photo === pm?.photo}
                className={`chip chip-tap${m.photo === pm?.photo ? ' on' : ''}`} onClick={() => setPhoto(m.photo)}>{t('shell.photo', { n: photoNo.get(m.photo) ?? 0 })}</button>
            ))}
            {countsInTabs && pm && <OpCounts map={pm.map} />}
          </div>
        )}
        {pm && <PhotoOpenings key={pm.photo} pm={pm} q={q} measurer={measurer} countsInTabs={countsInTabs} />}
      </div>
      <ActionBar>
        <OpeningsWarn toCheck={counts.toCheck} noHandle={counts.noHandle} />
        <span className="spacer" />
        <button type="button" className="btn btn-primary btn-lg" onClick={() => void update((x) => ({ ...x, measuredAt: new Date().toISOString() }))}>
          <Check size={20} />{t('quote.measure.finish')}</button>
      </ActionBar>
    </>
  );
}

/** One photo's fronts: the photo's shared editor store (T-009d r2: the Drawing tab's W / B writes the same one; it is
 * refreshed from the engine when the tab opens), the drawing and the inspector. */
function PhotoOpenings({ pm, q, measurer, countsInTabs }: { pm: PhotoMap; q: JobQuote; measurer: boolean; countsInTabs: boolean }) {
  const [store, setStore] = useState<EditorStore | null>(null);
  const by = measurer ? 'measurer' : 'carpenter';
  useEffect(() => {
    let alive = true;
    setStore(null);
    void quoteEditors.open(pm.photo).then((st) => {
      if (!alive) return;
      st.getState().startOpenings(by, !!q.signed);   // the guess runs here the first time (one undo step); core refuses before signing
      setStore(st);
    });
    return () => { alive = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pm.photo]);
  if (!store) return <span className="spin" />;
  return <OpeningsBody store={store} pm={pm} q={q} by={by} countsInTabs={countsInTabs} />;
}

function OpeningsBody({ store, pm, q, by, countsInTabs }: { store: EditorStore; pm: PhotoMap; q: JobQuote; by: 'measurer' | 'carpenter'; countsInTabs: boolean }) {
  const { t } = useTranslation();
  const s = useStore(store);
  const ready = true;
  const [ask, setAsk] = useState<number | null>(null);
  // measurer mode on / off while open: later edits record the right person (never opens the gate: only startOpenings does)
  useEffect(() => { if (ready && store.getState().openingsBy) store.setState({ openingsBy: by }); }, [by, ready, store]);
  // the other tabs (badge, measuring sheet, drawing) see each change at once
  useEffect(() => { if (ready && s.map) quoteStore.getState().setMap(pm.photo, s.map); }, [s.map, ready, pm.photo]);
  // "Set on …" with Undo stays at least 6 s (design §2.2)
  useEffect(() => {
    if (!s.bulkSet) return;
    const id = setTimeout(() => store.setState({ bulkSet: null }), 8000);
    return () => clearTimeout(id);
  }, [s.bulkSet, store]);

  const map = s.map;
  const sc = q.scales[pm.photo] ?? null;
  const mmPx = useMemo(() => (map && sc ? mmPerPx(map, sc) : null), [map, sc]);
  const units = quoteUnits(q);   // T-020: sizes in the quote's own units (no snapping on an inch quote)
  const sizes = useMemo(() => (map && sc ? photoSizes(pm.photo, map, sc, units) : null), [map, sc, pm.photo, units]);
  const labels = useMemo(() => (map ? frontLabels(map, pm.codes, pm.gids) : new Map()), [map, pm.codes, pm.gids]);
  const label = (id: string) => labelText(t, labels.get(id), id);
  const sizeOf = (f: Front): ShownSize => {
    const m = q.measures[measureKey(pm.photo, f.id)];
    if (isMeasured(m)) return { w: m!.w!, h: m!.h!, measured: true };
    const e = sizes?.get(f.id);
    return e ? { ...e, measured: false } : { w: null, h: null, measured: false };
  };

  if (ready && !map) return <ReasonBanner r={{ reason: s.message?.code === 'error.engineDown' ? 'ENGINE_DOWN' : 'SERVER_ERROR' }} />;
  if (!ready || !map) return <span className="spin" />;
  const sel = map.fronts.find((f) => f.id === s.selectedFront) ?? null;
  const selHandle = sel?.handle?.type;

  return (
    <div className="qgrid op">
      <section className="card op-draw" aria-label={t('openings.drawing')}>
        {/* the counts sit above the drawing, never over the top row (owner's eye F11); on a phone beside the photo tabs (F3b) */}
        {!countsInTabs && <OpCounts map={map} />}
        {/* T-009d: the row guessed with no floor cue – a soft note and W / B in one tap (carpenter or measurer) */}
        <RowGuessBar guess={rowGuess(map)} onSet={(r) => s.setRowType(r)} />
        <FrontsDrawing units={units} map={map} selected={s.selectedFront} label={label} sizeOf={sizeOf} onPick={(id) => s.selectFront(id)}
          fixedWord={t('openings.opening.fixed')} pushWord={t('openings.pushMark')} />
        <CodesKey codes={[...labels.values()].map((l) => l.code)} />
        {/* T-045 (owner's eye FIX 6): "Set on …" + Undo sits over the drawing card, never over the inspector's buttons */}
        {s.bulkSet && (
          <div className="toast op-toast hstack" role="status">{t('openings.setOn', { list: s.bulkSet.map(label).join(', ') })}<span className="spacer" />
            <button type="button" className="btn" onClick={() => s.undo()}>{t('quote.measure.undo')}</button></div>
        )}
      </section>
      <aside className="card op-side">
        <OpeningsPanel units={units} s={s} label={label} mmPerPx={mmPx} sizeOf={sizeOf} onHandleForAll={(n) => setAsk(n)} />
      </aside>
      {ask !== null && (
        <div className="scrim" role="dialog" aria-modal="true" aria-labelledby="op-ask">
          <div className="dialog">
            <p id="op-ask">{t('openings.handleForAllAsk', { n: ask, handle: selHandle ? t(`openings.handle.${selHandle}`) : '' })}</p>
            <div className="hstack"><span className="spacer" />
              <button type="button" className="btn btn-outline btn-lg" onClick={() => setAsk(null)}>{t('openings.cancel')}</button>
              <button type="button" className="btn btn-primary btn-lg" onClick={() => { s.handleForAll(); setAsk(null); }}>{t('openings.handleForAllYes', { n: ask })}</button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

/** The photo's counts: fronts to check and handles not set (one chip each). */
function OpCounts({ map }: { map: MapSpec }) {
  const { t } = useTranslation();
  const left = toConfirm(map).length;
  const noHandle = handlesNotSet(map).length;
  return (
    <div className="hstack op-counts">
      <span className={`chip ${left ? 'chip-warn' : 'chip-ok'}`}>{left ? t('openings.toCheck', { n: left }) : t('openings.allChecked')}</span>
      {noHandle > 0 && <span className="chip chip-unset">{t('openings.handlesNotSet', { n: noHandle })}</span>}
    </div>
  );
}

/** A media query's current answer, kept up to date (the phone rules of the shell, index.css `phone`). */
function useMedia(query: string): boolean {
  const [on, setOn] = useState(() => typeof window !== 'undefined' && window.matchMedia(query).matches);   // no window: markup tests
  useEffect(() => {
    const m = window.matchMedia(query);
    const f = () => setOn(m.matches);
    f();
    m.addEventListener('change', f);
    return () => m.removeEventListener('change', f);
  }, [query]);
  return on;
}
const PHONE_LAYOUT = '(max-width: 599px), (max-height: 520px) and (orientation: landscape) and (max-width: 950px)';

/** The sideways phone (the shell's rule, index.css `pland`) and the gap kept under the top row above the bottom bar (px). */
const SIDEWAYS_PHONE = '(max-height: 520px) and (orientation: landscape) and (max-width: 950px)';
const ROW_GAP = 8;

const FILL: Record<string, string> = { door: '#D6E4F2', drawer: '#FFFFFF', panel: '#F3D9DF', plinth: '#DCEBD5', glass: '#E8F1F4' };

/** The fronts as a schematic drawing in photo px (no photo, never mirrored): kind fills, the PDF's symbols from core,
 * and each front's label with "?" while its opening is the default. Fills the card's width in both languages (F1). */
function FrontsDrawing({ map, selected, label, sizeOf, onPick, fixedWord, pushWord, units }:
  { units: Units; map: MapSpec; selected: string | null; label: (id: string) => string; sizeOf: (f: Front) => ShownSize;
    onPick: (id: string) => void; fixedWord: string; pushWord: string }) {
  const lang = useTranslation().i18n.language;
  const { sizeText } = useSizes(units);   // T-020: whole mm, or inches to 1/16
  // T-045: screen px per drawing unit, for the size labels' floor (11 px on screen)
  const svg = useRef<SVGSVGElement>(null);
  const [pxPerUnit, setPxPerUnit] = useState(0);
  useEffect(() => {
    const el = svg.current;
    if (!el || typeof ResizeObserver === 'undefined') return;
    // T-050: the drawing keeps its proportions inside the box (preserveAspectRatio meet), so a box capped in height (a
    // sideways phone) draws smaller than its width says: the scale is the smaller of the two ratios
    const read = () => {
      const vb = el.viewBox.baseVal;
      if (!vb || !vb.width || !vb.height) return;
      const r = el.getBoundingClientRect();
      setPxPerUnit(Math.min(r.width / vb.width, r.height / vb.height));
    };
    read();
    const ro = new ResizeObserver(read);
    ro.observe(el);
    return () => ro.disconnect();
  });
  // T-050 F3b (owner's eye): on a phone held sideways the drawing is as wide as the card only while its top row (codes and
  // sizes inside the fronts) still ends above the bottom bar on the first view; else it is capped to the width where it does
  const [cap, setCap] = useState<number | null>(null);
  const [sideways, setSideways] = useState(false);
  const rowRef = useRef<{ items: { id: string; y0: number; y1: number }[]; top: number; width: number } | null>(null);
  useEffect(() => {
    const el = svg.current;
    if (!el || typeof window === 'undefined' || typeof ResizeObserver === 'undefined') return;
    const mq = window.matchMedia(SIDEWAYS_PHONE);
    const box = el.closest('.content') as HTMLElement | null;
    const read = () => {
      const row = rowRef.current;
      const parent = el.parentElement;
      setSideways(mq.matches);
      if (!mq.matches || !row || !parent) { setCap(null); return; }
      const ps = getComputedStyle(parent);
      const card = parent.clientWidth - parseFloat(ps.paddingLeft) - parseFloat(ps.paddingRight);
      const bar = document.querySelector('.shell .actionbar');
      const bottom = Math.min(box ? box.getBoundingClientRect().bottom : innerHeight, innerHeight, bar ? bar.getBoundingClientRect().top : innerHeight);
      const topAtRest = el.getBoundingClientRect().top + (box?.scrollTop ?? 0);   // where the drawing starts on the first view
      const w = firstRowWidth(row.items, row.top, row.width, bottom - topAtRest - ROW_GAP, card);
      setCap((old) => (w >= card - 1 ? null : old !== null && Math.abs(old - w) < 1 ? old : Math.floor(w)));
    };
    read();
    const ro = new ResizeObserver(read);
    if (box) ro.observe(box);
    if (el.parentElement) ro.observe(el.parentElement);
    mq.addEventListener('change', read);
    return () => { ro.disconnect(); mq.removeEventListener('change', read); };
  }, [map]);
  const qs = quads(map);
  const shown = map.fronts.filter((f) => qs.has(f.id) && frontKind(f) !== 'appliance' && frontKind(f) !== 'opening');
  const pts = shown.flatMap((f) => qs.get(f.id)!);
  if (!pts.length) return null;
  const xs = pts.map((p) => p[0]), ys = pts.map((p) => p[1]);
  const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
  const pad = 0.04 * Math.max(x1 - x0, y1 - y0);
  const vw = x1 - x0 + 2 * pad, vh = y1 - y0 + 2 * pad;
  const u = Math.max(vw, vh) / 100;                                        // one drawing unit (~1 % of the drawing)
  // T-050 F3b (B): on a sideways phone the margin above the top row is a quarter (the 4 px selection line still fits)
  const padTop = sideways ? pad / 4 : pad;
  const P = (p: Pt) => `${p[0]},${p[1]}`;
  // T-050: the code label never under 11 px on screen either (it was ~7–10 px on a sideways phone), and never wider than
  // its front (Vera: «? W12» ran past its box on a narrow front – the text shrinks to the box instead)
  const floor = pxPerUnit > 0 ? 11 / pxPerUnit : 0;
  const labels = shown.map((f) => {
    const q = qs.get(f.id)!;
    const cx = q.reduce((a, p) => a + p[0], 0) / 4, cy = q.reduce((a, p) => a + p[1], 0) / 4;
    const w = Math.max(...q.map((p) => p[0])) - Math.min(...q.map((p) => p[0]));
    const y0 = Math.min(...q.map((p) => p[1])), yMax = Math.max(...q.map((p) => p[1]));
    const guess = needsOpening(f) && !isSet(f);
    const z = sizeOf(f);
    // shared formatter: whole mm, width first (T-009d r2: never 633.3333333333334)
    const full = z.w !== null && z.h !== null ? sizeText(z.w, z.h, lang, !z.measured).replace(/[\u2066-\u2069]/g, '') : '';
    const text = `${guess ? '? ' : ''}${label(f.id)}`;
    const ems = text.length * 0.62 + 1.2;                                  // the code box's width, in font sizes
    const fs = Math.min(Math.max(Math.min(3.2 * u, w / 6), floor), (w * 0.92) / ems);
    const bw = fs * ems;
    // T-045 (owner's eye FIX 3): the size shrinks to an 11 px floor, then goes on two lines (width over height); it is
    // left out only on a front too small for that, never on the selected front (core sizeLabelFit)
    const top = cy + fs * 0.85;
    const minSize = floor > 0 ? floor : fs * 0.5;   // never under 11 px on screen, even where the code label is smaller
    const room = { w: w * 0.92, h: Math.max(0, yMax - top - 0.04 * w) };
    return { id: f.id, cx, cy, y0, y1: yMax, fs, bw, top, guess, text, size: full, room, minSize, maxSize: Math.max(fs * 0.75, minSize) };
  });
  // T-050 F3b (D): on a sideways phone an inch row whose size would break onto 2 lines uses the tight × form, the whole
  // row alike (core sidewaysInchRow; the ≈ always stays)
  if (sideways && units === 'in') {
    const byId = new Map(labels.map((l) => [l.id, l]));
    for (const row of labelRows(labels)) {
      const ls = row.map((id) => byId.get(id)!);
      sidewaysInchRow(ls.map((l) => ({ text: l.size, roomW: l.room.w })), ls[0]!.minSize).forEach((x, i) => { ls[i]!.size = x; });
    }
  }
  rowRef.current = { items: labels, top: y0 - padTop, width: vw };
  // T-050 (owner's note O1): one size-label font size per row of fronts – the smallest that row needs
  // (the selected front's forced fallback does not count, so picking a front never resizes its row)
  const own = new Map(labels.map((l) => [l.id, l.size ? sizeLabelFit(l.size, l.room, l.maxSize, l.minSize, false)?.size : undefined]));
  const rowSize = new Map<string, number>();
  for (const row of labelRows(labels)) {
    const sizes = row.map((id) => own.get(id)).filter((x): x is number => x !== undefined);
    if (sizes.length) for (const id of row) rowSize.set(id, Math.min(...sizes));
  }
  return (
    <svg ref={svg} viewBox={`${x0 - pad} ${y0 - padTop} ${vw} ${vh - pad + padTop}`} className="op-svg"
      style={cap !== null ? { maxWidth: cap, marginInline: 'auto' } : undefined} data-cap={cap ?? undefined}>
      {shown.map((f) => {
        const q = qs.get(f.id)!;
        return <polygon key={f.id} points={q.map(P).join(' ')} fill={FILL[frontKind(f)] ?? '#EEECE8'} stroke="#1B1A18"
          strokeWidth={1.2} vectorEffect="non-scaling-stroke" className="op-front" data-front={f.id} data-selected={f.id === selected || undefined} onClick={() => onPick(f.id)} />;
      })}
      {shown.map((f) => openingSymbols(map, f, sizeOf(f)).map((sy, i) => <Symbol key={`${f.id}${i}`} s={sy} u={u} fixedWord={fixedWord} pushWord={pushWord} />))}
      {labels.map((l) => {
        const fit = l.size ? sizeLabelFit(l.size, l.room, Math.min(l.maxSize, rowSize.get(l.id) ?? l.maxSize), l.minSize, l.id === selected) : null;
        const { cx, cy, fs, bw, top, guess, text } = l;
        const sw = fit ? Math.max(...fit.lines.map((ln) => [...ln].length)) * SIZE_CHAR_W * fit.size + fit.size * 0.4 : 0;
        return (
          <g key={`l${l.id}`} pointerEvents="none">
            <rect x={cx - bw / 2} y={cy - fs * 0.85} width={bw} height={fs * 1.4} rx={fs * 0.25}
              fill={guess ? '#9A4A00' : '#FFFFFF'} stroke={guess ? 'none' : '#8C877D'} strokeWidth={0.8} vectorEffect="non-scaling-stroke" />
            <text className="op-code" x={cx} y={cy + fs * 0.25} fontSize={fs} textAnchor="middle" fill={guess ? '#FFFFFF' : '#1B1A18'} fontWeight={600}
              style={{ direction: 'ltr', unicodeBidi: 'plaintext' }}>{text}</text>
            {fit && (
              <g className="op-size" data-size-front={l.id} data-size-lines={fit.lines.length}>
                <rect x={cx - sw / 2} y={top} width={sw} height={fit.lines.length * 1.25 * fit.size + fit.size * 0.2}
                  rx={fit.size * 0.25} fill="#FFFFFF" fillOpacity={0.9} />
                {fit.lines.map((ln, i) => (
                  <text key={i} x={cx} y={top + fit.size * (1.0 + 1.25 * i)} fontSize={fit.size} textAnchor="middle" fill="#4A4740"
                    style={{ direction: 'ltr' }}>{ln}</text>
                ))}
              </g>
            )}
          </g>
        );
      })}
      {selected && qs.get(selected) && (
        <polygon points={qs.get(selected)!.map(P).join(' ')} fill="none" stroke="#F5B800" strokeWidth={4} vectorEffect="non-scaling-stroke" pointerEvents="none" />
      )}
    </svg>
  );
}

function Symbol({ s, u, fixedWord, pushWord }: { s: Sym; u: number; fixedWord: string; pushWord: string }) {
  const ink = '#4A4740';
  if (s.k === 'apex') return <polyline points={s.pts.map((p) => `${p[0]},${p[1]}`).join(' ')} fill="none" stroke={ink} strokeWidth={1.4} strokeDasharray="7 4" vectorEffect="non-scaling-stroke" pointerEvents="none" />;
  if (s.k === 'grip') return <line x1={s.a[0]} y1={s.a[1]} x2={s.b[0]} y2={s.b[1]} stroke={ink} strokeWidth={2} vectorEffect="non-scaling-stroke" pointerEvents="none" />;
  if (s.k === 'bar') return <line x1={s.a[0]} y1={s.a[1]} x2={s.b[0]} y2={s.b[1]} stroke="#1B1A18" strokeWidth={0.9 * u} strokeLinecap="round" pointerEvents="none" />;
  if (s.k === 'profile') return <line x1={s.a[0]} y1={s.a[1]} x2={s.b[0]} y2={s.b[1]} stroke="#9A968D" strokeWidth={0.9 * u} pointerEvents="none" />;
  if (s.k === 'knob') return <circle cx={s.at[0]} cy={s.at[1]} r={0.8 * u} fill="#1B1A18" pointerEvents="none" />;
  if (s.k === 'cup') {
    return <g pointerEvents="none"><circle cx={s.at[0]} cy={s.at[1]} r={u} fill="#FFFFFF" stroke={ink} strokeWidth={1} vectorEffect="non-scaling-stroke" />
      <circle cx={s.at[0]} cy={s.at[1]} r={0.27 * u} fill={ink} /></g>;
  }
  if (s.k === 'push' || s.k === 'fixed') {
    return <text x={s.at[0]} y={s.at[1]} fontSize={2.6 * u} fontWeight={700} textAnchor="middle" fill="#1B1A18" pointerEvents="none">{s.k === 'push' ? pushWord : fixedWord}</text>;
  }
  return null;   // 'guess': the label carries the "?"
}
