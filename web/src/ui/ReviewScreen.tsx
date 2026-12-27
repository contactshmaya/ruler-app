// T-111 r1 (D-230): the owner's map review on this PC. One draft map at a time on its photo (zoom / pan inside the
// photo), "Map 3 of 12", three answers for the whole map: Map right / Wrong (then an optional tap for where) / Fix
// (the normal editor; the fix is saved as the edit copy, the draft is never written). Stop and resume: every answer is
// saved at once by the local server (edit log + the draft's hash), so opening the review again starts at the first
// map without an answer. Drawing only: the flow is core/review.ts, the photo and the outlines are EditorCanvas.
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useStore } from 'zustand';
import { ArrowLeft, ArrowRight, CircleCheck, Languages, Maximize, MessageSquare, Pause, Pencil, X, ZoomIn, ZoomOut } from 'lucide-react';
import type { Api } from '../core/api';
import type { EditorStore } from '../core/store';
import { sendOnce } from '../core/feedback';
import { tally, type ReviewStore } from '../core/review';
import { editorNumbers } from '../core/kitchen';
import { kindKey } from '../core/glass';
import { blockPageZoom } from '../adapters/pagezoom';
import EditorCanvas from './EditorCanvas';
import { EditorScreen } from './App';
import { setLang, type Lang } from './i18n';

interface Props { api: Api; editor: EditorStore; review: ReviewStore }

/** `iconOnPhone`: the label becomes the accessible name on a phone; `textOnPhone`: the icon goes on a phone (owner's eye
 * r1: an icon alone doesn't say what it does). */
function Btn(p: { onClick: () => void; label: string; children?: React.ReactNode; tone?: 'ok' | 'bad' | 'fix' | 'plain'; disabled?: boolean; big?: boolean; iconOnPhone?: boolean; textOnPhone?: boolean }) {
  const tone = { ok: 'bg-emerald-600 text-white', bad: 'bg-rose-700 text-white', fix: 'bg-amber-400 text-slate-900', plain: 'bg-slate-700 text-slate-100' }[p.tone ?? 'plain'];
  return (
    <button type="button" onClick={p.onClick} disabled={p.disabled} title={p.label} aria-label={p.label}
      className={`flex min-h-11 min-w-11 items-center justify-center gap-2 rounded-xl px-3 font-semibold disabled:opacity-40 ${tone}
        ${p.big ? 'min-h-14 flex-1 text-lg phone:min-h-12 phone:gap-1 phone:px-2 phone:text-base phone:[&>svg]:hidden' : 'text-sm'}`}>
      {p.textOnPhone ? <span className="contents phone:hidden">{p.children}</span> : p.children}
      <span className={p.iconOnPhone ? 'phone:sr-only' : undefined}>{p.label}</span>
    </button>
  );
}

export default function ReviewScreen({ api, editor, review }: Props) {
  const { t, i18n } = useTranslation();
  const r = useStore(review);
  const ed = useStore(editor);
  const [fit, setFit] = useState(0);
  const [zoom, setZoom] = useState({ n: 0, f: 1 });
  const [feedback, setFeedback] = useState<string | null>(null);
  const fbOnce = useRef(sendOnce()).current;
  const lang = i18n.language as Lang;

  useEffect(() => { void review.getState().load(); }, [review]);
  useEffect(() => blockPageZoom(), []);
  // a reason shown on "Done fixing" (nothing changed yet, still saving) goes once the owner edits again
  useEffect(() => { if (review.getState().phase === 'fix' && review.getState().message) review.setState({ message: null }); }, [ed.edits, review]);

  const item = r.items[r.index];
  const n = Math.min(r.index + 1, r.items.length);
  const counts = useMemo(() => tally(r.items), [r.items]);
  const answered = r.items.length - counts.open;
  const photoUrl = useMemo(() => (item ? api.photoUrl(item.id) : null), [item?.id]);   // eslint-disable-line react-hooks/exhaustive-deps
  // T-137: the same front names as the Fix step's editor (the kitchen numbers a kitchen of this photo would give;
  // appliances and openings by their kind) – one name per front, never the map ids
  const nums = useMemo(() => editorNumbers(ed.map, ed.kitchen ?? ''), [ed.map, ed.kitchen]);
  const idOf = useCallback((id: string) => nums.get(id) ?? (() => { const f = ed.map?.fronts.find((x) => x.id === id); return f ? t(kindKey(f)) : id; })(), [nums, ed.map, t]);

  async function sendFeedback() {
    if (!feedback?.trim() || !fbOnce.start()) return;
    try {
      await api.feedback({ screen: 'review', text: feedback, t: new Date().toISOString(), ...(item ? { kitchen: item.id, base: r.base } : {}) });
      setFeedback(null);
      editor.setState({ message: { code: 'info.feedbackSent' } });
    } catch {
      editor.setState({ message: { code: 'error.feedback' } });
      fbOnce.open();
    }
  }

  const reviewMsg = r.message && (
    <div role="status" className="rounded-lg bg-rose-900/90 px-3 py-2 text-sm">{t(r.message.code, r.message.params)}</div>
  );

  // ---- Fix: the normal editor on this map, with "Done fixing" ----
  if (r.phase === 'fix') {
    return (
      <div className="relative h-full">
        {/* r2 (owner's eye): only the tools a fix needs; on a phone "Fix 3/12" and a labelled "Done" */}
        <EditorScreen api={api} store={editor} edition="carpenter" lean onBack={() => void review.getState().leaveFix()}
          title={t('review.fixing', { n, of: r.items.length })} phoneTitle={t('review.fixShort', { n, of: r.items.length })}
          extra={<span className="contents">
            <button type="button" disabled={r.saving || ed.busy} onClick={() => void review.getState().doneFix()} title={t('review.doneFix')}
              className="flex min-h-11 min-w-11 items-center justify-center gap-2 rounded-xl bg-emerald-600 px-3 text-sm font-semibold whitespace-nowrap text-white disabled:opacity-40">
              <CircleCheck size={18} className="phone:hidden" />
              <span className="phone:hidden">{t('review.doneFix')}</span><span className="big:hidden">{t('review.doneShort')}</span>
            </button>
          </span>} />
        <div className="pointer-events-none absolute inset-x-2 bottom-16 flex flex-col items-center gap-1 phone:bottom-auto phone:top-24">
          {reviewMsg ?? <div className="rounded-lg bg-slate-800/90 px-3 py-1.5 text-xs text-slate-200">{t('review.fixHint')}</div>}
        </div>
      </div>
    );
  }

  const header = (
    <header className="no-select flex flex-wrap items-center gap-2 border-b border-slate-700 px-3 py-2 phone:gap-1.5 phone:px-2">
      <span className="font-semibold phone:hidden">{t('review.title')}</span>
      {item && r.phase !== 'done' && <span className="rounded bg-slate-700 px-2 py-1 text-sm font-semibold" data-review="count">{t('review.count', { n, of: r.items.length })}</span>}
      {r.items.length > 0 && <span className="text-xs text-slate-300 phone:hidden">{t('review.answered', { answered, of: r.items.length })}</span>}
      <div className="ms-auto flex items-center gap-1.5">
        <Btn textOnPhone onClick={() => setLang(lang === 'he' ? 'en' : 'he')} label={t('lang.other')}><Languages size={18} /></Btn>
        <Btn textOnPhone onClick={() => { fbOnce.open(); setFeedback(''); }} label={t('feedback.button')}><MessageSquare size={18} /></Btn>
        {(r.phase === 'look' || r.phase === 'where') && <Btn textOnPhone onClick={() => review.getState().stop()} label={t('review.stop')}><Pause size={18} /></Btn>}
      </div>
    </header>
  );

  const feedbackBox = feedback !== null && (
    <div className="absolute inset-0 z-40 flex items-center justify-center bg-black/60">
      <div className="flex w-96 max-w-[95vw] flex-col gap-2 rounded-xl bg-slate-800 p-4">
        <div className="font-medium">{t('feedback.title')}</div>
        <textarea autoFocus className="min-h-28 rounded bg-slate-900 p-2" value={feedback} aria-label={t('feedback.title')} onChange={(e) => setFeedback(e.target.value)} />
        <div className="flex justify-end gap-2">
          <Btn onClick={() => setFeedback(null)} label={t('feedback.cancel')} />
          <Btn tone="ok" disabled={!feedback.trim()} onClick={() => void sendFeedback()} label={t('feedback.send')} />
        </div>
      </div>
    </div>
  );

  // ---- loading / stopped / done / not a review set / error: one card ----
  if (r.phase !== 'look' && r.phase !== 'where') {
    const card = r.phase === 'loading' ? <p>{t('review.loading')}</p>
      : r.phase === 'stopped' ? (<>
          <h1 className="text-xl font-semibold">{t('review.stoppedTitle')}</h1>
          <p>{t('review.stopped', { answered, of: r.items.length })}</p>
          <Btn tone="ok" onClick={() => void review.getState().load()} label={t('review.continue')}><ArrowRight size={18} className="rtl-flip" /></Btn>
          <p className="text-sm text-slate-300" data-review="remote">{t('review.remote')}</p>
        </>)
      : r.phase === 'done' ? (<>
          <h1 className="text-xl font-semibold">{t('review.doneTitle', { of: r.items.length })}</h1>
          <p>{t('review.doneSummary', { right: counts.right, wrong: counts.wrong, fix: counts.fix })}</p>
          {r.items.length > 0 && <Btn onClick={() => void review.getState().go(r.items.length - 1)} label={t('review.back')}><ArrowLeft size={18} className="rtl-flip" /></Btn>}
        </>)
      : r.phase === 'none' ? (<>
          <h1 className="text-xl font-semibold">{t('review.noneTitle')}</h1>
          <p>{t('review.none')}</p>
          <p className="text-sm text-slate-300">{t('review.remote')}</p>
        </>)
      : reviewMsg;
    return (
      <div className="relative flex h-full flex-col bg-slate-900 text-slate-100">
        {header}
        <main className="flex flex-1 items-center justify-center p-4">
          <section className="flex w-[34rem] max-w-full flex-col items-start gap-3 rounded-xl bg-slate-800 p-5" data-review={r.phase}>{card}</section>
        </main>
        {feedbackBox}
      </div>
    );
  }

  // ---- look / where: the draft on its photo, the three answers ----
  const where = r.phase === 'where';
  const statusMsg = r.message ?? ed.message;
  return (
    <div className="relative flex h-full flex-col overflow-hidden bg-slate-900 text-slate-100" data-review={r.phase}>
      {header}
      <main className="relative min-h-0 flex-1">
        <EditorCanvas store={editor} photoUrl={photoUrl} fitSignal={fit} idOf={idOf}
          review={{ readOnly: true, onTap: where ? (p) => review.getState().tap(p) : undefined, mark: where ? r.mark : item?.answer === 'wrong' ? item.where : null, zoom, fitFronts: true }} />
        <div data-ed-overlay="badge" className="pointer-events-none absolute start-2 top-2 flex max-w-[60%] flex-col gap-1">
          <span className="w-fit rounded bg-black/60 px-2 py-1 text-xs">{t('label.preview')} · {t('review.local')}</span>
          {!where && item?.changed && !item.answer && <span data-review="changed" className="w-fit rounded bg-amber-700/90 px-2 py-1 text-sm font-semibold">{t('review.changed')}</span>}
          {!where && item?.answer && <span className="w-fit rounded bg-slate-700/90 px-2 py-1 text-xs">{t('review.yourAnswer', { answer: t(`review.answer.${item.answer}`) })}</span>}
        </div>
        <div className="no-select absolute end-2 top-2 flex flex-col gap-1.5">
          <Btn iconOnPhone onClick={() => setZoom((z) => ({ n: z.n + 1, f: 1.5 }))} label={t('review.zoomIn')}><ZoomIn size={18} /></Btn>
          <Btn iconOnPhone onClick={() => setZoom((z) => ({ n: z.n + 1, f: 1 / 1.5 }))} label={t('review.zoomOut')}><ZoomOut size={18} /></Btn>
          <Btn iconOnPhone onClick={() => setFit((x) => x + 1)} label={t('review.fit')}><Maximize size={18} /></Btn>
        </div>
        {statusMsg && (
          <div role="status" className={`absolute bottom-2 start-2 end-2 rounded-lg px-3 py-2 text-sm ${statusMsg.code.startsWith('info.') ? 'bg-slate-700/90' : 'bg-rose-900/90'}`}>
            {t(statusMsg.code, statusMsg.params)}
          </div>
        )}
      </main>
      {/* r2 (owner's eye): the question (or the Wrong step's hint) large, right above the answers */}
      <p data-review="question" className={`no-select border-t border-slate-700 px-3 pt-2 text-center text-xl font-semibold phone:text-base ${where ? 'text-rose-300' : ''}`}>
        {where ? t(r.mark ? 'review.whereSet' : 'review.wherePrompt') : t('review.question')}
      </p>
      <footer className="no-select flex items-center gap-2 p-2 phone:flex-wrap phone:gap-1.5" style={{ paddingBottom: 'max(0.5rem, env(safe-area-inset-bottom))' }}>
        {where ? (<>
          <Btn big tone="bad" disabled={r.saving} onClick={() => void review.getState().saveWrong()} label={t(r.mark ? 'review.saveWrong' : 'review.saveNoSpot')}><X size={22} /></Btn>
          <Btn big onClick={() => review.getState().cancelWhere()} label={t('review.cancel')} />
        </>) : (<>
          <Btn iconOnPhone disabled={r.index === 0 || r.saving} onClick={() => void review.getState().go(r.index - 1)} label={t('review.back')}><ArrowLeft size={18} className="rtl-flip" /></Btn>
          <div className="flex flex-1 gap-2 phone:order-first phone:basis-full phone:gap-1.5">
            <Btn big tone="ok" disabled={r.saving || !ed.map} onClick={() => void review.getState().right()} label={t('review.right')}><CircleCheck size={22} /></Btn>
            <Btn big tone="bad" disabled={r.saving || !ed.map} onClick={() => review.getState().wrong()} label={t('review.wrong')}><X size={22} /></Btn>
            <Btn big tone="fix" disabled={r.saving || !ed.map} onClick={() => void review.getState().fix()} label={t('review.fix')}><Pencil size={22} /></Btn>
          </div>
          <Btn iconOnPhone disabled={r.index >= r.items.length - 1 || r.saving} onClick={() => void review.getState().go(r.index + 1)} label={t('review.forward')}><ArrowRight size={18} className="rtl-flip" /></Btn>
        </>)}
      </footer>
      {feedbackBox}
    </div>
  );
}
