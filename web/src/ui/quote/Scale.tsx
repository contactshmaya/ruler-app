// @NATIVE_MIGRATION photo: SVG <image> + getBoundingClientRect / ResizeObserver to turn a touch into photo pixels, pointer capture for a point drag and for a pinch / pan (maths in core/view.ts, core/scalePoints.ts, core/zoom.ts), scrollIntoView + requestAnimationFrame + matchMedia (reduced motion) bring the photo back into view when the tile marking starts (T-067); native: react-native-svg + onLayout + a PanResponder / gesture handler, ScrollView.scrollTo.
// Scale step (D-111): the carpenter taps one front and types its real width; optionally marks a floor tile (two taps
// across one whole tile) and its size, and the app cross-checks the two. One scale per photo. No how-to text (D-131).
import { useEffect, useMemo, useRef, useState, type CSSProperties, type PointerEvent } from 'react';
import { useTranslation } from 'react-i18next';
import { AlertTriangle, ArrowLeft, Coins, Grid2x2, Lock, Ruler as RulerIcon } from 'lucide-react';
import { go } from '../../adapters/nav';
import { quads, centroid } from '../../core/geom';
import { fitView, toImage, toScreen, type View } from '../../core/view';
import { fitOf, viewBoxOf, type Frame } from '../../core/zoom';
import { useZoom, ZoomButtons } from '../zoom';
import { CROSS_ARM, CROSS_GAP, crossArms, dragTo, grabOffset, HANDLE_R, isTap, labelClear, labelFontSize, loupe, pickPoint, sidewaysBoxHeight, trimLine } from '../../core/scalePoints';
import type { Pt } from '../../core/schema';
import {
  frontLabels, jobFronts, mmPerPx, quotedArea, quoteUnits, scaleMeasured, tileCheck, tileWidth, type JobQuote, type PhotoMap, type PhotoScale, type QuoteSettings,
} from '../../core/quoteFlow';
import { client } from '../shell/deps';
import { useEngineImage } from '../shell/parts';
import { MM_PER_IN } from '../../core/numbers';
import { ActionBar, InchField, labelText, NumField, SvgFrontName, useFmt, useSizes, withHead } from './common';

export default function Scale({ job, s, q, maps, photoNo, update, measurer = false }:
  { job: string; s: QuoteSettings; q: JobQuote; maps: PhotoMap[]; photoNo: ReadonlyMap<string, number>; update: (f: (q: JobQuote) => JobQuote) => Promise<void>;
    measurer?: boolean }) {
  const { t } = useTranslation();
  const f = useFmt();
  const units = quoteUnits(q);   // T-020: the width and the tile in inches on a US quote
  const sz = useSizes(units);
  const { i18n } = useTranslation();
  const lang = i18n.language;
  const [photo, setPhoto] = useState<string | null>(maps[0]?.photo ?? null);
  const [marking, setMarking] = useState<Pt[] | null>(null);
  const [tileMm, setTileMm] = useState<number | null>(null);   // typed before the tile is marked
  const pm = maps.find((m) => m.photo === photo) ?? maps[0] ?? null;
  const sc: PhotoScale | null = pm ? q.scales[pm.photo] ?? null : null;
  const labels = useMemo(() => (pm ? frontLabels(pm.map, pm.codes, pm.gids) : new Map()), [pm]);
  const qs = useMemo(() => (pm ? quads(pm.map) : new Map<string, Pt[]>()), [pm]);
  const img = useEngineImage(pm ? client.photoImagePath(pm.photo) : null);
  const tc = pm && sc ? tileCheck(pm.map, sc) : null;
  const all = useMemo(() => jobFronts(maps, q.scales, units), [maps, q.scales, units]);
  const area = all.fronts.length ? quotedArea(all.fronts, s) : null;
  const ratio = pm && sc ? mmPerPx(pm.map, sc) : null;
  const selLabel = sc ? labelText(t, labels.get(sc.frontId), sc.frontId) : '';
  const measured = scaleMeasured(sc);   // T-040: a front chosen and its real width typed – opens the tile step
  // T-043 FIX 2: an inch box is a bare number (InchField), so its label carries the unit ("(in)"); a mm box has its unit box
  const widthLabel = withHead(t('quote.scale.width', { label: selLabel }), sz.head, t);
  const tileLabel = withHead(t('quote.scale.tileSize'), sz.head, t);

  const setScale = (p: Partial<PhotoScale> | null) => pm && void update((x) => {
    const scales = { ...x.scales };
    if (p === null) delete scales[pm.photo];
    else scales[pm.photo] = { frontId: '', widthMm: 0, ...scales[pm.photo], ...p };
    return { ...x, scales };
  });

  // T-055: the photo no longer takes every touch. It lets the page scroll (touch-action: pan-y); a front is picked and a
  // tile point placed on a TAP (finger up without moving, not taken over by a scroll), never on the finger's first
  // contact. Only a touch that starts on a tile point (its 44 px target, touch-action: none) is held: it drags the point.
  const svg = useRef<SVGSVGElement>(null);
  const [box, setBox] = useState<{ w: number; h: number } | null>(null);
  useEffect(() => {
    const el = svg.current;
    if (!el) return;
    const ro = new ResizeObserver(() => { const r = el.getBoundingClientRect(); setBox({ w: r.width, h: r.height }); });
    ro.observe(el);
    return () => ro.disconnect();
  }, [pm]);
  // T-065: on a sideways phone the photo box's height comes from the room between the real bars (core
  // sidewaysBoxHeight; quote.css uses it there), so a corner point's target fits on every phone height. Only a scroller
  // whose own height does not follow its content is measured (no loop through the box's own height).
  const [room, setRoom] = useState(0);
  useEffect(() => {
    const sc = svg.current?.closest('.content');
    if (!(sc instanceof HTMLElement)) return;
    const ro = new ResizeObserver(() => setRoom(getComputedStyle(sc).overflowY === 'visible' ? 0 : sc.clientHeight));
    ro.observe(sc);
    return () => ro.disconnect();
  }, [pm]);
  // T-067 (owner's eye, T-060 note 1): when the tile marking starts, the photo comes back into view, smoothly and once
  // (on an upright phone "Mark a tile" sits under the photo, so the photo had scrolled off the top). Nothing moves when
  // it is already whole in view, and nothing moves again while marking. Done after the tap has settled (an inch box's
  // fraction-key room goes on the next tick, T-060).
  const marked = useRef(false);
  useEffect(() => {
    const on = marking !== null;
    const start = on && !marked.current;
    marked.current = on;
    if (!start) return;
    let frame = 0;
    const timer = setTimeout(() => {
      frame = requestAnimationFrame(() => {
        const cv = svg.current?.closest('section');
        if (!cv) return;
        const calm = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
        cv.scrollIntoView({ block: 'nearest', inline: 'nearest', behavior: calm ? 'auto' : 'smooth' });
      });
    }, 0);
    return () => { clearTimeout(timer); cancelAnimationFrame(frame); };
  }, [marking]);
  const shown: Pt[] = marking ?? (sc?.tile ? [sc.tile.a, sc.tile.b] : []);
  const [drag, setDrag] = useState<{ i: number; p: Pt } | null>(null);
  const press = useRef<{ id: number; at: Pt; front: string | null; grab: { i: number; off: Pt } | null } | null>(null);
  const pts = drag ? shown.map((p, i) => (i === drag.i ? drag.p : p)) : shown;
  // T-054: a pen hovering over the photo while the tile is marked shows where it would land (no offset from the tip)
  const [hover, setHover] = useState<Pt | null>(null);
  // T-053: pinch-zoom and pan inside the photo (core/zoom.ts). Not zoomed, one finger still scrolls the page (T-055);
  // zoomed, one finger pans the photo (the box takes the touch: touch-action none) and the page scrolls from outside it.
  const frame: Frame | null = useMemo(() => (pm && box ? { imgW: pm.w, imgH: pm.h, boxW: box.w, boxH: box.h } : null), [pm, box]);
  const zm = useZoom(frame);
  const view = zm.view;
  const fitK = frame ? fitOf(frame).scale : 0;   // T-152: screen px per photo px at fit (the front numbers' size)

  /** The touch in the photo box (screen px) and the photo's view there. */
  function where(e: PointerEvent<HTMLDivElement>): { at: Pt; v: View } {
    const r = svg.current!.getBoundingClientRect();
    return { at: [e.clientX - r.left, e.clientY - r.top] as Pt, v: zm.view ?? fitView(pm!.w, pm!.h, r.width, r.height, 0) };
  }

  function tap(at: Pt, front: string | null) {
    if (!pm || !svg.current) return;
    const r = svg.current.getBoundingClientRect();
    const p = toImage(zm.view ?? fitView(pm.w, pm.h, r.width, r.height, 0), at);
    if (marking && !measured) { setMarking(null); return; }   // the width was cleared while marking: step 2 is shut again
    if (marking) {
      const next = [...marking, p];
      if (next.length === 2) { setScale({ tile: { a: next[0]!, b: next[1]!, mm: sc?.tile?.mm || tileMm || 0 } }); setMarking(null); }
      else setMarking(next);
      return;
    }
    if (front) setScale({ frontId: front });
  }

  function down(e: PointerEvent<HTMLDivElement>) {
    setHover(null);
    if (!pm || !svg.current || (e.pointerType === 'mouse' && e.button !== 0)) return;   // T-053: a second finger (not primary) may pinch
    const { at, v } = where(e);
    if (press.current?.grab) return;                              // a point is being dragged: other fingers do nothing
    const i = pickPoint(v, shown, at);
    const front = (e.target as Element).getAttribute('data-front');
    if (i !== null && e.isPrimary && zm.count() === 0) {       // a second finger on a point pinches
      // a point is pressed: this pointer is ours until it is lifted (the page does not scroll: the target has touch-action none)
      e.currentTarget.setPointerCapture(e.pointerId);
      press.current = { id: e.pointerId, at, front, grab: { i, off: grabOffset(v, shown[i]!, at) } };
      setDrag({ i, p: shown[i]! });
      return;
    }
    const k = zm.down(e.pointerId, at);
    // T-053: a second finger = a pinch (no tap); zoomed, the finger is held for the pan
    if (k !== 'none') e.currentTarget.setPointerCapture(e.pointerId);
    press.current = k === 'pinch' ? null : { id: e.pointerId, at, front, grab: null };
  }
  function move(e: PointerEvent<HTMLDivElement>) {
    const pr = press.current;
    if (!pm || !svg.current) return;
    if (!pr && e.pointerType === 'pen' && e.buttons === 0) {
      const { at, v } = where(e);
      setHover(marking ? toImage(v, at) : null);
      return;
    }
    if (pr?.grab) {
      if (pr.id !== e.pointerId) return;
      const { at, v } = where(e);
      setDrag({ i: pr.grab.i, p: dragTo(v, at, pr.grab.off, pm.w, pm.h) });
      return;
    }
    const { at } = where(e);
    if (zm.move(e.pointerId, at)) { press.current = null; return; }   // a pinch or a pan: no tap
    if (!pr || pr.id !== e.pointerId) return;
    if (!isTap(pr.at, at)) press.current = null;                  // a scroll or a swipe: no tap
  }
  function up(e: PointerEvent<HTMLDivElement>) {
    const pr = press.current;
    zm.up(e.pointerId);
    if (pr && pr.id !== e.pointerId) return;                      // another finger of a pinch: the press stays
    press.current = null;
    if (!pr || !pm) return;
    const { at, v } = where(e);
    if (!pr.grab) { if (isTap(pr.at, at)) tap(at, pr.front); return; }
    setDrag(null);
    // a tap on a placed point while marking the tile places the next point there (the two may lie close together)
    if (marking && marking.length < 2 && isTap(pr.at, at)) { tap(at, null); return; }
    // T-054 r2: a point pressed and lifted without moving is not saved again
    if (at[0] === pr.at[0] && at[1] === pr.at[1]) return;
    const p = dragTo(v, at, pr.grab.off, pm.w, pm.h);
    if (marking) setMarking(marking.map((q, i) => (i === pr.grab!.i ? p : q)));
    else if (sc?.tile) setScale({ tile: { ...sc.tile, [pr.grab.i ? 'b' : 'a']: p } });
  }
  function cancel(e: PointerEvent<HTMLDivElement>) { zm.up(e.pointerId); press.current = null; setDrag(null); }

  /** T-054: the tile point marker – a thin cross with a gap at the exact point (no dot hiding the tile seam): a dark
   * edge under a light core, so it reads on light and dark floors and the photo shows through. Sizes in screen px. */
  const cross = (p: Pt, k: number, key: string | number, extra?: Record<string, string>, cls = 'tile-x') => {
    const arms = crossArms(p, k);
    return (
      <g key={key} className={cls} {...extra}>
        {arms.map(([a, b], j) => <line key={`e${j}`} x1={a[0]} y1={a[1]} x2={b[0]} y2={b[1]} className="tile-x-edge" vectorEffect="non-scaling-stroke" />)}
        {arms.map(([a, b], j) => <line key={`c${j}`} x1={a[0]} y1={a[1]} x2={b[0]} y2={b[1]} className="tile-x-core" vectorEffect="non-scaling-stroke" />)}
      </g>
    );
  };
  const tl = view && !marking && pts.length === 2 ? trimLine(pts[0]!, pts[1]!, (CROSS_GAP + CROSS_ARM) / view.scale) : null;
  const lp = view && box && drag ? loupe(view, drag.p, box.w, box.h) : null;

  return (
    <>
      <div className="content">
        {maps.length > 1 && (
          <div className="hstack tabs" role="tablist">
            {maps.map((m) => (
              <button key={m.photo} type="button" role="tab" aria-selected={m.photo === pm?.photo} className={`chip chip-tap${m.photo === pm?.photo ? ' on' : ''}`}
                onClick={() => { setPhoto(m.photo); setMarking(null); }}>
                {t('shell.photo', { n: photoNo.get(m.photo) ?? 0 })}{q.scales[m.photo] ? ' ✓' : ''}</button>
            ))}
          </div>
        )}
        {!pm ? <div className="banner banner-info"><div className="banner-text">{t('quote.scale.noMap')}</div></div> : (
          <div className="qgrid">
            <section className="cv cv-zoom" aria-label={t('quote.scale.photoAria', { n: maps.indexOf(pm) + 1 })}>
              <div className={`scale-wrap${zm.zoomed ? ' zoomed' : ''}`} data-zoomed={zm.zoomed ? 'true' : undefined} onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={cancel} onPointerLeave={() => setHover(null)}>
              <svg ref={svg} className="scale-svg" style={{ ...(room ? { '--side-h': `${sidewaysBoxHeight(room)}px` } : {}), '--ph-ar': `${pm.w} / ${pm.h}` } as CSSProperties} viewBox={(view && box ? viewBoxOf(view, box.w, box.h) : [0, 0, pm.w, pm.h]).join(' ')} preserveAspectRatio="xMidYMid meet">
                {img.url && <image href={img.url} x={0} y={0} width={pm.w} height={pm.h} />}
                {[...qs].map(([id, qd]) => {
                  const l = labels.get(id);
                  if (!l || l.kind === 'other') return null;
                  const on = sc?.frontId === id;
                  return <polygon key={id} data-front={id} points={qd.map((p) => p.join(',')).join(' ')}
                    className={on ? 'fr on' : 'fr'} vectorEffect="non-scaling-stroke" />;
                })}
                {[...qs].map(([id, qd]) => {
                  const l = labels.get(id);
                  if (!l || l.kind === 'other') return null;
                  const fs = labelFontSize(pm.w, pm.h, fitK);   // T-152: never under 16 px on screen
                  // T-054 r2: the label moves off a tile cross (the point stays where it is)
                  const c = view && pts.length ? labelClear(centroid(qd), pts, view.scale, fs, labelText(t, l, id).length) : centroid(qd);
                  return <text key={`t${id}`} x={c[0]} y={c[1] + fs / 3} fontSize={fs} className="fr-label"
                    direction={l.gid !== undefined ? 'ltr' : undefined}><SvgFrontName l={l} /></text>;
                })}
                {tl && <line x1={tl[0][0]} y1={tl[0][1]} x2={tl[1][0]} y2={tl[1][1]} className="tile-ln" vectorEffect="non-scaling-stroke" />}
                {view && pts.map((p, i) => cross(p, view.scale, i, { 'data-tile-cross': String(i) }))}
                {view && hover && !drag && cross(hover, view.scale, 'hover', { 'data-tile-hover': '' })}
              </svg>
              {/* T-055: each tile point's touch target (44 px, invisible): a touch that starts here drags the point */}
              {view && pts.map((p, i) => {
                const q = toScreen(view, p);
                return <div key={i} className="tile-handle" aria-hidden="true" data-tile-handle={i} data-at={`${p[0].toFixed(2)},${p[1].toFixed(2)}`}
                  style={{ left: q[0] - HANDLE_R, top: q[1] - HANDLE_R, width: 2 * HANDLE_R, height: 2 * HANDLE_R }} />;
              })}
              {/* T-054: the magnifier while a point is dragged (3 × the photo as drawn, clear of the finger) */}
              {lp && img.url && drag && (
                <div className="loupe" data-loupe="" aria-hidden="true" style={{ left: lp.left, top: lp.top, width: lp.size, height: lp.size }}>
                  <svg viewBox={lp.view.join(' ')} width={lp.size} height={lp.size}>
                    <image href={img.url} x={0} y={0} width={pm.w} height={pm.h} />
                    {cross(drag.p, lp.size / lp.view[2], 'l', undefined, 'tile-x loupe-x')}
                  </svg>
                </div>)}
              </div>
              {/* T-053 r3: the label and the zoom buttons sit in bands of the frame, outside the photo box (N1, N2) */}
              <ZoomButtons zoom={zm} />
              <span className="chip chip-est tag">{t('label.preview')}</span>
            </section>

            <aside className="vstack">
              <div className="card vstack">
                <h2>{t('quote.scale.title')}</h2>
                {/* T-040 item 2: each step has a plain heading; the tile (step 2) stays locked, with the reason, until a
                    front is chosen and its real width typed. T-043 (A1): no how-to lines under the headings; the lock
                    reason is a short status only */}
                <div className="hstack" style={{ alignItems: 'flex-start' }} data-scale-step="1"><span className="step-n">1</span>
                  <div className="vstack" style={{ gap: 8, flex: 1 }}>
                    <h3 className="step-h">{t('quote.scale.step1')}</h3>
                    <span>{sc?.frontId ? t('quote.scale.selected', { label: selLabel }) : t('quote.scale.none')}</span>
                    {sc?.frontId && <label className="field"><span>{widthLabel}</span>
                      {units === 'in'
                        ? <InchField label={widthLabel} value={sc.widthMm || null} onChange={(v) => setScale({ widthMm: v ?? 0 })} />
                        : <NumField label={widthLabel} unit={t('quote.mm')} step="int" width={96}
                          value={sc.widthMm || null} onChange={(v) => setScale({ widthMm: v ?? 0 })} />}</label>}
                  </div>
                </div>
                <div className={`hstack${measured ? '' : ' step-locked'}`} style={{ alignItems: 'flex-start' }} data-scale-step="2"
                  data-locked={measured ? undefined : 'true'}><span className="step-n opt">{measured ? '2' : <Lock size={16} aria-hidden="true" />}</span>
                  <fieldset className="vstack step-set" style={{ gap: 8, flex: 1 }} disabled={!measured} aria-describedby={measured ? undefined : 'tile-locked'}>
                    <h3 className="step-h">{t('quote.scale.step2')} <span className="muted">{t('quote.scale.optional')}</span></h3>
                    {!measured && <span id="tile-locked" className="muted" role="status">{t('quote.scale.step2Locked')}</span>}
                    {/* T-043 FIX 2: the tile box has a visible label too, so the inch box shows its unit like the width box */}
                    <label className="field" data-scale-tile=""><span>{tileLabel}</span>
                      {units === 'in'
                        ? <InchField label={tileLabel} value={sc?.tile?.mm || tileMm}
                          onChange={(v) => { setTileMm(v); if (sc?.tile) setScale({ tile: { ...sc.tile, mm: v ?? 0 } }); }} />
                        : <NumField label={tileLabel} unit={t('quote.mm')} step="int" width={72}
                          value={sc?.tile?.mm || tileMm} onChange={(v) => { setTileMm(v); if (sc?.tile) setScale({ tile: { ...sc.tile, mm: v ?? 0 } }); }} />}</label>
                    <div className="hstack">
                      <button type="button" className={`chip chip-tap${marking || sc?.tile ? ' on' : ''}`} disabled={!measured}
                        aria-pressed={!!marking} onClick={() => setMarking(marking ? null : [])}>
                        <Grid2x2 size={18} />{marking ? t('quote.scale.tilePoints', { n: marking.length }) : sc?.tile ? t('quote.scale.tileMarked') : t('quote.scale.markTile')}</button>
                      <button type="button" className="btn btn-outline" disabled={!sc?.tile} onClick={() => { setMarking(null); setScale({ tile: null }); }}>{t('quote.scale.noTiles')}</button>
                    </div>
                  </fieldset>
                </div>
              </div>

              {tc && !tc.agree && (
                <div className="banner banner-warn" role="status"><AlertTriangle size={20} />
                  <div className="banner-text vstack" style={{ gap: 8 }}>
                    <b>{t('quote.scale.disagree')}</b>
                    <span>{units === 'in'
                      ? t('quote.scale.byTilesIn', { label: selLabel, a: `\u2066${sz.size(tc.byTile, lang)}\u2069`, b: `\u2066${sz.size(tc.byWidth, lang)}\u2069` })
                      : t('quote.scale.byTiles', { label: selLabel, a: f.mm(tc.byTile), b: f.mm(tc.byWidth) })}</span>
                    <div className="hstack">
                      <button type="button" className="btn btn-outline" onClick={() => setScale({ tile: null })}>{t('quote.scale.useWidth', { label: selLabel })}</button>
                      <button type="button" className="btn btn-outline" onClick={() => sc && pm && setScale(tileWidth(sc, pm.map))}>{t('quote.scale.useTiles')}</button>
                      <button type="button" className="btn btn-outline" onClick={() => { setScale({ tile: null }); setMarking([]); }}>{t('quote.scale.again')}</button>
                    </div>
                  </div>
                </div>
              )}

              <div className="card res">
                <span className="muted">{t('quote.scale.result')}</span><span>{ratio ? (units === 'in' ? t('quote.scale.pxPerIn', { n: f.ratio(MM_PER_IN / ratio) }) : t('quote.scale.mmPerPx', { n: f.ratio(ratio) })) : '—'}</span>
                <span className="muted">{t('quote.scale.area')}</span>
                <span>{area !== null ? <><span className="estv wh" dir={i18n.dir()} data-scale-area="">≈ {f.area(area)}</span> {t(`quote.unit.${s.areaUnit}`)} <span className="chip chip-est">{t('quote.estSize')}</span></> : '—'}</span>
                <span className="muted">{t('quote.scale.photos')}</span><span className="num" dir="ltr" data-scale-count="">{all.scaled.length} / {maps.length}</span>
              </div>
            </aside>
          </div>
        )}
      </div>
      <ActionBar>
        <button type="button" aria-label={t('quote.scale.backMap')} className="btn btn-outline btn-lg" disabled={!pm} onClick={() => pm && go({ name: 'editor', job, photo: pm.photo })}>
          <ArrowLeft size={20} className="rtl-flip" /><span className="hide-phone">{t('quote.scale.backMap')}</span></button>
        <span className="spacer" />
        {measurer
          ? <button type="button" className="btn btn-primary btn-lg" onClick={() => go({ name: 'quote', job, step: 'measure' })}><RulerIcon size={20} />{t('quote.flow.measure')}</button>
          : <button type="button" className="btn btn-primary btn-lg" disabled={!all.scaled.length}
            onClick={() => go({ name: 'quote', job, step: 'price' })}><Coins size={20} />{t('quote.scale.next')}</button>}
      </ActionBar>
    </>
  );
}
