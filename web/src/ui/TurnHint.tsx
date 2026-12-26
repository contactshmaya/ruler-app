// T-122 (D-277): a small, closable line on an upright phone: turn it sideways for a bigger picture. Shown on the sim
// result, its full-screen view and the carpenter's preview. Never a block or an overlay over the picture, never on a
// tablet; closed once = closed for this visit on every screen. Orientation and the visit flag: adapters/orientation.ts;
// the rule: core/summary.ts showTurnHint.
import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { RotateCw, X } from 'lucide-react';
import { onViewport, turnHint, viewport } from '../adapters/orientation';
import { showTurnHint } from '../core/summary';

export function useTurnHint(): { show: boolean; close: () => void } {
  const [show, setShow] = useState(() => showTurnHint(viewport(), turnHint.closed()));
  useEffect(() => {
    const check = () => setShow(showTurnHint(viewport(), turnHint.closed()));
    check();
    const a = onViewport(check), b = turnHint.onChange(check);
    return () => { a(); b(); };
  }, []);
  return { show, close: turnHint.close };
}

/** The hint itself (drawn only when shown). `dark`: on the black full-screen view. */
export function TurnHintView({ onClose, dark = false }: { onClose: () => void; dark?: boolean }) {
  const { t } = useTranslation();
  return (
    <div role="note" data-testid="turn-hint"
      className={`no-print flex min-w-0 items-center gap-2 rounded-full ps-3 text-sm ${dark ? 'bg-white/15 text-white' : 'border border-black/10 bg-white text-[#1B1A18]'}`}>
      <RotateCw size={16} aria-hidden="true" className="shrink-0" />
      <span className="min-w-0 flex-1 leading-tight">{t('turnHint.text')}</span>
      <button type="button" onClick={onClose} aria-label={t('turnHint.close')} title={t('turnHint.close')} data-testid="turn-hint-close"
        className="inline-grid h-11 w-11 shrink-0 place-items-center rounded-full"><X size={18} aria-hidden="true" /></button>
    </div>
  );
}

export function TurnHint({ dark = false, className = '' }: { dark?: boolean; className?: string }) {
  const h = useTurnHint();
  if (!h.show) return null;
  return <div className={className}><TurnHintView dark={dark} onClose={h.close} /></div>;
}
