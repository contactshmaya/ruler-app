// T-073 / T-115: the simulator's before / after (moved out of SimApp.tsx for a unit test). Owner's eye T-115 r1: the
// full-screen button carries its word on the phone too, and a tap on the picture itself opens the full-screen view.
import { useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { Expand } from 'lucide-react';
import type { SimWait } from '../../core/simWait';
import { SimFull } from './SimFull';
import { FlashOverlay } from '../tapFlash';
import type { Pt } from '../../core/schema';

/** Before / after. `pos` = how much of the picture, from the reading start, shows "before". Left-to-right: before on
 * the left, after covers the right part. Hebrew (owner's eye F5): before on the right, after on the left, and the range
 * fills from the right. The picture itself is never mirrored. */
/** T-122 (D-276 b): `chips` = the chosen model and colour, shown under the picture (the full-screen view stays picture only). */
export function BeforeAfter({ before, after, label, beforeText, afterText, busy, wait, rtl, flash, chips }: { before: string; after: string | null; label: string; beforeText: string; afterText: string; busy?: string | null; wait?: SimWait | null; rtl: boolean; chips?: ReactNode;
  /** T-121: the fronts a swatch tap will paint, flashed over the picture (image px) */
  flash?: { quads: Pt[][]; width: number; height: number; still: boolean; key: string } | null }) {
  const { t } = useTranslation();
  const [pos, setPos] = useState(50);
  const [full, setFull] = useState(false);   // T-115: full screen with pinch-zoom (SimFull), same slider position
  // T-122 picture first: on an upright phone the picture runs edge to edge (the page's side margins go to the picture,
  // not the chrome); the slider, chips and buttons under it keep the margins
  return (
    <div dir={rtl ? 'rtl' : 'ltr'} className="relative mx-auto w-full select-none" data-testid="sim-before-after">
      <div className="relative w-full cursor-zoom-in overflow-hidden rounded-xl bg-black/5 pport:-mx-4 pport:w-[calc(100%+2rem)] pport:max-w-none pport:rounded-none" role="button" tabIndex={0} data-testid="sim-picture"
        aria-label={t('sim.result.full')} onClick={() => setFull(true)}
        onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); setFull(true); } }}>
        <img src={before} alt={beforeText} className="block h-auto max-h-[58dvh] w-full object-contain pland:max-h-[70dvh] big:landscape:max-h-[50dvh]" draggable={false} />
        {after && (
          <img src={after} alt={afterText} data-testid="sim-after" draggable={false}
            className="absolute inset-0 block h-full w-full object-contain" style={{ clipPath: rtl ? `inset(0 ${pos}% 0 0)` : `inset(0 0 0 ${pos}%)` }} />
        )}
        {flash && <FlashOverlay key={flash.key} quads={flash.quads} width={flash.width} height={flash.height} still={flash.still} />}
        {after && <div className="pointer-events-none absolute inset-y-0 w-0.5 bg-white shadow" data-testid="sim-divider" style={rtl ? { right: `${pos}%` } : { left: `${pos}%` }} />}
        <span className="absolute start-2 top-2 rounded bg-black/55 px-2 py-0.5 text-xs text-white" data-testid="sim-before-label">{beforeText}</span>
        {after && <span className="absolute end-2 top-2 rounded bg-black/55 px-2 py-0.5 text-xs text-white" data-testid="sim-after-label">{afterText}</span>}
        {busy && (
          <div className="absolute inset-x-0 bottom-0 flex flex-col gap-0.5 bg-black/60 px-3 py-2 text-center text-sm text-white" role="status" data-testid="sim-busy">
            <span>{busy}{wait && <> <span className="tabular-nums" data-testid="sim-busy-elapsed">{t(wait.elapsedKey, { time: wait.clock })}</span></>}</span>
            {wait && <span className="text-xs opacity-90" data-testid="sim-busy-line" data-phase={wait.line}>{t(wait.lineKey, wait.lineParams)}</span>}
          </div>
        )}
      </div>
      <div className="mt-1 flex items-center gap-2">
        {after
          ? <input type="range" min={0} max={100} value={pos} aria-label={label} data-testid="sim-slider"
            onChange={(e) => setPos(Number(e.target.value))}
            className="h-11 min-w-0 flex-1 accent-[var(--sim-primary)]" />
          : <span className="flex-1" />}
        <button type="button" onClick={() => setFull(true)} aria-label={t('sim.result.full')} title={t('sim.result.full')} data-testid="sim-full-open"
          className="inline-flex min-h-11 min-w-11 shrink-0 items-center justify-center gap-1 rounded-lg border border-[var(--sim-primary)] px-2 text-sm font-medium text-[var(--sim-primary)]">
          <Expand size={20} aria-hidden="true" /><span>{t('sim.result.full')}</span>
        </button>
      </div>
      {chips}
      {full && <SimFull before={before} after={after} rtl={rtl} pos={pos} setPos={setPos} beforeText={beforeText} afterText={afterText}
        label={label} onClose={() => setFull(false)} />}
    </div>
  );
}
