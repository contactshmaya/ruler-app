// @NATIVE_MIGRATION layout: IntersectionObserver + window.innerHeight pin Confirm · next only once the inspector fills the phone screen (F21); native: ScrollView onScroll + onLayout of the header.
// D-159: the inspector of the Quote's Openings tab (design 2026-12-17 §2, addendum 2026-12-18 §2 / §4), light quote
// theme. One tap per option, each one undo step; "Same for N similar" and "Use this handle on N fronts" copy in one
// step; "Confirm · next" walks the fronts in physical reading order. Sizes only, never money (D-146: the measurer uses it).
// Every value and rule comes from core/openings.ts (no geometry here); every string from messages/{he,en}.json.
// Physical left / right: the opening grid and its icons never mirror in Hebrew (design §2.2).
import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Minus, Plus } from 'lucide-react';
import type { EditorActions, EditorState } from '../../core/store';
import type { Front } from '../../core/schema';
import {
  cupsOf, handleOf, handlesNotSet, hingeCount, isHinged, isSet, needsOpening, OPENING_GRID, openingAllowed, PLANNED,
  rowOfFront, similarFronts, type HandlePlace, type HandleType, type Opening, type SizeMm,
} from '../../core/openings';
import { formatInches, sizeBoxText, sizeToSave, type Units } from '../../core/numbers';
import { useSizes } from './common';

const HANDLE_TYPES: readonly HandleType[] = ['none', 'knob', 'bar', 'profile', 'push'];
const PLACES: readonly HandlePlace[] = ['top', 'middle', 'bottom'];

/** The same dashed apex as the PDF (apex = hinge side), on a 40 × 40 box. Drawing only. */
export function OpeningIcon({ o }: { o: Opening }) {
  const apex: Record<string, string> = {
    hinge_left: '34,4 6,20 34,36', hinge_right: '6,4 34,20 6,36', lift_up: '4,34 20,6 36,34', drop_down: '4,6 20,34 36,6',
  };
  return (
    <svg viewBox="0 0 40 40" width="30" height="30" aria-hidden="true">
      <rect x="3" y="3" width="34" height="34" rx="2" fill="none" stroke="currentColor" strokeWidth="2" />
      {apex[o] && <polyline points={apex[o]} fill="none" stroke="currentColor" strokeWidth="1.6" strokeDasharray="4 2.5" />}
      {o === 'drawer' && <line x1="9" y1="9" x2="31" y2="9" stroke="currentColor" strokeWidth="2" />}
      {o === 'fixed' && <line x1="10" y1="30" x2="30" y2="30" stroke="currentColor" strokeWidth="2" strokeDasharray="2 2" />}
    </svg>
  );
}

/** Segmented choice; `value` null = nothing chosen (an unset handle: dashed outline). */
function Pick<T extends string>(p: { items: readonly T[]; value: T | null; label: (x: T) => string; onPick: (x: T) => void; name: string }) {
  return (
    <div role="radiogroup" aria-label={p.name} className={`seg op-seg${p.value === null ? ' unset' : ''}`}>
      {p.items.map((x) => (
        <button key={x} type="button" role="radio" aria-checked={p.value === x} className={p.value === x ? 'on' : ''}
          onClick={() => p.onPick(x)}>{p.label(x)}</button>
      ))}
    </div>
  );
}

/** A front's size as the Openings tab shows it: the measured one when typed on the sheet, else the estimate. */
export interface ShownSize extends SizeMm { measured: boolean }

export interface OpeningsPanelProps {
  s: EditorState & EditorActions;
  label: (id: string) => string;
  /** mm per photo px from the job's scale (D-111), null without one: "similar" then compares shares of the size. */
  mmPerPx: number | null;
  sizeOf: (f: Front) => ShownSize;
  /** T-020: the quote's units – hinge cup distances and sizes in inches on a US quote. */
  units: Units;
  /** "Use this handle on N fronts without one": the screen asks first, naming the count. */
  onHandleForAll: (n: number) => void;
}

export default function OpeningsPanel({ s, label, mmPerPx, sizeOf, onHandleForAll, units }: OpeningsPanelProps) {
  const { t, i18n } = useTranslation();
  const { sizeText } = useSizes(units);   // T-020: whole mm, or inches to 1/16
  const [cupEdit, setCupEdit] = useState<{ i: number; text: string } | null>(null);
  const map = s.map;
  const front = map?.fronts.find((f) => f.id === s.selectedFront) ?? null;
  useEffect(() => setCupEdit(null), [s.selectedFront]);
  // F21: on the phone Confirm · next is pinned only once the card fills the screen (its header scrolled out of view)
  const head = useRef<HTMLDivElement>(null);
  const [filled, setFilled] = useState(false);
  useEffect(() => {
    const el = head.current;
    if (!el || typeof IntersectionObserver === 'undefined') return;
    const io = new IntersectionObserver(([e]) => setFilled(!!e && !e.isIntersecting && e.boundingClientRect.bottom < window.innerHeight / 2));
    io.observe(el);
    return () => io.disconnect();
  }, []);
  if (!map) return null;
  if (!front || !needsOpening(front) && !openingAllowed(front)) {
    return <p className="help">{front ? t('openings.none') : t('openings.pick')}</p>;
  }
  const o = front.opening as Opening | undefined;
  const size = sizeOf(front);
  const row = rowOfFront(map, front.id);
  const similar = similarFronts(map, front.id, mmPerPx).length;
  const hinged = isHinged(o);
  const n = hinged ? hingeCount(front, size) : 0;
  const cups = hinged ? cupsOf(front, size, n) : [];
  const handle = handleOf(map, front, row);
  const without = front.handle ? handlesNotSet(map).filter((x) => x !== front.id).length : 0;
  const set = isSet(front);
  const mm = units === 'in' ? '' : t('openings.hinges.mm');   // T-020: an inch size carries its ″, no unit word
  // one text run in the page's direction: Hebrew reads «100 מ״מ» with the unit after the number (owner's eye F3)
  const withUnit = (v: number | string) => <span dir={i18n.dir()} className="mmv">{units === 'in' ? (typeof v === 'number' ? `\u2066${formatInches(v, i18n.language)}\u2069` : v) : `${v} ${mm}`}</span>;
  const cupKey = { top: 'openings.hinges.cupTop', bottom: 'openings.hinges.cupBottom', left: 'openings.hinges.cupLeft', right: 'openings.hinges.cupRight' } as const;

  const saveCup = () => {
    if (!cupEdit) return;
    if (units === 'in') {   // T-020: inches (23 5/8, 2-1/2, 3.5, 70mm); written only when the value changed
      const r = sizeToSave(cups[cupEdit.i]?.mm, cupEdit.text, 'in');
      if (r.write && r.mm !== null) s.setCup(cupEdit.i, r.mm, size);
      setCupEdit(null);
      return;
    }
    const v = Number(cupEdit.text.replace(',', '.'));
    if (cupEdit.text.trim() && Number.isFinite(v)) s.setCup(cupEdit.i, v, size);
    setCupEdit(null);
  };

  return (
    <section className={`op-panel${filled ? ' op-filled' : ''}`} aria-label={t('quote.flow.openings')}>
      {/* header: label, row and size (measured, else the estimate); Default (to check) / Confirmed */}
      <div className="op-head" ref={head}>
        <h2>{label(front.id)}</h2>
        <span className={`chip ${set ? 'chip-ok' : 'chip-warn'}`}>{set ? t('openings.confirmed') : t('openings.default')}</span>
        <span className="help op-size">
          {t(`openings.row.${row}`)}
          {size.w !== null && size.h !== null ? (
            <> · <span dir={i18n.dir()} className="op-wh">{sizeText(size.w, size.h, i18n.language, !size.measured)} {mm}</span>
              {' · '}{size.measured ? t('openings.measured') : t('openings.estimate')}</>
          ) : null}
        </span>
      </div>

      {/* opening: one tap sets it; physical order in both languages */}
      <div className="op-block op-open">
        <h3>{t('openings.opening.title')}</h3>
        <div dir="ltr" role="radiogroup" aria-label={t('openings.opening.title')} className="op-grid">
          {OPENING_GRID.map((x) => {
            const planned = PLANNED.includes(x);
            return (
              <button key={x} type="button" role="radio" aria-checked={o === x} disabled={planned} onClick={() => s.setOpening(x)}
                className={`op-btn${planned ? ' planned' : o === x ? (set ? ' on' : ' on guess') : ''}`}>
                <OpeningIcon o={x} />
                <span dir="auto">{t(`openings.opening.${x}`)}</span>
                {planned && <small>{t('openings.planned')}</small>}
              </button>
            );
          })}
        </div>
      </div>

      {/* hinges (doors with hinges, lift-ups) */}
      {hinged && (
        <div className="op-block op-hinges">
          <div className="hstack"><h3>{t('openings.hinges.title')}</h3>
            {front.hinges === undefined && <span className="chip chip-unset">{t('openings.hinges.byHeight')}</span>}</div>
          <div className="hstack">
            <button type="button" className="btn" aria-label={t('openings.hinges.fewer')} onClick={() => s.setHinges(n - 1, size)}><Minus size={20} /></button>
            <b className="op-n" dir="ltr">{n}</b>
            <button type="button" className="btn" aria-label={t('openings.hinges.more')} onClick={() => s.setHinges(n + 1, size)}><Plus size={20} /></button>
          </div>
          {cups.map((c, i) => (
            <div key={i} className="op-cup">
              <span>{t(cupKey[c.edge], { n: i + 1 })}</span>
              {cupEdit?.i === i ? (
                <input autoFocus inputMode="decimal" className="input op-cupin" dir="ltr"
                  value={cupEdit.text} onChange={(e) => setCupEdit({ i, text: e.target.value })} onBlur={saveCup}
                  onKeyDown={(e) => { if (e.key === 'Enter') saveCup(); if (e.key === 'Escape') setCupEdit(null); }}
                  aria-label={t(cupKey[c.edge], { n: i + 1 })} />
              ) : (
                <button type="button" className="btn op-cupv" disabled={c.mm === null && cups.some((x, j) => j !== i && x.mm === null)}
                  onClick={() => setCupEdit({ i, text: c.mm === null ? '' : units === 'in' ? sizeBoxText(c.mm, 'in') : String(c.mm) })}>{withUnit(c.mm === null ? '–' : c.mm)}</button>
              )}
            </div>
          ))}
        </div>
      )}

      {/* handle: never guessed (owner 2026-12-18); unset = no segment chosen, a grey dashed "Not set" chip */}
      <div className="op-block op-handle">
        <div className="hstack"><h3>{t('openings.handle.title')}</h3>
          {!handle && <span className="chip chip-unset">{t('openings.handle.notSet')}</span>}</div>
        <Pick name={t('openings.handle.title')} items={HANDLE_TYPES} value={handle?.type ?? null} label={(x) => t(`openings.handle.${x}`)}
          onPick={(x) => s.setHandle({ type: x })} />
        {(o === 'hinge_left' || o === 'hinge_right') && (handle?.type === 'bar' || handle?.type === 'knob') && (
          <Pick name={t('openings.handle.title')} items={PLACES} value={(handle?.place as HandlePlace | undefined) ?? null}
            label={(x) => t(`openings.handle.${x}`)} onPick={(x) => s.setHandle({ place: x })} />
        )}
        {without > 0 && (
          <button type="button" className="btn op-wide" onClick={() => onHandleForAll(without)}>{t('openings.handleForAll', { n: without })}</button>
        )}
      </div>

      {/* bulk and the walk */}
      <div className="op-block op-walk">
        <button type="button" className="btn op-wide" disabled={!similar} onClick={() => s.sameForSimilar(mmPerPx)}>
          {t('openings.sameForSimilar', { n: similar })}
        </button>
        <button type="button" className="btn btn-primary btn-lg op-wide" onClick={() => s.confirmNext()}>{t('openings.confirmNext')}</button>
      </div>
    </section>
  );
}
