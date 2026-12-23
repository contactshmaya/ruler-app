// The gate of the protected screens: a code pad (or a plain confirm for the price screen, settings). No text explains
// what is behind it (D-131). "Forgot" ends the login: after the email login the carpenter sets a new code (the customer
// can't do that). After PIN_FREE_TRIES wrong codes the pad shuts for a growing wait (core/quoteFlow pinWaitMs).
// fresh: set a new code (twice) — only right after the email login (CodeSetup) or after the old code (settings).
// With no code yet every gate is locked (also the plain confirm) and only offers the login (core gateView).
import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Delete } from 'lucide-react';
import { gateView, pinOk, PIN_LENGTH, type GateMode } from '../../core/quoteFlow';
import { useFmt } from './common';
import { shellStore } from '../shell/deps';
import { quoteBackend } from './deps';
import { isMeasuring, useMeasurerLock } from './measurer';

export default function Gate({ mode, onOpen, onCancel, fresh }: {
  mode: GateMode; onOpen: (how: 'pin' | 'confirm') => void; onCancel: () => void; fresh?: boolean;
}) {
  const { t } = useTranslation();
  const f = useFmt();
  const measuring = useMeasurerLock();
  const [hasPin, setHasPin] = useState<boolean | null>(null);
  const [wait, setWait] = useState(0);   // ms the pad stays shut
  const [pin, setPin] = useState('');
  const [first, setFirst] = useState<string | null>(null);   // new code: the first entry, waiting for the repeat
  const [wrong, setWrong] = useState(false);
  // T-056: the code lives on the engine per account; a refused login (expired …) goes to the email login, and the app
  // comes back to this screen after it (the shell keeps the route), with the account's code – no new one
  useEffect(() => {
    void quoteBackend.hasPin().then(setHasPin, toLogin);
    if (!fresh) void quoteBackend.pinWait().then(setWait, () => undefined);
  }, [fresh]);
  const view = hasPin === null ? null : gateView({ mode, hasPin, setting: !!fresh });
  useEffect(() => {   // count the wait down once a second
    if (!wait) return;
    const id = setTimeout(() => setWait((w) => Math.max(0, w - 1000)), Math.min(1000, wait));
    return () => clearTimeout(id);
  }, [wait]);

  async function full(p: string) {
    if (!pinOk(p)) return;
    if (view === 'enter') {
      let r;
      try { r = await quoteBackend.checkPin(p); } catch { toLogin(); return; }
      if (r.ok) onOpen('pin');
      else { setWrong(true); setPin(''); setWait(r.waitMs); }
      return;
    }
    if (view !== 'set') return;   // a code is never set from a locked gate
    if (first === null) { setFirst(p); setPin(''); return; }
    if (first === p) {
      try { await quoteBackend.setPin(p); } catch { setWrong(true); setFirst(null); setPin(''); return; }   // not kept: set again
      onOpen('pin'); return;
    }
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
    if (isMeasuring()) return;   // measurer mode: the code stays (T-016c)
    await quoteBackend.clearPin();
    toLogin();
  }

  /** Back to the email login; after it the carpenter sets the code (CodeSetup) if the account has none. */
  function toLogin() {
    shellStore.setState({ refusal: { at: 'project', reason: 'AUTH_REQUIRED' } });   // the shell goes back to the login
  }

  return (
    <div className="scrim" role="dialog" aria-modal="true" aria-labelledby="gate-t">
      <div className="dialog dlg-gate">
        {view === null ? <span className="spin" /> : view === 'locked' ? (
          <>
            <h2 id="gate-t">{t('quote.gate.lockedTitle')}</h2>
            <div className="hstack" style={{ justifyContent: 'center' }}>
              <button type="button" className="btn btn-outline btn-lg" onClick={onCancel}>{t('quote.gate.cancel')}</button>
              <button type="button" className="btn btn-primary btn-lg" onClick={toLogin}>{t('quote.gate.toSetup')}</button>
            </div>
          </>
        ) : view === 'confirm' ? (
          <>
            <h2 id="gate-t">{t('quote.gate.title')}</h2>
            <div className="hstack" style={{ justifyContent: 'center' }}>
              <button type="button" className="btn btn-outline btn-lg" onClick={onCancel}>{t('quote.gate.cancel')}</button>
              <button type="button" className="btn btn-primary btn-lg" onClick={() => onOpen('confirm')}>{t('quote.gate.continue')}</button>
            </div>
          </>
        ) : (
          <>
            <h2 id="gate-t">{view === 'enter' ? t('quote.gate.title') : first === null ? t('quote.gate.newTitle') : t('quote.gate.again')}</h2>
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
              {/* measurer mode: no "forgot" (it would wipe the carpenter's code); back after the code only (T-016c) */}
              {view === 'enter' && !measuring && <button type="button" className="btn btn-outline" onClick={() => void forgot()}>{t('quote.gate.forgot')}</button>}
            </div>
          </>
        )}
      </div>
    </div>
  );
}
