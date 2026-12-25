// @NATIVE_MIGRATION navigation: document "visibilitychange" re-checks the login when the app comes to the front (T-056); native: AppState "active".
// The cloud app (/app): login, then the job screens by route. Light UI; the editor keeps its dark canvas.
import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useStore } from 'zustand';
import { currentRoute, go, onRoute } from '../../adapters/nav';
import { noteLogin } from '../../adapters/storage';
import { flushFeedback } from '../../adapters/feedback';
import type { Session } from '../../core/auth';
import { loginEnd, type Route } from '../../core/shell';
import { auth, shellStore } from './deps';
import EditorRoute from './EditorRoute';
import { Jobs, NewJob } from './Jobs';
import Login from './Login';
import CountryPick from './CountryPick';
import Photos from './Photos';
import Preview from './Preview';
import Processing from './Processing';
import Kitchen from './Kitchen';
import { LimitNotice } from './parts';
import QuoteRoute from '../quote/QuoteRoute';
import QuoteSettings from '../quote/Settings';
import CodeSetup from '../quote/CodeSetup';
import { clearMeasurerAtLogin, setMeasurerUser, syncMeasurer, useMeasurerLock } from '../quote/measurer';
import { forgetOpenQuoteHere } from '../quote/deps';
import './shell.css';

export default function Shell() {
  const { t } = useTranslation();
  const [session, setSession] = useState<Session | null | undefined>(undefined);
  const [route, setRoute] = useState<Route>(currentRoute);
  const refusal = useStore(shellStore, (x) => x.refusal);
  const account = useStore(shellStore, (x) => x.account);
  const country = useStore(shellStore, (x) => x.country);
  const loginNote = useStore(shellStore, (x) => x.loginNote);
  const [justIn, setJustIn] = useState(false);   // the email login just finished in this visit: first-login setup

  const measuring = useMeasurerLock();
  // the route drawn first is handed in: a change between the first draw and this subscription still reaches the screen
  useEffect(() => onRoute(setRoute, route), []);   // eslint-disable-line react-hooks/exhaustive-deps
  // measurer mode (D-131, D-146) is a device lock per login: a route change never ends it, it only re-reads the
  // device store (another tab may have turned it on). Only the carpenter's code (EndMeasuring) or the login's end does.
  useEffect(() => { syncMeasurer(); }, [route]);
  useEffect(() => { if (session !== undefined) setMeasurerUser(session?.userId ?? null); }, [session]);
  // T-035 item 1: every login is this device's last login; quotes saved after a login ended move back to that account
  useEffect(() => { if (session) noteLogin(session.userId); }, [session]);
  // T-047: feedback notes still on this device (written offline, or before notes could be sent) go at app start / login
  useEffect(() => { if (session) void flushFeedback(session.userId); }, [session]);
  // no pricing settings in measurer mode: back to the job list
  useEffect(() => { if (measuring && route.name === 'quoteSettings') go({ name: 'jobs' }); }, [measuring, route]);
  useEffect(() => { auth.session().then(setSession, () => setSession(null)); }, []);
  // T-056: no job, photo or price screen without a valid login. The login is checked again on every screen change and
  // when the app comes back to the front; gone (expired and not renewed, signed out in another tab) → the login screen
  // at once, the screen's data leaves memory, and after the email login the app is back on the same screen (the route
  // is kept) with the account's price code (on the engine, no second setup).
  useEffect(() => {
    if (!session) return;
    const recheck = () => {
      void auth.session().then((s) => { if (!s || s.userId !== session.userId) setSession(s ?? null); }, () => setSession(null));
    };
    recheck();
    const onFront = () => { if (document.visibilityState === 'visible') recheck(); };
    document.addEventListener('visibilitychange', onFront);
    return () => document.removeEventListener('visibilitychange', onFront);
  }, [session, route]);
  // the engine refused the login (expired, invalid): back to the login screen; the work is on the server.
  // T-030: a login that is not invited (pilot invite only) ends the same way, and the login screen says why.
  useEffect(() => {
    const end = refusal ? loginEnd(refusal.reason) : null;
    if (!end) return;
    void auth.signOut(); setSession(null); shellStore.getState().clearRefusal();
    if (end.notice) shellStore.getState().setLoginNote({ error: end.notice });
  }, [refusal]);
  // T-030: a login note appears only when the login ended (e.g. the account was deleted): back to the login screen
  useEffect(() => { if (loginNote) { setSession(null); go({ name: 'jobs' }); } }, [loginNote]);

  // D-149: the daily quota is read ($0) at login and on every screen change; the notice shows once when few are left
  useEffect(() => {
    if (session) void shellStore.getState().loadLimits();
    // T-056: the job list, the open job, its photos' maps, map jobs and previews leave memory too
    else shellStore.setState({ projects: null, photoCounts: {}, project: null, maps: {}, jobs: {}, unfinished: {}, previews: {}, busy: false,
      limits: null, userId: null, limitWarn: null, country: null, account: 'idle', tz: null, uploadsClosed: false });   // logged out: nothing of that login stays
  }, [session, route]);
  // D-201: no login (logged out, expired, ended, or opened without one): the open quote leaves memory; the device's
  // quotes stay whole under each login's own key prefix (shown again only to the same account)
  useEffect(() => { if (session === null) forgetOpenQuoteHere(); }, [session]);

  if (route.name === 'editor' && session) return <EditorRoute key={route.photo} job={route.job} photo={route.photo} />;
  return (
    <div className="shell">
      {session === undefined ? <div className="content muted">{t('shell.loading')}</div>
        : !session ? <Login onDone={(s) => { clearMeasurerAtLogin(); setSession(s); setJustIn(true); }} />
        // T-018: the account is read first (its country sets dates and the currency of new quotes); an account without
        // a country chooses it once. If the account can't be read the app still works (the language's home country).
        : account === 'idle' ? <div className="content muted">{t('shell.loading')}</div>
        : account === 'ready' && !country ? <CountryPick />
        : justIn ? <CodeSetup onDone={() => setJustIn(false)} />
        : route.name === 'jobs' ? <Jobs onSignOut={() => setSession(null)} />
        : route.name === 'newJob' ? <NewJob />
        : route.name === 'photos' ? <Photos key={route.job} job={route.job} />
        : route.name === 'processing' ? <Processing key={route.job} job={route.job} />
        : route.name === 'kitchen' ? <Kitchen key={route.job} job={route.job} />
        : route.name === 'preview' ? <Preview key={route.photo} job={route.job} photo={route.photo} />
        : route.name === 'quote' ? <QuoteRoute key={route.job} job={route.job} step={route.step} />
        : route.name === 'quoteSettings' ? (measuring ? null : <QuoteSettings />)
        : null}
      {session && !justIn && <LimitNotice />}
    </div>
  );
}
