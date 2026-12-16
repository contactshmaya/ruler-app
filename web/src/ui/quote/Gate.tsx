// The price-screen gate: a code pad (or a plain confirm, settings). No text explains what is behind it (D-131).
// "Forgot" ends the login: after the email login the carpenter sets a new code (the customer can't do that).
import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Delete } from 'lucide-react';
import { pinOk, PIN_LENGTH, type GateMode } from '../../core/quoteFlow';
import { shellStore } from '../shell/deps';
import { quoteBackend } from './deps';

export default function Gate({ mode, onOpen, onCancel }: { mode: GateMode; onOpen: () => void; onCancel: () => void }) {
  const { t } = useTranslation();
  const [hasPin, setHasPin] = useState<boolean | null>(null);
  const [pin, setPin] = useState('');
  const [first, setFirst] = useState<string | null>(null);   // new code: the first entry, waiting for the repeat
  const [wrong, setWrong] = useState(false);
  useEffect(() => { if (mode === 'pin') void quoteBackend.hasPin().then(setHasPin); }, [mode]);

  async function full(p: string) {
    if (!pinOk(p)) return;
    if (hasPin) {
      if (await quoteBackend.checkPin(p)) onOpen();
      else { setWrong(true); setPin(''); }
      return;
    }
    if (first === null) { setFirst(p); setPin(''); return; }
    if (first === p) { await quoteBackend.setPin(p); onOpen(); return; }
    setWrong(true); setFirst(null); setPin('');
  }

  function press(d: string) {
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
              <button type="button" className="btn btn-primary btn-lg" onClick={onOpen}>{t('quote.gate.continue')}</button>
            </div>
          </>
        ) : hasPin === null ? <span className="spin" /> : (
          <>
            <h2 id="gate-t">{hasPin ? t('quote.gate.title') : first === null ? t('quote.gate.newTitle') : t('quote.gate.again')}</h2>
            <div className={`pin-dots${wrong ? ' wrong' : ''}`} role="img" aria-label={t('quote.gate.dots', { n: pin.length, max: PIN_LENGTH })}>
              {Array.from({ length: PIN_LENGTH }, (_, i) => <i key={i} className={i < pin.length ? 'f' : ''} />)}
            </div>
            <div className="pin-msg" role="status">{wrong ? t('quote.gate.wrong') : ''}</div>
            <div className="pinpad" role="group" aria-label={t('quote.gate.pad')}>
              {['1', '2', '3', '4', '5', '6', '7', '8', '9'].map((d) => (
                <button key={d} type="button" onClick={() => press(d)}>{d}</button>
              ))}
              <span />
              <button type="button" onClick={() => press('0')}>0</button>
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
