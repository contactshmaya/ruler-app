// Elevation (b): the editor's Openings mode inspector (design 2026-12-17 §2). One tap per option, each one undo step;
// "Same for N similar" copies in one step; "Confirm · next" walks the fronts in physical reading order.
// Every value and rule comes from core/openings.ts (no geometry here); every string from messages/{he,en}.json.
// Physical left / right: the opening grid and its icons never mirror in Hebrew (design §2.2).
import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Minus, Plus } from 'lucide-react';
import type { EditorActions, EditorState } from '../core/store';
import type { Front } from '../core/schema';
import { frontKind } from '../core/ops';
import {
  cupsOf, handleOf, hingeCount, isHinged, isSet, needsOpening, OPENING_GRID, openingAllowed, PLANNED, rowOfFront,
  similarFronts, type HandlePlace, type HandleType, type Opening, type SizeMm,
} from '../core/openings';

const HANDLE_TYPES: readonly HandleType[] = ['none', 'knob', 'bar', 'profile', 'push'];
const PLACES: readonly HandlePlace[] = ['top', 'middle', 'bottom'];

/** The same dashed apex as the PDF (apex = hinge side), on a 40 × 40 box. Drawing only. */
export function OpeningIcon({ o }: { o: Opening }) {
  const apex: Record<string, string> = {
    hinge_left: '34,4 6,20 34,36', hinge_right: '6,4 34,20 6,36', lift_up: '4,34 20,6 36,34', drop_down: '4,6 20,34 36,6',
  };
  return (
    <svg viewBox="0 0 40 40" width="34" height="34" aria-hidden="true">
      <rect x="3" y="3" width="34" height="34" rx="2" fill="none" stroke="currentColor" strokeWidth="2" />
      {apex[o] && <polyline points={apex[o]} fill="none" stroke="currentColor" strokeWidth="1.6" strokeDasharray="4 2.5" />}
      {o === 'drawer' && <line x1="9" y1="9" x2="31" y2="9" stroke="currentColor" strokeWidth="2" />}
      {o === 'fixed' && <line x1="10" y1="30" x2="30" y2="30" stroke="currentColor" strokeWidth="2" strokeDasharray="2 2" />}
    </svg>
  );
}

function Seg<T extends string>(p: { items: readonly T[]; value: T | null; label: (x: T) => string; onPick: (x: T) => void; name: string }) {
  return (
    <div role="radiogroup" aria-label={p.name} className="flex w-full overflow-hidden rounded-lg border border-slate-600">
      {p.items.map((x) => (
        <button key={x} type="button" role="radio" aria-checked={p.value === x} onClick={() => p.onPick(x)}
          className={`min-h-11 min-w-11 flex-1 px-1 text-xs font-medium ${p.value === x ? 'bg-amber-400 text-slate-900' : 'bg-slate-700 text-slate-100'}`}>
          {p.label(x)}
        </button>
      ))}
    </div>
  );
}

export interface OpeningsPanelProps {
  s: EditorState & EditorActions;
  idOf: (id: string) => string;
  /** mm per photo px from the job's scale (D-111), null without one: sizes and middle cups stay unknown. */
  mmPerPx: number | null;
  sizeOf: (f: Front) => SizeMm;
}

export default function OpeningsPanel({ s, idOf, mmPerPx, sizeOf }: OpeningsPanelProps) {
  const { t } = useTranslation();
  const [cupEdit, setCupEdit] = useState<{ i: number; text: string } | null>(null);
  const map = s.map;
  const front = map?.fronts.find((f) => f.id === s.selectedFront) ?? null;
  useEffect(() => setCupEdit(null), [s.selectedFront]);
  if (!map) return null;
  if (!front || !needsOpening(front) && !openingAllowed(front)) {
    return <p className="text-sm text-slate-300">{front ? t('openings.none') : t('openings.pick')}</p>;
  }
  const o = front.opening as Opening | undefined;
  const size = sizeOf(front);
  const row = rowOfFront(map, front.id);
  const similar = similarFronts(map, front.id, mmPerPx).length;
  const hinged = isHinged(o);
  const n = hinged ? hingeCount(front, size) : 0;
  const cups = hinged ? cupsOf(front, size, n) : [];
  const handle = handleOf(map, front, row);
  const set = isSet(front);
  const cupKey = { top: 'openings.hinges.cupTop', bottom: 'openings.hinges.cupBottom', left: 'openings.hinges.cupLeft', right: 'openings.hinges.cupRight' } as const;

  const saveCup = () => {
    if (!cupEdit) return;
    const mm = Number(cupEdit.text.replace(',', '.'));
    if (cupEdit.text.trim() && Number.isFinite(mm)) s.setCup(cupEdit.i, mm, size);
    setCupEdit(null);
  };

  return (
    <section className="flex flex-col gap-3 max-md:gap-2 md:portrait:max-xl:grid md:portrait:max-xl:grid-cols-3" aria-label={t('openings.mode.openings')}>
      {/* header: kind, row and the estimated (snapped) size; Guessed / Confirmed */}
      <div className="flex flex-wrap items-center gap-2 max-md:order-1 md:portrait:max-xl:col-span-3">
        <span className="font-semibold">{idOf(front.id)} · {t(`kind.${frontKind(front)}`)}</span>
        <span className={`rounded-full px-2 py-0.5 text-xs font-semibold ${set ? 'bg-emerald-700 text-white' : 'bg-amber-500 text-slate-900'}`}>
          {set ? t('openings.confirmed') : `? ${t('openings.guess')}`}
        </span>
        <span className="w-full text-xs text-slate-300 max-md:w-auto">
          {t(`openings.row.${row}`)}{size.w !== null && size.h !== null ? <> · <span>≈ <bdi dir="ltr">{size.w} × {size.h}</bdi> {t('openings.hinges.mm')}</span> · {t('openings.estimate')}</> : null}
        </span>
      </div>

      {/* opening: one tap sets it; physical order in both languages */}
      <div className="flex flex-col gap-1.5 max-md:order-2">
        <div className="text-sm font-medium max-md:hidden">{t('openings.opening.title')}</div>
        <div dir="ltr" role="radiogroup" aria-label={t('openings.opening.title')} className="grid grid-cols-3 gap-1.5 max-md:grid-cols-5">
          {OPENING_GRID.map((x) => {
            const planned = PLANNED.includes(x);
            return (
              <button key={x} type="button" role="radio" aria-checked={o === x} disabled={planned} onClick={() => s.setOpening(x)}
                className={`flex min-h-[72px] flex-col items-center justify-center gap-0.5 rounded-lg px-1 text-[11px] leading-tight font-medium
                  max-md:min-h-16 ${planned ? 'border border-dashed border-slate-500 text-slate-400 max-md:hidden' : o === x ? 'bg-amber-400 text-slate-900' : 'bg-slate-700 text-slate-100'}`}>
                <OpeningIcon o={x} />
                <span dir="auto">{t(`openings.opening.${x}`)}</span>
                {planned && <span className="text-[10px]">{t('openings.planned')}</span>}
              </button>
            );
          })}
        </div>
      </div>

      {/* hinges (doors with hinges, lift-ups) */}
      {hinged && (
        <div className="flex flex-col gap-1.5 max-md:order-4">
          <div className="flex items-center gap-2">
            <span className="text-sm font-medium">{t('openings.hinges.title')}</span>
            {front.hinges === undefined && <span className="rounded-full bg-slate-600 px-2 py-0.5 text-xs">{t('openings.hinges.byHeight')}</span>}
          </div>
          <div className="flex items-center gap-2">
            <button type="button" className="flex h-12 w-12 items-center justify-center rounded-lg bg-slate-700" aria-label={t('openings.hinges.fewer')}
              onClick={() => s.setHinges(n - 1, size)}><Minus size={20} /></button>
            <span className="min-w-8 text-center text-lg font-semibold" dir="ltr">{n}</span>
            <button type="button" className="flex h-12 w-12 items-center justify-center rounded-lg bg-slate-700" aria-label={t('openings.hinges.more')}
              onClick={() => s.setHinges(n + 1, size)}><Plus size={20} /></button>
          </div>
          {cups.map((c, i) => (
            <div key={i} className="flex items-center justify-between gap-2 text-sm">
              <span>{t(cupKey[c.edge], { n: i + 1 })}</span>
              {cupEdit?.i === i ? (
                <input autoFocus inputMode="decimal" className="min-h-11 w-20 rounded-lg bg-slate-800 px-2 text-end" dir="ltr"
                  value={cupEdit.text} onChange={(e) => setCupEdit({ i, text: e.target.value })} onBlur={saveCup}
                  onKeyDown={(e) => { if (e.key === 'Enter') saveCup(); if (e.key === 'Escape') setCupEdit(null); }}
                  aria-label={t(cupKey[c.edge], { n: i + 1 })} />
              ) : (
                <button type="button" disabled={c.mm === null && cups.some((x, j) => j !== i && x.mm === null)}
                  className="min-h-11 min-w-20 rounded-lg bg-slate-700 px-2 disabled:opacity-50"
                  onClick={() => setCupEdit({ i, text: c.mm === null ? '' : String(c.mm) })}>
                  <bdi>{c.mm === null ? '–' : c.mm}</bdi> {t('openings.hinges.mm')}
                </button>
              )}
            </div>
          ))}
        </div>
      )}

      {/* handle */}
      <div className="flex flex-col gap-1.5 max-md:order-5">
        <div className="text-sm font-medium">{t('openings.handle.title')}</div>
        <Seg name={t('openings.handle.title')} items={HANDLE_TYPES} value={handle?.type ?? null} label={(x) => t(`openings.handle.${x}`)}
          onPick={(x) => s.setHandle({ type: x })} />
        {(o === 'hinge_left' || o === 'hinge_right') && (handle?.type === 'bar' || handle?.type === 'knob') && (
          <Seg name={t('openings.handle.title')} items={PLACES} value={(handle?.place as HandlePlace | undefined) ?? null}
            label={(x) => t(`openings.handle.${x}`)} onPick={(x) => s.setHandle({ place: x })} />
        )}
      </div>

      {/* bulk and the walk */}
      <div className="flex gap-2 max-md:order-3 md:flex-col md:portrait:max-xl:col-span-3 md:portrait:max-xl:flex-row">
        <button type="button" disabled={!similar} onClick={() => s.sameForSimilar(mmPerPx)}
          className="min-h-12 flex-1 rounded-lg bg-slate-700 px-3 text-sm font-medium disabled:opacity-40">
          {t('openings.sameForSimilar', { n: similar })}
        </button>
        <button type="button" onClick={() => s.confirmNext()}
          className="min-h-14 flex-1 rounded-lg bg-blue-600 px-3 text-sm font-semibold text-white">
          {t('openings.confirmNext')}
        </button>
      </div>
    </section>
  );
}
