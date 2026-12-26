// @NATIVE_MIGRATION gesture: a fixed full-screen layer with Pointer Events (pointer capture, getBoundingClientRect, ResizeObserver) feeding the zoom maths in core/zoom.ts through ui/zoom.tsx, Escape key to close; native: a Modal with react-native-gesture-handler Pinch + Pan feeding the same core functions.
// T-115: the simulator's before / after in full screen, so a phone can enlarge the result (owner's demo notes). Two
// fingers pinch, one finger pans once zoomed, a double tap zooms in one step (or back to the whole picture), + / − /
// whole-picture buttons; the slider under the picture keeps working (same position as the small view). All maths in
// core (zoom.ts, simWait.ts dividerFraction); this file only draws.
import { useEffect, useMemo, useRef, useState, type PointerEvent } from 'react';
import { useTranslation } from 'react-i18next';
import { Maximize, Minus, Plus, X } from 'lucide-react';
import type { Pt } from '../../core/schema';
import { isTap } from '../../core/scalePoints';
import { dividerFraction } from '../../core/simWait';
import { isDoubleTap, ZOOM_MAX, type Frame } from '../../core/zoom';
import { useZoom } from '../zoom';
import { TurnHint } from '../TurnHint';

export function SimFull(p: {
  before: string; after: string | null; rtl: boolean; pos: number; setPos: (n: number) => void;
  beforeText: string; afterText: string; label: string; onClose: () => void;
}) {
  const { t } = useTranslation();
  const stage = useRef<HTMLDivElement>(null);
  const [box, setBox] = useState<{ w: number; h: number } | null>(null);
  const [nat, setNat] = useState<{ w: number; h: number } | null>(null);
  useEffect(() => {
    const el = stage.current;
    if (!el) return;
    const ro = new ResizeObserver(() => { const w = el.clientWidth, h = el.clientHeight; setBox(w && h ? { w, h } : null); });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  useEffect(() => {
    const k = (e: KeyboardEvent) => { if (e.key === 'Escape') p.onClose(); };
    window.addEventListener('keydown', k);
    return () => window.removeEventListener('keydown', k);
  }, [p.onClose]);   // eslint-disable-line react-hooks/exhaustive-deps

  const frame: Frame | null = useMemo(() => (box && nat ? { imgW: nat.w, imgH: nat.h, boxW: box.w, boxH: box.h } : null), [box, nat]);
  const zm = useZoom(frame);
  const v = zm.view;
  const press = useRef<{ id: number; at: Pt } | null>(null);
  const lastTap = useRef<{ t: number; at: Pt } | null>(null);
  const at = (e: PointerEvent<HTMLDivElement>): Pt => {
    const r = stage.current!.getBoundingClientRect();
    return [e.clientX - r.left, e.clientY - r.top];
  };
  function down(e: PointerEvent<HTMLDivElement>) {
    if ((e.target as Element).closest('button') || (e.pointerType === 'mouse' && e.button !== 0)) return;
    const a = at(e);
    const k = zm.down(e.pointerId, a);
    e.currentTarget.setPointerCapture(e.pointerId);
    press.current = k === 'pinch' ? null : { id: e.pointerId, at: a };
  }
  function move(e: PointerEvent<HTMLDivElement>) {
    const a = at(e);
    if (zm.move(e.pointerId, a)) { press.current = null; return; }
    const pr = press.current;
    if (pr && pr.id === e.pointerId && !isTap(pr.at, a)) press.current = null;
  }
  function up(e: PointerEvent<HTMLDivElement>) {
    zm.up(e.pointerId);
    const pr = press.current;
    if (!pr || pr.id !== e.pointerId) return;
    press.current = null;
    const a = at(e);
    if (!isTap(pr.at, a)) return;
    if (isDoubleTap(lastTap.current, e.timeStamp, a)) {
      lastTap.current = null;
      if (zm.zoomed) zm.fit(); else zm.inAt(a);
    } else lastTap.current = { t: e.timeStamp, at: a };
  }
  function cancel(e: PointerEvent<HTMLDivElement>) { zm.up(e.pointerId); press.current = null; }

  const divX = v && nat ? v.tx + dividerFraction(p.pos, p.rtl) * nat.w * v.scale : null;
  const zbtn = 'inline-grid h-11 w-11 place-items-center rounded-lg bg-white/90 text-[#1B1A18] disabled:opacity-45';
  return (
    <div role="dialog" aria-modal="true" aria-label={t('sim.result.fullTitle')} data-testid="sim-full"
      className="fixed inset-0 z-50 flex flex-col bg-black text-white"
      style={{ height: '100dvh', overscrollBehavior: 'none', paddingTop: 'env(safe-area-inset-top)', paddingBottom: 'env(safe-area-inset-bottom)',
        paddingInlineStart: 'env(safe-area-inset-left)', paddingInlineEnd: 'env(safe-area-inset-right)' }}>
      <div className="flex min-h-14 items-center gap-2 px-2">
        <span className="rounded bg-white/15 px-2 py-0.5 text-xs" data-testid="sim-full-before-label">{p.beforeText}</span>
        {p.after && <span className="rounded bg-white/15 px-2 py-0.5 text-xs">{p.afterText}</span>}
        <button type="button" onClick={p.onClose} aria-label={t('sim.result.close')} title={t('sim.result.close')} data-testid="sim-full-close"
          className="ms-auto inline-grid h-11 w-11 place-items-center rounded-lg bg-white/15"><X size={24} /></button>
      </div>
      {/* T-122 (D-277): upright phone only, closable, a row of its own above the picture (never over it; upright, the
          picture is as wide as the screen, so the row costs it no size) */}
      <TurnHint dark className="px-2 pb-1" />
      <div ref={stage} dir="ltr" className="relative min-h-0 flex-1 overflow-hidden select-none" style={{ touchAction: 'none' }}
        data-testid="sim-full-stage" data-zoom={zm.level.toFixed(2)}
        onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={cancel}>
        <div className="absolute start-0 top-0" data-testid="sim-full-picture"
          style={{ width: nat?.w ?? 0, height: nat?.h ?? 0, transformOrigin: '0 0', visibility: v ? 'visible' : 'hidden',
            transform: v ? `translate(${v.tx}px, ${v.ty}px) scale(${v.scale})` : undefined }}>
          <img src={p.before} alt={p.beforeText} draggable={false} className="block h-full w-full max-w-none"
            onLoad={(e) => setNat({ w: e.currentTarget.naturalWidth, h: e.currentTarget.naturalHeight })} />
          {p.after && <img src={p.after} alt={p.afterText} draggable={false} data-testid="sim-full-after" className="absolute inset-0 block h-full w-full max-w-none"
            style={{ clipPath: p.rtl ? `inset(0 ${p.pos}% 0 0)` : `inset(0 0 0 ${p.pos}%)` }} />}
        </div>
        {p.after && divX !== null && v && nat && (
          <div className="pointer-events-none absolute w-0.5 bg-white shadow" data-testid="sim-full-divider"
            style={{ left: divX - 1, top: Math.max(0, v.ty), height: Math.min(box?.h ?? 0, v.ty + nat.h * v.scale) - Math.max(0, v.ty) }} />
        )}
        <div className="absolute end-2 bottom-2 flex gap-1 rounded-xl bg-black/55 p-0.5" role="group" style={{ touchAction: 'manipulation' }}>
          <button type="button" className={zbtn} aria-label={t('zoom.in')} title={t('zoom.in')} data-testid="sim-full-in"
            disabled={zm.level >= ZOOM_MAX - 1e-6} onClick={() => zm.step(1)}><Plus size={22} /></button>
          <button type="button" className={zbtn} aria-label={t('zoom.out')} title={t('zoom.out')} data-testid="sim-full-out"
            disabled={!zm.zoomed} onClick={() => zm.step(-1)}><Minus size={22} /></button>
          <button type="button" className={zbtn} aria-label={t('zoom.fit')} title={t('zoom.fit')} data-testid="sim-full-fit"
            disabled={!zm.zoomed} onClick={() => zm.fit()}><Maximize size={20} /></button>
        </div>
      </div>
      {p.after && (
        <div dir={p.rtl ? 'rtl' : 'ltr'} className="px-4 py-1">
          <input type="range" min={0} max={100} value={p.pos} aria-label={p.label} data-testid="sim-full-slider"
            onChange={(e) => p.setPos(Number(e.target.value))} className="h-11 w-full accent-white" />
        </div>
      )}
    </div>
  );
}
