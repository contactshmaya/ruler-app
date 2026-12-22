// Email-code login (owner 2026-11-28). The fake login (local work and local builds only, never production) takes any
// 6 digits; it carries no on-screen developer label (owner's eye 12-16, A3).
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useStore } from 'zustand';
import { AuthError, authErrorFrom, loginErrorText, type Session } from '../../core/auth';
import { auth, shellStore } from './deps';
import { TopBar } from './parts';

export default function Login({ onDone }: { onDone: (s: Session) => void }) {
  const { t } = useTranslation();
  const [email, setEmail] = useState('');
  const [code, setCode] = useState('');
  const [sent, setSent] = useState(false);
  const [busy, setBusy] = useState(false);
  // T-030: why the login ended (not invited) or that the account was deleted; cleared by the next login try
  const note = useStore(shellStore, (x) => x.loginNote);
  const [err, setErr] = useState<AuthError | null>(note && 'error' in note ? new AuthError(note.error) : null);
  const info = note && 'info' in note ? note.info : null;

  async function run(f: () => Promise<void>) {
    setBusy(true); setErr(null); shellStore.getState().setLoginNote(null);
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
          <label className="field"><span>{t('login.email')}</span>
            <input className="input" type="email" autoComplete="email" inputMode="email" dir="ltr" value={email} disabled={sent}
              onChange={(e) => setEmail(e.target.value)} required /></label>
          {/* T-040: why a code – shown before it is sent */}
          {!sent && <p className="muted login-why" data-testid="login-why">{t('login.why')}</p>}
          {sent && <label className="field"><span>{t('login.code')}</span>
            <input className="input num" autoComplete="one-time-code" inputMode="numeric" dir="ltr" value={code} autoFocus
              onChange={(e) => setCode(e.target.value)} required /></label>}
          {info && <div className="banner banner-info" role="status" data-login-note={info}><span className="banner-text">{t(info === 'deleted' ? 'login.notice.deleted' : 'login.notice.deletedDeviceLeft')}</span></div>}
          {err && <div className="banner banner-err" role="alert"><span className="banner-text">{(({ key, params }) => t(key, params))(loginErrorText(err))}</span></div>}
          <button type="submit" className="btn btn-primary btn-lg" disabled={busy}>{t(sent ? 'login.verify' : 'login.send')}</button>
          {sent && <button type="button" className="btn btn-outline" disabled={busy} onClick={() => { setSent(false); setCode(''); }}>{t('login.otherEmail')}</button>}
        </form>
      </div>
    </>
  );
}
