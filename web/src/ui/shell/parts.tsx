// Shared pieces of the app shell: top bar with feedback (D-101) on every screen, job step bar, reason banner (D-13),
// the one-time daily-limit notice (D-149), owner-only image (fetched with the login header).
import { useEffect, useRef, useState, type ReactNode } from 'react';
import { useStore } from 'zustand';
import { useTranslation } from 'react-i18next';
import { AlertTriangle, ArrowLeft, Clock, Languages, MessageSquare } from 'lucide-react';
import { fetchImageUrl, releaseImageUrl } from '../../adapters/authImage';
import { queueFeedback } from '../../adapters/feedback';
import { sendOnce } from '../../core/feedback';
import { go } from '../../adapters/nav';
import type { QuoteStep } from '../../core/quoteFlow';
import { formatTime } from '../../core/dates';
import { PHOTO_MAX, reasonText, type ReasonClock, type ReasonLike, type Unfinished } from '../../core/shell';
import { setLang, type Lang } from '../i18n';
import { useMeasurerLock } from '../quote/measurer';
import { client, shellStore } from './deps';

export function TopBar({ title, onBack, screen, context, children }:
  { title: string; onBack?: () => void; screen: string; context?: { job?: string; photo?: string }; children?: ReactNode }) {
  const { t, i18n } = useTranslation();
  const [fb, setFb] = useState<string | null>(null);
  const [toast, setToast] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const once = useRef(sendOnce()).current;   // T-057: one tap = one note, also before the screen redraws
  const lang = i18n.language as Lang;
  useEffect(() => {
    if (!toast) return;
    const id = setTimeout(() => setToast(null), 4000);
    return () => clearTimeout(id);
  }, [toast]);

  function openFeedback() {
    once.open();
    setBusy(false);
    setFb('');
  }

  function send() {
    if (!fb?.trim() || !once.start()) return;
    setBusy(true);
    // D-101: the job / photo is attached when there is one, never required; never a photo itself
    // T-057: the note is in the device outbox the moment queueFeedback returns, so the dialog closes at once (before
    // the network); the toast follows when the send settles (T-047: sent, or kept on this device with the reason)
    const { settled } = queueFeedback({ screen, text: fb, t: new Date().toISOString(),
      ...(context?.job ? { project_id: context.job } : {}), ...(context?.photo ? { photo_id: context.photo } : {}) });
    setFb(null);
    void settled.then((r) => setToast(r.state === 'sent' ? t('shell.feedback.sent')
      : r.state === 'refused' ? t(r.kept ? 'shell.feedback.refusedKept' : 'shell.feedback.refusedDropped')
      : r.reason === 'busy' ? (r.minutes !== undefined ? t('shell.feedback.queuedBusy', { minutes: r.minutes }) : t('shell.feedback.queuedBusyShort'))
      : r.reason === 'offline' ? t('shell.feedback.queuedOffline') : t('shell.feedback.queuedOther')),
    () => setToast(t('shell.feedback.queuedOther')));   // the note is in the outbox already: it goes later
  }

  return (
    <header className={`topbar no-select${children ? '' : ' one-row'}`}>
      {onBack && <button type="button" className="btn btn-outline" onClick={onBack} aria-label={t('shell.back')}>
        <ArrowLeft size={20} className="rtl-flip" /><span className="hide-phone">{t('shell.back')}</span></button>}
      <h1>{title}</h1>
      <span className="spacer" />
      {children}
      <button type="button" className="btn btn-outline" onClick={() => setLang(lang === 'he' ? 'en' : 'he')}>
        <Languages size={20} /><span>{t('lang.other')}</span></button>
      <button type="button" className="btn btn-outline" onClick={openFeedback} aria-label={t('feedback.button')}>
        <MessageSquare size={20} /><span className="hide-phone">{t('feedback.button')}</span></button>
      {fb !== null && (
        <div className="scrim" role="dialog" aria-modal="true" aria-label={t('feedback.title')}>
          <div className="dialog">
            <h2>{t('feedback.title')}</h2>
            <textarea className="input" autoFocus value={fb} maxLength={5000} onChange={(e) => setFb(e.target.value)} aria-label={t('feedback.title')} />
            <div className="hstack" style={{ justifyContent: 'flex-end' }}>
              <button type="button" className="btn btn-outline" onClick={() => setFb(null)}>{t('feedback.cancel')}</button>
              <button type="button" className="btn btn-primary" disabled={busy || !fb.trim()} aria-busy={busy} onClick={send}>{t('feedback.send')}</button>
            </div>
          </div>
        </div>
      )}
      {toast && <div className="toast" role="status">{toast}</div>}
    </header>
  );
}

export type Step = 'photos' | 'map' | 'kitchen' | 'preview' | 'quote';

/** `quoteStep`: where the job's quote step opens. Measurer mode (device lock, every screen): measuring, never a money
 * step (D-131, D-146). `openPhoto`: the photo the render step opens (T-041: the first mapped photo, core/photoPick). */
export function Stepper({ job, on, photos, openPhoto, quoteStep: wanted = 'price' }:
  { job: string; on: Step; photos: number; openPhoto?: string; quoteStep?: QuoteStep }) {
  const { t } = useTranslation();
  const quoteStep: QuoteStep = useMeasurerLock() ? 'measure' : wanted;
  const steps: { id: Step; go: () => void; ok: boolean }[] = [
    { id: 'photos', go: () => go({ name: 'photos', job }), ok: true },
    { id: 'map', go: () => go({ name: 'processing', job }), ok: photos > 0 },
    // T-042 P1: the whole kitchen, once a photo has a map (the kitchen is built from the maps)
    { id: 'kitchen', go: () => go({ name: 'kitchen', job }), ok: !!openPhoto },
    { id: 'preview', go: () => openPhoto && go({ name: 'preview', job, photo: openPhoto }), ok: !!openPhoto },
    { id: 'quote', go: () => go({ name: 'quote', job, step: quoteStep }), ok: !!openPhoto },
  ];
  return (
    <nav className="stepper no-select" aria-label={t('shell.steps.title')}>
      {steps.map((s, i) => (
        <button key={s.id} type="button" className={s.id === on ? 'on' : ''} disabled={!s.ok} aria-current={s.id === on ? 'step' : undefined} onClick={s.go}>
          <span className="n num">{i + 1}</span><span className="lbl">{t(`shell.steps.${s.id}`)}</span>
        </button>
      ))}
    </nav>
  );
}

/** T-030 item 10 (D-13): the account's clock for reset times: its country's time style (else the app language's) and the
 * profile's time zone (else the device's own). */
function useClock(): ReasonClock {
  const { i18n } = useTranslation();
  const country = useStore(shellStore, (x) => x.country);
  const tz = useStore(shellStore, (x) => x.tz);
  return { who: country ?? i18n.language, tz };
}

/** A refusal or outage: the exact reason, when it ends and what still works (one text per reason code). */
export function ReasonBanner({ r, extra, children }: { r: ReasonLike; extra?: Record<string, number>; children?: ReactNode }) {
  const { t } = useTranslation();
  const rt = reasonText(r, new Date(), extra, useClock());
  const limit = ['USER_DAILY', 'APP_DAILY', 'APP_MONTHLY', 'KILL', 'AUTO_MAP_OFF', 'RENDER_OFF', 'PHOTO_TOO_SMALL', 'UPLOAD_NOT_ALLOWED'].includes(r.reason);
  return (
    <div className={`banner ${limit ? 'banner-warn' : 'banner-err'}`} role={limit ? 'status' : 'alert'} data-reason={r.reason}>
      {limit ? <Clock size={20} /> : <AlertTriangle size={20} />}
      <div className="banner-text vstack" style={{ gap: 8 }}>
        <span>{t(rt.key, rt.params)}</span>
        {children}
      </div>
    </div>
  );
}

/** T-094: the automatic map came back unfinished (the agent ran out of time or stopped early): the map is kept, and
 * the carpenter is told plainly that it needs checking before the quote. r2: the flag stays (engine) until the
 * carpenter taps "Mark as checked" (`onChecked`); map edits never clear it. */
export function UnfinishedMapNote({ why, onChecked, busy, className }: { why: Unfinished; onChecked?: () => void;
  busy?: boolean; className?: string }) {
  const { t } = useTranslation();
  return (
    <div className={`banner banner-warn${className ? ` ${className}` : ''}`} role="status" data-map-unfinished={why}>
      <AlertTriangle size={20} />
      <div className="banner-text vstack" style={{ gap: 4 }}>
        <strong>{t('shell.unfinished.title')}</strong>
        <span>{t(`shell.unfinished.${why}`)}</span>
        {onChecked && <button type="button" className="btn btn-outline" style={{ alignSelf: 'flex-start', marginBlockStart: 4 }}
          data-map-checked="" disabled={busy} onClick={onChecked}>{t('shell.unfinished.markChecked')}</button>}
      </div>
    </div>
  );
}

/** T-025: "are you sure?" before something that can't be undone (delete a photo / a job). The safe button has the
 * focus; the red one says what it does. */
export function ConfirmDialog({ id, title, text, yes, busy, onYes, onNo }:
  { id: string; title: string; text: string; yes: string; busy?: boolean; onYes: () => void; onNo: () => void }) {
  const { t } = useTranslation();
  return (
    <div className="scrim" role="alertdialog" aria-modal="true" aria-labelledby={`${id}-t`} aria-describedby={`${id}-d`} data-confirm={id}>
      <div className="dialog">
        <h2 id={`${id}-t`}>{title}</h2>
        <p id={`${id}-d`}>{text}</p>
        <div className="hstack" style={{ justifyContent: 'flex-end' }}>
          <button type="button" className="btn btn-outline" autoFocus disabled={busy} onClick={onNo}>{t('jobData.cancel')}</button>
          <button type="button" className="btn btn-danger" disabled={busy} onClick={onYes}>
            {busy ? <><span className="spin" /> {t('jobData.deleting')}</> : yes}</button>
        </div>
      </div>
    </div>
  );
}

/** A one-time notice the carpenter acknowledges (technical, so the customer may see it). */
function OnceNotice({ id, text, ok, onOk }: { id: string; text: string; ok: string; onOk: () => void }) {
  return (
    <div className="scrim" role="dialog" aria-modal="true" aria-labelledby={`${id}-text`} data-notice={id}>
      <div className="dialog">
        <div className="once-notice"><Clock size={22} /><p id={`${id}-text`}>{text}</p></div>
        <div className="hstack" style={{ justifyContent: 'flex-end' }}>
          <button type="button" className="btn btn-primary" autoFocus onClick={onOk}>{ok}</button>
        </div>
      </div>
    </div>
  );
}

/** D-149: a few photos left before the daily limit: told ONCE (per login, per quota day) and acknowledged. No standing
 * banner; when the limit is reached the reason banner (USER_DAILY) speaks. D-151: a started job that goes past the
 * limit is told once (per job) that this kitchen stops at the per-job photo cap. */
export function LimitNotice() {
  const { t } = useTranslation();
  const w = useStore(shellStore, (x) => x.limitWarn);
  const over = useStore(shellStore, (x) => x.overLimit);
  const clock = useClock();
  const reset = useStore(shellStore, (x) => x.limits?.maps_reset_at);
  if (over) return <OnceNotice id="over-limit" text={t('shell.overLimit.text', { max: PHOTO_MAX })} ok={t('shell.overLimit.ok')}
    onOk={() => shellStore.getState().ackOverLimit()} />;
  if (!w) return null;
  // T-030 item 10: the reset time on the account's clock (not a fixed 00:00); no readable time → "tomorrow"
  const time = reset ? formatTime(reset, clock.who, clock.tz) : null;
  return <OnceNotice id="limit-warn" text={time ? t('shell.limitWarn.text', { n: w.left, time }) : t('shell.limitWarn.textNoTime', { n: w.left })} ok={t('shell.limitWarn.ok')}
    onOk={() => shellStore.getState().ackLimitWarning()} />;
}

/** An owner-only image from the engine (work image or preview), released when it leaves the screen. T-053: only the
 * image of the path asked now is returned (while a new path downloads: null, never the last path's released address). */
export function useEngineImage(path: string | null): { url: string | null; failed: boolean } {
  const [state, setState] = useState<{ path: string | null; url: string | null; failed: boolean }>({ path: null, url: null, failed: false });
  useEffect(() => {
    if (!path) { setState({ path: null, url: null, failed: false }); return; }
    let alive = true;
    let made: string | null = null;
    client.authHeaders()
      .then((h) => fetchImageUrl(path, h))
      .then((u) => { made = u; if (alive) setState({ path, url: u, failed: false }); else releaseImageUrl(u); })
      .catch(() => { if (alive) setState({ path, url: null, failed: true }); });
    return () => { alive = false; if (made) releaseImageUrl(made); };
  }, [path]);
  return state.path === path ? { url: state.url, failed: state.failed } : { url: null, failed: false };
}

export function EngineImage({ path, alt }: { path: string; alt: string }) {
  const { url } = useEngineImage(path);
  return url ? <img src={url} alt={alt} draggable={false} /> : null;
}
