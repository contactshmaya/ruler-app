// T-123 (D-276 "Adopt 4"): one question per step, Previous / Skip / Next, and choices as a grid of pictures with a
// tick on the chosen one. Drawing only: the step logic is core/stepFlow.ts. Light card, logical properties (RTL).
import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { Check, ChevronLeft, ChevronRight } from 'lucide-react';

export function StepWizard({ n, of, title, children, canBack, canSkip, onBack, onSkip, onNext, nextLabel, busy, footNote, id }: {
  n: number; of: number; title: string; children: ReactNode; canBack: boolean; canSkip: boolean;
  onBack: () => void; onSkip: () => void; onNext: () => void; nextLabel?: string; busy?: boolean; footNote?: ReactNode; id: string;
}) {
  const { t } = useTranslation();
  return (
    <form className="wizard card" data-step={id} data-step-n={n} aria-labelledby={`wz-q-${id}`}
      onSubmit={(e) => { e.preventDefault(); if (!busy) onNext(); }}>
      <div className="wz-head">
        <span className="wz-count num" data-step-count="">{t('setup.stepOf', { n, of })}</span>
        <div className="wz-dots" aria-hidden="true">
          {Array.from({ length: of }, (_, i) => <i key={i} className={i < n ? 'on' : ''} />)}
        </div>
      </div>
      <h2 id={`wz-q-${id}`} className="wz-q">{title}</h2>
      <div className="wz-body">{children}</div>
      <div className="wz-foot">
        <button type="button" className="btn btn-outline btn-lg" disabled={!canBack || busy} onClick={onBack}>
          <ChevronLeft size={20} className="rtl-flip" aria-hidden />{t('setup.back')}</button>
        <span className="spacer" />
        {canSkip && <button type="button" className="btn btn-lg wz-skip" disabled={busy} onClick={onSkip}>{t('setup.skip')}</button>}
        <button type="submit" className="btn btn-primary btn-lg" disabled={busy}>
          {nextLabel ?? t('setup.next')}{!nextLabel && <ChevronRight size={20} className="rtl-flip" aria-hidden />}</button>
      </div>
      {footNote && <div className="wz-note">{footNote}</div>}
    </form>
  );
}

export interface GridOption<T extends string> { id: T; label: string; sub?: string; picture: ReactNode }

/** A grid of picture choices (two columns on a phone); the chosen one is outlined and carries a tick. */
export function ChoiceGrid<T extends string>({ value, options, onChange, label, testId }:
  { value: T | null; options: GridOption<T>[]; onChange: (v: T) => void; label: string; testId: string }) {
  return (
    <div className={`choice-grid n${options.length}`} role="radiogroup" aria-label={label} data-testid={testId}>
      {options.map((o) => {
        const on = o.id === value;
        return (
          <button key={o.id} type="button" role="radio" aria-checked={on} className={`choice${on ? ' on' : ''}`} data-choice={o.id}
            onClick={() => onChange(o.id)}>
            <span className="choice-pic">{o.picture}</span>
            <span className="choice-t">{o.label}</span>
            {o.sub && <span className="choice-s">{o.sub}</span>}
            {on && <span className="choice-tick" aria-hidden="true"><Check size={16} strokeWidth={3} /></span>}
          </button>
        );
      })}
    </div>
  );
}
