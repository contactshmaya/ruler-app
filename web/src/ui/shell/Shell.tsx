// The cloud app (/app): login, then the job screens by route. Light UI; the editor keeps its dark canvas.
import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useStore } from 'zustand';
import { currentRoute, onRoute } from '../../adapters/nav';
import type { Session } from '../../core/auth';
import { isLoginReason, type Route } from '../../core/shell';
import { auth, shellStore } from './deps';
import EditorRoute from './EditorRoute';
import { Jobs, NewJob } from './Jobs';
import Login from './Login';
import Photos from './Photos';
import Preview from './Preview';
import Processing from './Processing';
import { LimitNotice } from './parts';
import QuoteRoute from '../quote/QuoteRoute';
import QuoteSettings from '../quote/Settings';
import CodeSetup from '../quote/CodeSetup';
import { clearMeasurer } from '../quote/measurer';
import './shell.css';

export default function Shell() {
  const { t } = useTranslation();
  const [session, setSession] = useState<Session | null | undefined>(undefined);
  const [route, setRoute] = useState<Route>(currentRoute);
  const refusal = useStore(shellStore, (x) => x.refusal);
  const [justIn, setJustIn] = useState(false);   // the email login just finished in this visit: first-login setup

  useEffect(() => onRoute(setRoute), []);
  // measurer mode (D-131) ends when the job's quote screens are left (another job's quote screens included)
  useEffect(() => { if (route.name !== 'quote') clearMeasurer(); }, [route]);
  useEffect(() => { auth.session().then(setSession, () => setSession(null)); }, []);
  // the engine refused the login (expired, invalid): back to the login screen; the work is on the server
  useEffect(() => {
    if (refusal && isLoginReason(refusal.reason)) { void auth.signOut(); setSession(null); shellStore.getState().clearRefusal(); }
  }, [refusal]);

  // D-149: the daily quota is read ($0) at login and on every screen change; the notice shows once when few are left
  useEffect(() => {
    if (session) void shellStore.getState().loadLimits();
    else shellStore.setState({ limits: null, userId: null, limitWarn: null });   // logged out: nothing of that login stays
  }, [session, route]);

  if (route.name === 'editor' && session) return <EditorRoute key={route.photo} job={route.job} photo={route.photo} />;
  return (
    <div className="shell">
      {session === undefined ? <div className="content muted">{t('shell.loading')}</div>
        : !session ? <Login onDone={(s) => { setSession(s); setJustIn(true); }} />
        : justIn ? <CodeSetup onDone={() => setJustIn(false)} />
        : route.name === 'jobs' ? <Jobs onSignOut={() => setSession(null)} />
        : route.name === 'newJob' ? <NewJob />
        : route.name === 'photos' ? <Photos key={route.job} job={route.job} />
        : route.name === 'processing' ? <Processing key={route.job} job={route.job} />
        : route.name === 'preview' ? <Preview key={route.photo} job={route.job} photo={route.photo} />
        : route.name === 'quote' ? <QuoteRoute key={route.job} job={route.job} step={route.step} />
        : route.name === 'quoteSettings' ? <QuoteSettings />
        : null}
      {session && !justIn && <LimitNotice />}
    </div>
  );
}
