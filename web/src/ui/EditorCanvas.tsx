// @NATIVE_MIGRATION canvas: HTML canvas + Pointer Events + ResizeObserver + devicePixelRatio; native: Skia canvas + react-native-gesture-handler.
// Pointer handling only; hit tests, drag and zoom maths come from core/.
import { useEffect, useRef, useState } from 'react';
import { useStore } from 'zustand';
import { useTranslation } from 'react-i18next';
import type { EditorStore } from '../core/store';
import type { Line, Pt } from '../core/schema';
import { hitFront, hitLine } from '../core/geom';
import { grabMode, startDrag, type DragMode, type DragStart } from '../core/drag';
import { frameView, hitTolerance, panBy, pinch, startView, toImage, toScreen, zoomAt, type View } from '../core/view';
import { quads } from '../core/geom';
import type { MapSpec } from '../core/schema';
import { loadImage, type LoadedImage } from '../adapters/image';
import { pixelsFor } from './pixels';
import { draw } from './draw';
import { FlashOverlay } from './tapFlash';
import { paintTargets } from '../core/tapFlash';
import { movableFront } from '../core/ops';
import { glassHintOpen, glassOn, kindKey } from '../core/glass';
import { partsToCheck } from '../core/quote';
import { pairLabel, pairOf, sizePairs } from '../core/rules';

const TAP_SLOP = 6; // screen px: less movement than this = a tap

type Gesture =
  | { kind: 'none' }
  | { kind: 'pending'; start: Pt; line: { name: string; d: DragStart } | null; front: string | null }
  | { kind: 'drag'; d: DragStart; startImg: Pt; last: Pt }
  | { kind: 'move'; id: string; orig: MapSpec; startImg: Pt; last: Pt }   // a whole front with its own lines (I42)
  | { kind: 'pan'; last: Pt }
  | { kind: 'pinch'; a: Pt; b: Pt }
  | { kind: 'add'; p0: Pt; p1: Pt; start: Pt; last: Pt };

/** T-111 review: `readOnly` = look only (pan / zoom, no line or front is grabbed or selected); `onTap` gets a tap's
 * image point; `mark` = one spot drawn on the photo (image px); `zoom` = a zoom step from a button ({ n: counter, f: factor }). */
export interface CanvasReview { readOnly?: boolean; onTap?: (at: Pt) => void; mark?: Pt | null; zoom?: { n: number; f: number }; fitFronts?: boolean }

/** T-121: `flash` = a colour swatch was tapped: the fronts the colour paints flash in the selection amber over the
 * photo (screen px from the current view; `still` = reduced motion: an outline only). */
export default function EditorCanvas({ store, photoUrl, fitSignal, idOf = (id) => id, review, flash }:
  { store: EditorStore; photoUrl: string | null; fitSignal: number; idOf?: (id: string) => string; review?: CanvasReview; flash?: { key: string; still: boolean } | null }) {
  const readOnly = !!review?.readOnly;
  const wrap = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const [size, setSize] = useState({ w: 800, h: 600 });
  const [img, setImg] = useState<LoadedImage | null>(null);
  const [view, setView] = useState<View>({ scale: 1, tx: 0, ty: 0 });
  const viewRef = useRef(view);
  viewRef.current = view;
  const [addRect, setAddRect] = useState<[Pt, Pt] | null>(null);
  const [addPts, setAddPts] = useState<Pt[]>([]);     // corners tapped so far for a new front (image px)
  const [highlight, setHighlight] = useState<Set<string>>(new Set());
  // the line under the finger, shown from the moment of the press (before anything moves)
  // ext: the pressed piece before it moves (a shared line split at the finger is only that piece)
  const [grab, setGrab] = useState<{ name: string; at: Pt; mode: DragMode; ext: Line | null } | null>(null);
  const fitScale = useRef(1);
  const pointers = useRef(new Map<number, Pt>());
  const gesture = useRef<Gesture>({ kind: 'none' });

  const s = useStore(store);
  const { t } = useTranslation();

  // size
  useEffect(() => {
    const el = wrap.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setSize({ w: el.clientWidth, h: el.clientHeight }));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  // photo
  useEffect(() => {
    setImg(null);
    store.getState().setPhoto(null);
    if (!photoUrl) return;
    let alive = true;
    loadImage(photoUrl).then((i) => {
      if (!alive) return;
      setImg(i);
      store.getState().setPhoto({ w: i.width, h: i.height });
    }).catch(() => store.setState({ message: { code: 'error.photo' } }));
    return () => { alive = false; };
  }, [photoUrl, store]);

  // fit on new photo, resize or "fit" button
  // a size change alone (e.g. the top bar wrapping while "saving…" shows) refits only if the user hasn't zoomed or
  // panned since the last fit: their view is never thrown away by a layout change
  // T-111 r2: `review.fitFronts` = a new photo / kitchen on a phone starts on the cabinet area (core startView); the
  // "fit" / "whole photo" button always shows the whole photo
  const lastFit = useRef<{ img: LoadedImage | null; signal: number; view: View | null; kitchen: string | null; whole: boolean }>({ img: null, signal: fitSignal, view: null, kitchen: null, whole: false });   // the first fit is not a button press
  useEffect(() => {
    if (!img) return;
    const lf = lastFit.current;
    const st = store.getState();
    const signalled = lf.signal !== fitSignal;
    const forced = lf.img !== img || signalled || lf.kitchen !== st.kitchen;
    if (!forced && lf.view !== viewRef.current) return;
    // only the button's "whole photo" sticks through a later resize (the first fit can run before the real size is known)
    const byButton = signalled || (!forced && lf.whole);
    const pts = !byButton && review?.fitFronts && st.map ? [...quads(st.map).values()].flat() : null;
    const { view: v, fitScale: fs } = startView(img.width, img.height, size.w, size.h, pts);
    fitScale.current = fs;
    lastFit.current = { img, signal: fitSignal, view: v, kitchen: st.kitchen, whole: byButton };
    setView(v);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [img, size.w, size.h, fitSignal, s.kitchen]);

  // D-80 inspect: frame the selected front plus a margin (only when switched on or the selection changes, not on
  // every edit, so a drag never moves the view)
  useEffect(() => {
    const st = store.getState();
    if (!img || st.inspect === null || !st.selectedFront || !st.map) return;
    const q = quads(st.map).get(st.selectedFront);
    if (q) setView(frameView(q, st.inspect, size.w, size.h, fitScale.current));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [s.inspect, s.selectedFront, img, size.w, size.h]);

  // highlight: the selected line's move group
  function selectionHighlight() {
    const st = store.getState();
    if (st.selectedLine && st.map) {
      const d = startDrag(st.map, st.selectedLine, 0.5, st.rowMode, undefined, undefined, st.edgeOnly);
      setHighlight(new Set(d ? [...d.group.snap, ...d.group.follow] : [st.selectedLine]));
    } else setHighlight(new Set());
  }
  useEffect(() => {
    if (gesture.current.kind === 'drag') return;
    selectionHighlight();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [s.selectedLine, s.map, s.rowMode]);

  useEffect(() => { if (s.tool !== 'add') setAddPts([]); }, [s.tool]);

  // T-111: zoom buttons (the review screen) zoom round the middle of the canvas
  const zoomN = review?.zoom?.n ?? 0;
  useEffect(() => {
    if (!zoomN || !review?.zoom) return;
    const f = review.zoom.f;
    setView((v) => zoomAt(v, [size.w / 2, size.h / 2], f, fitScale.current));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [zoomN]);

  // draw
  useEffect(() => {
    const c = canvas.current;
    if (!c) return;
    const dpr = window.devicePixelRatio || 1;
    c.width = Math.round(size.w * dpr);
    c.height = Math.round(size.h * dpr);
    const ctx = c.getContext('2d');
    if (!ctx) return;
    const pairs = s.map ? sizePairs(s.map) : [];
    draw(ctx, size.w, size.h, dpr, {
      map: s.map, image: img?.source ?? null, view, selectedFront: s.selectedFront, highlight,
      active: grab?.name ?? s.selectedLine, grab, addPts,
      preview: s.preview, previewColor: s.previewColor, showLabels: !s.preview, addRect,
      focus: s.inspect !== null ? s.selectedFront : null,
      openBayPicked: s.selectedOpenBay,
      mark: review?.mark ?? null,
      photo: s.photo, toCheck: new Set(s.map ? partsToCheck(s.map, s.photo).map((x) => x.id) : []),
      code: (f) => idOf(f.id),
      label: (f) => {
        const p = pairOf(pairs, f.id);
        // T-024: included glass not "kept"; an engine hint adds « · glass?» (owner-eye r3 #6)
        const hint = glassOn() && glassHintOpen(f) ? ` · ${t('glass.hintTag')}` : '';
        // T-137: a part without a number (appliance, opening) is named by its kind alone – never "Fridge · Fridge"
        const name = idOf(f.id), kind = t(kindKey(f));
        return `${name === kind ? kind : `${name} · ${kind}`}${hint}${pairLabel(p, idOf)}`;  // T-164: «|» / «=» / «≈» (D-71 / D-73)
      },
    });
  }, [s.map, s.selectedFront, s.selectedOpenBay, s.selectedLine, s.preview, s.previewColor, s.photo, s.inspect, img, view, size, highlight, addRect, grab, addPts, t, idOf, review?.mark]);

  const local = (e: React.PointerEvent): Pt => {
    const r = canvas.current!.getBoundingClientRect();
    return [e.clientX - r.left, e.clientY - r.top];
  };

  function onDown(e: React.PointerEvent) {
    canvas.current!.setPointerCapture(e.pointerId);
    const p = local(e);
    pointers.current.set(e.pointerId, p);
    const st = store.getState();
    if (pointers.current.size === 2) {
      cancelDrag();
      const [a, b] = [...pointers.current.values()] as [Pt, Pt];
      gesture.current = { kind: 'pinch', a, b };
      return;
    }
    if (pointers.current.size > 2 || !st.map || st.busy) return;
    if (readOnly) { gesture.current = { kind: 'pending', start: p, line: null, front: null }; return; }   // T-111: look only
    const ip = toImage(view, p);
    // inspect: only the selected front's own lines can be grabbed (neighbours are shown, not touched)
    const focused = st.inspect !== null && st.selectedFront ? st.map.fronts.find((f) => f.id === st.selectedFront) : null;
    const hitMap: MapSpec = focused ? { ...st.map, fronts: [focused] } : st.map;
    if (st.tool === 'add') {
      gesture.current = { kind: 'add', p0: ip, p1: ip, start: p, last: p };
      return;
    }
    const line = st.tool === 'select' ? hitLine(hitMap, ip, hitTolerance(view)) : null;
    const front = hitFront(hitMap, ip);
    const tol = hitTolerance(view);
    const d0 = line ? startDrag(st.map, line.name, line.t, st.rowMode, 'shift', { p: ip, tol }, st.edgeOnly, st.selectedFront) : null;
    const d = d0 && { ...d0, mode: grabMode(d0.extent, ip, tol) };
    gesture.current = { kind: 'pending', start: p, line: line && d && { name: line.name, d }, front };
    if (line && d) {
      setHighlight(new Set([...d.group.snap, ...d.group.follow, line.name]));
      setGrab({ name: d.name, at: ip, mode: d.mode, ext: d.extent });
    }
  }

  function onMove(e: React.PointerEvent) {
    if (!pointers.current.has(e.pointerId)) return;
    const p = local(e);
    pointers.current.set(e.pointerId, p);
    const g = gesture.current;
    const st = store.getState();
    if (g.kind === 'pinch' && pointers.current.size >= 2) {
      const [a, b] = [...pointers.current.values()] as [Pt, Pt];
      setView((v) => pinch(v, g.a, g.b, a, b, fitScale.current));
      gesture.current = { kind: 'pinch', a, b };
    } else if (g.kind === 'pending') {
      if (Math.hypot(p[0] - g.start[0], p[1] - g.start[1]) < TAP_SLOP) return;
      if (g.line && st.map) {
        const d = g.line.d;
        setHighlight(new Set([...d.group.snap, ...d.group.follow]));
        gesture.current = { kind: 'drag', d, startImg: toImage(view, g.start), last: p };
        onMove(e);
        return;
      }
      if (!g.line && g.front && st.tool === 'select' && st.map && g.front === st.selectedFront && movableFront(st.map, g.front)) {
        gesture.current = { kind: 'move', id: g.front, orig: st.map, startImg: toImage(view, g.start), last: p };
        setGrab(null);
        onMove(e);
        return;
      }
      gesture.current = { kind: 'pan', last: g.start };
      setGrab(null);
      selectionHighlight();
      onMove(e);
    } else if (g.kind === 'drag') {
      const ip = toImage(view, p);
      st.previewDrag(g.d, [ip[0] - g.startImg[0], ip[1] - g.startImg[1]]);
      gesture.current = { ...g, last: p };
      setGrab((x) => x && { ...x, at: ip, ext: null });
    } else if (g.kind === 'move') {
      const ip = toImage(view, p);
      st.previewMove(g.id, g.orig, [ip[0] - g.startImg[0], ip[1] - g.startImg[1]]);
      gesture.current = { ...g, last: p };
    } else if (g.kind === 'pan') {
      setView((v) => panBy(v, p[0] - g.last[0], p[1] - g.last[1]));
      gesture.current = { kind: 'pan', last: p };
    } else if (g.kind === 'add') {
      const p1 = toImage(view, p);
      gesture.current = { ...g, p1, last: p };
      if (Math.hypot(p[0] - g.start[0], p[1] - g.start[1]) >= TAP_SLOP) setAddRect([g.p0, p1]);
    }
  }

  function cancelDrag() {
    const g = gesture.current;
    if (g.kind === 'drag') store.setState({ map: g.d.orig });
    if (g.kind === 'move') store.setState({ map: g.orig });
    setAddRect(null);
    setGrab(null);
    gesture.current = { kind: 'none' };
  }

  function onUp(e: React.PointerEvent) {
    pointers.current.delete(e.pointerId);
    const g = gesture.current;
    const st = store.getState();
    if (g.kind === 'pinch') {
      gesture.current = pointers.current.size ? { kind: 'pan', last: [...pointers.current.values()][0]! } : { kind: 'none' };
      return;
    }
    if (g.kind === 'drag') {
      const ip = toImage(view, g.last);
      void st.finishDrag(g.d, [ip[0] - g.startImg[0], ip[1] - g.startImg[1]]);
    } else if (g.kind === 'move') {
      const ip = toImage(view, g.last);
      st.finishMove(g.id, g.orig, [ip[0] - g.startImg[0], ip[1] - g.startImg[1]]);
    } else if (g.kind === 'pending' && readOnly) {
      review?.onTap?.(toImage(view, g.start));            // T-111: a tap on the photo (the "wrong" spot)
    } else if (g.kind === 'pending') {
      // a tap: join mode joins, otherwise select the front (or the line if outside every front)
      if (st.tool === 'join' && g.front) st.joinWith(g.front);
      else if (st.tool === 'behind' && g.front) st.behindOf(g.front);
      else if (st.tool === 'copy') st.copyTo(toImage(view, g.start), e.ctrlKey || e.shiftKey);   // one copy; Ctrl / Shift: keep copying
      else if (st.tool === 'like' && g.front) st.sizeLike(g.front);
      else if (st.tool === 'doors' && g.front) st.toggleCoverFront(g.front);   // T-149 "Which doors?"
      else if (st.tool === 'fill' && img) { const px = pixelsFor(img); if (px) st.fillAt(px, toImage(view, g.start)); }
      else if (g.front) st.selectFront(g.front);
      else if (g.line) st.selectLine(g.line.name);
      else if (st.inspect === null) st.selectFront(null);   // inspect: a tap beside the front keeps it selected
      if (st.tool === 'select' && g.line && g.front) st.selectLine(g.line.name);
    } else if (g.kind === 'add') {
      if (Math.hypot(g.last[0] - g.start[0], g.last[1] - g.start[1]) < TAP_SLOP) {
        // a tap = one corner; the 4th tap makes the front (corners near existing ones snap onto them)
        const pts = [...addPts, g.p0];
        if (pts.length < 4) setAddPts(pts);
        else {
          st.addCorners(pts, hitTolerance(view, 12));
          setAddPts([]);
        }
      } else {
        st.add(g.p0, g.p1);
        setAddPts([]);
      }
      setAddRect(null);
    }
    setGrab(null);
    gesture.current = { kind: 'none' };
  }

  function onWheel(e: React.WheelEvent) {
    const p = local(e as unknown as React.PointerEvent);
    setView((v) => zoomAt(v, p, Math.exp(-e.deltaY * 0.0015), fitScale.current));
  }

  return (
    <div ref={wrap} className="relative h-full w-full overflow-hidden">
      <canvas
        ref={canvas}
        className="editor-canvas"
        // the view state for tests and tools: 'loading' (no image yet), 'fit' (image decoded, the fitted view drawn),
        // 'moved' (zoomed / panned since) – T-033: the browser test waits for 'fit' instead of a fixed time
        data-open-bay-picked={s.selectedOpenBay ?? ''}   // T-160 r2: the picked open-bay box (drawn standing out)
        data-view={!img ? 'loading' : view === lastFit.current.view ? 'fit' : 'moved'}
        style={{ width: size.w, height: size.h, cursor: readOnly ? (review?.onTap ? 'crosshair' : 'grab') : s.tool === 'add' || s.tool === 'copy' || s.tool === 'fill' ? 'crosshair' : 'default' }}
        onPointerDown={onDown}
        onPointerMove={onMove}
        onPointerUp={onUp}
        onPointerCancel={(e) => { pointers.current.delete(e.pointerId); cancelDrag(); }}
        onWheel={onWheel}
      />
      {flash && s.map && <FlashOverlay key={flash.key} still={flash.still} width={size.w} height={size.h}
        quads={paintTargets(s.map).map((q) => q.map((p) => toScreen(view, p)))}
        style={{ inset: 'auto', top: 0, insetInlineStart: 0, width: size.w, height: size.h }} />}
    </div>
  );
}
