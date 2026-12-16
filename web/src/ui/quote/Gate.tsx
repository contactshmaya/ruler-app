// The gate of the protected screens: a code pad (or a plain confirm for the price screen, settings). No text explains
// what is behind it (D-131). "Forgot" ends the login: after the email login the carpenter sets a new code (the customer
// can't do that). After PIN_FREE_TRIES wrong codes the pad shuts for a growing wait (core/quoteFlow pinWaitMs).
// fresh: set a new code (twice) even if one exists — only after the old code was given (settings, change the code).
import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Delete } from 'lucide-react';
import { pinOk, PIN_LENGTH, type GateMode } from '../../core/quoteFlow';
import { useFmt } from './common';
import { shellStore } from '../shell/deps';
import { quoteBackend } from './deps';

export default function Gate({ mode, onOpen, onCancel, fresh }: {
  mode: GateMode; onOpen: (how: 'pin' | 'confirm') => void; onCancel: () => void; fresh?: boolean;
}) {
  const { t } = useTranslation();
  const f = useFmt();
  const [hasPin, setHasPin] = useState<boolean | null>(null);
  const [wait, setWait] = useState(0);   // ms the pad stays shut
  const [pin, setPin] = useState('');
  const [first, setFirst] = useState<string | null>(null);   // new code: the first entry, waiting for the repeat
  const [wrong, setWrong] = useState(false);
  useEffect(() => {
    if (mode !== 'pin') return;
    if (fresh) setHasPin(false); else void quoteBackend.hasPin().then(setHasPin);
    void quoteBackend.pinWait().then(setWait);
  }, [mode, fresh]);
  useEffect(() => {   // count the wait down once a second
    if (!wait) return;
    const id = setTimeout(() => setWait((w) => Math.max(0, w - 1000)), Math.min(1000, wait));
    return () => clearTimeout(id);
  }, [wait]);

  async function full(p: string) {
    if (!pinOk(p)) return;
    if (hasPin) {
      const r = await quoteBackend.checkPin(p);
      if (r.ok) onOpen('pin');
      else { setWrong(true); setPin(''); setWait(r.waitMs); }
      return;
    }
    if (first === null) { setFirst(p); setPin(''); return; }
    if (first === p) { await quoteBackend.setPin(p); onOpen('pin'); return; }
    setWrong(true); setFirst(null); setPin('');
  }

  function press(d: string) {
    if (wait) return;
    setWrong(false);
    const p = (pin + d).slice(0, PIN_LENGTH);
    setPin(p);
    if (p.length === PIN_LENGTH) void full(p);
  }

  async function forgot() {
    await quoteBackend.clearPin();
    shellStore.setState({ refusal: { at: 'project', reason: 'AUTH_REQUIRED' } });   // the shell goes back to the login
  }

  return (
    <div className="scrim" role="dialog" aria-modal="true" aria-labelledby="gate-t">
      <div className="dialog dlg-gate">
        {mode === 'confirm' ? (
          <>
            <h2 id="gate-t">{t('quote.gate.title')}</h2>
            <div className="hstack" style={{ justifyContent: 'center' }}>
              <button type="button" className="btn btn-outline btn-lg" onClick={onCancel}>{t('quote.gate.cancel')}</button>
              <button type="button" className="btn btn-primary btn-lg" onClick={() => onOpen('confirm')}>{t('quote.gate.continue')}</button>
            </div>
          </>
        ) : hasPin === null ? <span className="spin" /> : (
          <>
            <h2 id="gate-t">{hasPin ? t('quote.gate.title') : first === null ? t('quote.gate.newTitle') : t('quote.gate.again')}</h2>
            <div className={`pin-dots${wrong ? ' wrong' : ''}`} role="img" aria-label={t('quote.gate.dots', { n: pin.length, max: PIN_LENGTH })}>
              {Array.from({ length: PIN_LENGTH }, (_, i) => <i key={i} className={i < pin.length ? 'f' : ''} />)}
            </div>
            <div className="pin-msg" role="status">{wait ? t('quote.gate.wait', { s: f.whole(Math.ceil(wait / 1000)) }) : wrong ? t('quote.gate.wrong') : ''}</div>
            <div className="pinpad" role="group" aria-label={t('quote.gate.pad')}>
              {['1', '2', '3', '4', '5', '6', '7', '8', '9'].map((d) => (
                <button key={d} type="button" disabled={!!wait} onClick={() => press(d)}>{d}</button>
              ))}
              <span />
              <button type="button" disabled={!!wait} onClick={() => press('0')}>0</button>
              <button type="button" aria-label={t('quote.gate.del')} onClick={() => { setWrong(false); setPin(pin.slice(0, -1)); }}><Delete size={24} /></button>
            </div>
            <div className="hstack" style={{ justifyContent: 'center' }}>
              <button type="button" className="btn btn-outline" onClick={onCancel}>{t('quote.gate.cancel')}</button>
              {hasPin && <button type="button" className="btn btn-outline" onClick={() => void forgot()}>{t('quote.gate.forgot')}</button>}
            </div>
          </>
        )}
      </div>
    </div>
  );
}
