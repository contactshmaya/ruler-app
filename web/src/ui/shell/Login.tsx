// Email-code login (owner 2026-11-28). The fake login (local work) takes any 6 digits; it is marked on the screen.
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { authErrorFrom, loginErrorText, type AuthError, type Session } from '../../core/auth';
import { auth } from './deps';
import { TopBar } from './parts';

export default function Login({ onDone }: { onDone: (s: Session) => void }) {
  const { t } = useTranslation();
  const [email, setEmail] = useState('');
  const [code, setCode] = useState('');
  const [sent, setSent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<AuthError | null>(null);

  async function run(f: () => Promise<void>) {
    setBusy(true); setErr(null);
    try { await f(); } catch (e) { setErr(authErrorFrom(e, sent ? 'verify' : 'send')); }
    setBusy(false);
  }

  return (
    <>
      <TopBar title={t('app.name')} screen="login" />
      <div className="content">
        <form className="card vstack login" onSubmit={(e) => {
          e.preventDefault();
          void run(async () => { if (!sent) { await auth.sendCode(email); setSent(true); } else onDone(await auth.verifyCode(email, code)); });
        }}>
          <h2>{t('login.title')}</h2>
          {auth.mode === 'fake' && <span className="chip chip-info" style={{ alignSelf: 'flex-start' }}>{t('login.fake')}</span>}
          <label className="field"><span>{t('login.email')}</span>
            <input className="input" type="email" autoComplete="email" inputMode="email" dir="ltr" value={email} disabled={sent}
              onChange={(e) => setEmail(e.target.value)} required /></label>
          {sent && <label className="field"><span>{t('login.code')}</span>
            <input className="input num" autoComplete="one-time-code" inputMode="numeric" dir="ltr" value={code} autoFocus
              onChange={(e) => setCode(e.target.value)} required /></label>}
          {err && <div className="banner banner-err" role="alert"><span className="banner-text">{(({ key, params }) => t(key, params))(loginErrorText(err))}</span></div>}
          <button type="submit" className="btn btn-primary btn-lg" disabled={busy}>{t(sent ? 'login.verify' : 'login.send')}</button>
          {sent && <button type="button" className="btn btn-outline" disabled={busy} onClick={() => { setSent(false); setCode(''); }}>{t('login.otherEmail')}</button>}
        </form>
      </div>
    </>
  );
}
