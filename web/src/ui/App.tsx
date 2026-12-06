// @NATIVE_MIGRATION navigation: window keyboard shortcuts (undo / redo); native: on-screen buttons only (already present).
import { useEffect, useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useStore } from 'zustand';
import { CircleCheck, CircleHelp, Columns2, Combine, Droplet, Equal, Eye, EyeOff, Flag, Languages, Layers, Magnet, Maximize, MessageSquare, RectangleHorizontal, Redo2, RotateCcw, Rows2, Rows3, Ruler, SquarePlus, Trash2, Undo2 } from 'lucide-react';
import { createApi, MAP_SOURCES, type MapSource } from '../core/api';
import { createEditorStore, type Tool } from '../core/store';
import { frontKind, SETTABLE_KINDS } from '../core/ops';
import { inQuote, partsToCheck } from '../core/quote';
import { appliancesOver, floorHints, isPlinth, missingAppliances, pairOf, sizePairs, towerGaps } from '../core/rules';
import { KIND_TINT } from './draw';
import { browserHttp } from '../adapters/http';
import EditorCanvas from './EditorCanvas';
import { setLang, type Lang } from './i18n';

const api = createApi(browserHttp);
const store = createEditorStore(api);
// neutral swatches only (no supplier catalogue colours without permission)
const SWATCHES = ['#4f7a6a', '#2f3e4e', '#e8e4da', '#8a6f55', '#b85c4a', '#7d8590'];

function Btn(p: { on?: boolean; disabled?: boolean; onClick: () => void; label: string; children?: React.ReactNode }) {
  return (
    <button
      type="button"
      aria-pressed={p.on}
      disabled={p.disabled}
      onClick={p.onClick}
      title={p.label}
      className={`flex min-h-11 min-w-11 items-center justify-center gap-1.5 rounded-lg px-3 text-sm font-medium
        ${p.on ? 'bg-amber-400 text-slate-900' : 'bg-slate-700 text-slate-100'} disabled:opacity-40`}
    >
      {p.children}
      <span>{p.label}</span>
    </button>
  );
}

export default function App() {
  const { t, i18n } = useTranslation();
  const s = useStore(store);
  const [fit, setFit] = useState(0);
  const [feedback, setFeedback] = useState<string | null>(null);
  const [help, setHelp] = useState(false);

  useEffect(() => { void store.getState().loadKitchens(); }, []);

  // server not answering: keep trying every 3 s, so waiting edits are sent as soon as it is back
  useEffect(() => {
    if (s.saveState !== 'error') return;
    const id = setInterval(() => store.getState().retrySave(), 3000);
    return () => clearInterval(id);
  }, [s.saveState]);
  useEffect(() => {
    // @NATIVE_MIGRATION navigation: window beforeunload (warn before closing with unsent edits); native: app-state listener
    const onLeave = (e: BeforeUnloadEvent) => { if (store.getState().unsaved > 0) e.preventDefault(); };
    window.addEventListener('beforeunload', onLeave);
    return () => window.removeEventListener('beforeunload', onLeave);
  }, []);

  useEffect(() => {
    // @NATIVE_MIGRATION keyboard: window keydown shortcuts (owner feedback hp03); native: hardware-keyboard commands (UIKeyCommand / onKeyDown)
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement | null;
      if (el && (el.tagName === 'TEXTAREA' || el.tagName === 'INPUT' || el.tagName === 'SELECT')) return;
      const st = store.getState();
      if (st.busy) return;
      const mod = e.ctrlKey || e.metaKey;
      const key = e.key.toLowerCase();
      if (mod && key === 'z' && !e.shiftKey) st.undo();
      else if (mod && (key === 'y' || (key === 'z' && e.shiftKey))) st.redo();
      else if (!mod && (e.key === 'Delete' || e.key === 'Backspace') && st.selectedFront) st.remove();
      else if (e.key === 'Escape') st.setTool('select');
      else return;
      e.preventDefault();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  const info = s.kitchens.find((k) => k.id === s.kitchen);
  const front = s.map?.fronts.find((f) => f.id === s.selectedFront) ?? null;
  const photoUrl = useMemo(() => (s.kitchen ? api.photoUrl(s.kitchen) : null), [s.kitchen]);
  const lang = i18n.language as Lang;
  const tool = (x: Tool) => s.setTool(s.tool === x ? 'select' : x);
  const toCheck = useMemo(() => (s.map ? partsToCheck(s.map, s.photo) : []), [s.map, s.photo]);
  const frontCheck = front ? toCheck.find((x) => x.id === front.id) : undefined;
  const gaps = useMemo(() => (s.map ? towerGaps(s.map).length : 0), [s.map]);
  const appliances = useMemo(() => (s.map ? missingAppliances(s.map, s.agentMap).length : 0), [s.map, s.agentMap]);
  const undecided = !!front && front.quote === undefined && (isPlinth(front) || frontKind(front) === 'opening');
  const pair = useMemo(() => (s.map && front ? pairOf(sizePairs(s.map, true), front.id) : null), [s.map, front]);
  const hasPlinth = !!s.map?.fronts.some(isPlinth);
  const floorHint = useMemo(() => (s.map && front ? floorHints(s.map, s.photo).find((x) => x.id === front.id) ?? null : null), [s.map, s.photo, front]);

  function finish() {
    // owner 2026-12-05: "after approving a kitchen, I can't go back" – a second press reopens it
    if (s.finished) { s.reopen(); store.setState({ message: { code: 'info.reopened' } }); return; }
    const open = s.finish(false);
    if (!open.length) { store.setState({ message: { code: 'info.finished' } }); return; }
    if (!confirmReset(t('confirm.finish', { n: open.length, ids: open.map((x) => x.id).join(', ') }))) return;
    s.finish(true);
    store.setState({ message: { code: 'info.finishedOpen', params: { n: open.length } } });
  }

  async function sendFeedback() {
    if (!feedback?.trim() || !s.kitchen) return;
    try {
      await api.log(s.kitchen, s.base, [{ t: new Date().toISOString(), k: s.kitchen, base: s.base, op: 'feedback', screen: 'editor', text: feedback }]);
      setFeedback(null);
      store.setState({ message: { code: 'info.feedbackSent' } });
    } catch {
      store.setState({ message: { code: 'error.feedback' } });   // the text stays in the box
    }
  }

  return (
    <div className="flex h-full flex-col bg-slate-900 text-slate-100">
      {/* top bar: kitchen, map, status */}
      <header className="no-select flex flex-wrap items-center gap-2 border-b border-slate-700 px-3 py-2">
        <span className="me-2 font-semibold">{t('app.title')}</span>
        <select
          className="min-h-11 rounded-lg bg-slate-700 px-2"
          value={s.kitchen ?? ''}
          onChange={(e) => e.target.value && void s.open(e.target.value, s.base)}
          aria-label={t('top.kitchen')}
        >
          <option value="">{t('top.pickKitchen')}</option>
          {s.kitchens.map((k) => (
            <option key={k.id} value={k.id}>{k.id}{k.edits.length ? ' ✎' : ''}{k.checked?.length ? ' ✓' : ''}</option>
          ))}
        </select>
        <div className="flex gap-1" role="group" aria-label={t('top.map')}>
          {MAP_SOURCES.map((m: MapSource) => (
            <Btn key={m} on={s.base === m} disabled={!s.kitchen || !info?.maps.includes(m)}
              onClick={() => s.kitchen && void s.open(s.kitchen, m)} label={t(`map.${m}`)} />
          ))}
        </div>
        <span className="text-xs text-slate-300">
          {s.kitchen ? (s.fromEdit || s.edits ? t('top.editedCopy') : t('top.original')) : ''}
        </span>
        <span className="ms-auto text-xs text-slate-300">
          {s.kitchen ? `${t('top.edits', { n: s.edits })} · ${t(`save.${s.saveState}`)}` : ''}
        </span>
        <Btn onClick={() => setLang(lang === 'he' ? 'en' : 'he')} label={lang === 'he' ? 'English' : 'עברית'}>
          <Languages size={18} />
        </Btn>
        <Btn onClick={() => setHelp(true)} label={t('help.button')}><CircleHelp size={18} /></Btn>
        <Btn onClick={() => setFeedback('')} label={t('feedback.button')}><MessageSquare size={18} /></Btn>
      </header>

      <div className="flex min-h-0 flex-1">
        <main className="relative min-w-0 flex-1">
          <EditorCanvas store={store} photoUrl={photoUrl} fitSignal={fit} />
          {!s.kitchen && <p className="absolute inset-0 flex items-center justify-center text-slate-400">{t('hint.pick')}</p>}
          <div className="pointer-events-none absolute start-2 top-2 rounded bg-black/60 px-2 py-1 text-xs">
            {t('label.preview')}
          </div>
          {s.message && (
            <div role="status"
              className={`absolute bottom-2 start-2 end-2 rounded-lg px-3 py-2 text-sm ${s.message.code.startsWith('info.') ? 'bg-slate-700/90' : 'bg-rose-900/90'}`}>
              {t(s.message.code, s.message.params)}
            </div>
          )}
        </main>

        {/* side panel (end side: right in English, left in Hebrew) */}
        <aside className="no-select flex w-72 flex-col gap-3 overflow-y-auto border-s border-slate-700 p-3">
          <section className="flex flex-wrap gap-1.5">
            <Btn on={s.tool === 'add'} disabled={!s.map} onClick={() => tool('add')} label={t('tool.add')}><SquarePlus size={18} /></Btn>
            <Btn on={s.tool === 'join'} disabled={!front} onClick={() => tool('join')} label={t('tool.join')}><Combine size={18} /></Btn>
            <Btn disabled={!s.past.length} onClick={s.undo} label={t('tool.undo')}><Undo2 size={18} /></Btn>
            <Btn disabled={!s.future.length} onClick={s.redo} label={t('tool.redo')}><Redo2 size={18} /></Btn>
            <Btn disabled={!s.map} onClick={() => setFit((x) => x + 1)} label={t('tool.fit')}><Maximize size={18} /></Btn>
          </section>
          {s.map && <p className="text-xs text-slate-400">{t('undoSteps', { n: s.past.length })}</p>}
          {s.tool !== 'select' && <p className="text-xs text-amber-300">{t(`hint.${s.tool}`)}</p>}
          {s.tool === 'select' && s.selectedLine && <p className="text-xs text-cyan-300">{t('hint.line')}</p>}

          <section className="flex flex-col gap-1.5">
            <Btn on={s.rowMode} onClick={() => s.set({ rowMode: !s.rowMode })} label={t('opt.rowMode')}><Rows3 size={18} /></Btn>
            <Btn on={s.snapOn} onClick={() => s.set({ snapOn: !s.snapOn })} label={t('opt.snap')}><Magnet size={18} /></Btn>
            <Btn disabled={!s.map || s.busy} onClick={() => void s.straighten()} label={t('tool.straighten')}><Ruler size={18} /></Btn>
            <label className="flex items-center gap-2 text-sm">
              {t('opt.snapRange', { n: s.snapPx })}
              <input type="range" min={3} max={30} step={1} value={s.snapPx} className="flex-1"
                onChange={(e) => s.set({ snapPx: Number(e.target.value) })} />
            </label>
            <Btn on={s.preview} onClick={() => s.set({ preview: !s.preview })} label={t('opt.preview')}>
              {s.preview ? <Eye size={18} /> : <EyeOff size={18} />}
            </Btn>
            {s.preview && (
              <div className="flex gap-1.5">
                {SWATCHES.map((c) => (
                  <button key={c} type="button" aria-label={c} onClick={() => s.set({ previewColor: c })}
                    className={`h-11 w-11 rounded-lg border-2 ${s.previewColor === c ? 'border-amber-400' : 'border-slate-600'}`}
                    style={{ background: c }} />
                ))}
              </div>
            )}
          </section>

          {s.lastMove && (
            <section className="rounded-lg bg-slate-800 p-2 text-sm">
              <div className="font-medium">{t('move.title')}</div>
              {Object.entries(s.lastMove.lines).map(([n, px]) => (
                <div key={n} className="flex justify-between gap-2">
                  <span dir="ltr">{n}</span><span dir="ltr">{px.toFixed(1)} px</span>
                </div>
              ))}
              <div className="text-xs text-slate-400">
                {s.lastMove.snapped ? t('move.snapped') : t('move.notSnapped', { why: s.lastMove.snapAction ?? '-' })}
              </div>
            </section>
          )}

          {front && (
            <section className="flex flex-col gap-1.5 rounded-lg bg-slate-800 p-2">
              <div className="flex items-center gap-2 text-base font-semibold">
                <span className="inline-block h-4 w-4 rounded border border-slate-400" style={{ background: KIND_TINT[frontKind(front)].replace(/[\d.]+\)$/, '0.8)') }} />
                {t('front.selected', { id: front.id })} · {t(`kind.${frontKind(front)}`)}
              </div>
              <div className={`text-xs ${undecided ? 'text-amber-300' : inQuote(front) ? 'text-emerald-300' : 'text-slate-400'}`}>
                {undecided ? t(isPlinth(front) ? 'check.plinth' : 'check.opening') : inQuote(front) ? t('front.isInQuote') : t('front.isOutOfQuote')}
              </div>
              <div className="flex flex-wrap gap-1.5">
                {SETTABLE_KINDS.map((k) => (
                  <Btn key={k} on={frontKind(front) === k} onClick={() => s.setKind(k)} label={t(`kind.${k}`)} />
                ))}
              </div>
              <div className="flex flex-wrap gap-1.5">
                <Btn onClick={() => s.split('v')} label={t('front.splitV')}><Columns2 size={18} /></Btn>
                <Btn onClick={() => s.split('h')} label={t('front.splitH')}><Rows2 size={18} /></Btn>
                <Btn onClick={s.remove} label={t('front.delete')}><Trash2 size={18} /></Btn>
              </div>
              <div className="flex flex-wrap gap-1.5">
                {isPlinth(front) ? (
                  <>
                    <Btn on={front.quote === true} onClick={() => s.setQuote(true)} label={t('plinth.replace')} />
                    <Btn on={front.quote === false} onClick={() => s.setQuote(false)} label={t('plinth.keep')} />
                  </>
                ) : frontKind(front) === 'opening' ? (
                  <>
                    <Btn onClick={() => s.setKind('door')} label={t('opening.paint')} />
                    <Btn on={front.quote === false} onClick={() => s.setQuote(false)} label={t('opening.leave')} />
                  </>
                ) : (
                  <Btn on={inQuote(front)} onClick={() => s.setQuote(!inQuote(front))} label={t('front.inQuote')} />
                )}
                <Btn onClick={s.square} label={t('front.square')}><RectangleHorizontal size={18} /></Btn>
                <Btn on={s.tool === 'behind'} onClick={() => tool('behind')} label={t('tool.behind')}><Layers size={18} /></Btn>
                {!isPlinth(front) && <Btn on={!!front.sink} onClick={s.underSink} label={t('front.underSink')}><Droplet size={18} /></Btn>}
              </div>
              {floorHint && (
                <Btn onClick={() => s.reachFloorLike(floorHint.like)} label={t('front.reachFloor', { id: floorHint.like })}><Rows2 size={18} /></Btn>
              )}
              {pair && (
                <div className="flex flex-col gap-1 text-xs">
                  <Btn on={!front.own_size} onClick={() => s.setSameSize(!!front.own_size)}
                    label={t(pair.axis === 'w' ? 'front.sameWidth' : pair.sure ? 'front.sameSize' : 'front.sameSizeLikely', { id: pair.other, pct: Math.round(pair.diff * 100) })}><Equal size={18} /></Btn>
                </div>
              )}
              {!!front.behind?.length && (
                <div className="flex flex-wrap items-center gap-1.5 text-xs">
                  {t('front.behindList')}
                  {front.behind.map((id) => (
                    <Btn key={id} onClick={() => s.behindOf(id)} label={`${id} ✕`} />
                  ))}
                </div>
              )}
              {(frontCheck?.reasons.some((r) => r === 'outside' || r === 'behind' || r === 'appliance') || front.checked) && (
                <div className="flex flex-col gap-1 rounded bg-amber-900/40 p-1.5 text-xs">
                  {frontCheck && <span>{frontCheck.reasons.map((r) => t(`check.${r}`, { n: frontCheck.outside })).join(' · ')}</span>}
                  {s.map && appliancesOver(s.map, front.id).map((a) => (
                    <Btn key={a} onClick={() => s.behindOf(a)} label={t('appliance.behind', { id: a })}><Layers size={18} /></Btn>
                  ))}
                  <Btn on={!!front.checked} onClick={() => s.setChecked(!front.checked)} label={t('front.checked')}><CircleCheck size={18} /></Btn>
                </div>
              )}
            </section>
          )}

          {s.map && (
            <section className="flex flex-col gap-1 rounded-lg bg-slate-800 p-2 text-xs">
              <div className="font-medium">{t('check.title', { n: toCheck.length })}</div>
              {toCheck.length === 0 && <span className="text-slate-400">{t('check.none')}</span>}
              {toCheck.map((x) => (
                <button key={x.id || 'kitchen'} type="button" onClick={() => { if (x.id) s.selectFront(x.id); }}
                  className={`min-h-11 rounded px-2 text-start ${s.selectedFront === x.id ? 'bg-amber-400 text-slate-900' : 'bg-amber-900/50'}`}>
                  {x.id && <><span dir="ltr">{x.id}</span>: </>}{x.reasons.map((r) => t(`check.${r}`, { n: x.outside })).join(' · ')}
                </button>
              ))}
              {!hasPlinth && <Btn on={!!s.map.no_plinth} onClick={() => s.setNoPlinth(!s.map?.no_plinth)} label={t('plinth.none')} />}
              {!hasPlinth && <Btn on={!!s.map.tile_plinth} onClick={() => s.setTilePlinth(!s.map?.tile_plinth)} label={t('plinth.tile')} />}
              {gaps > 0 && <Btn onClick={s.closeGaps} label={t('tower.closeGaps', { n: gaps })} />}
              {appliances > 0 && <Btn onClick={s.addAgentAppliances} label={t('appliance.addFound', { n: appliances })} />}
              <Btn on={s.finished} onClick={finish} label={t(s.finished ? 'finish.reopen' : 'finish.button')}><Flag size={18} /></Btn>
              <Btn on={!!s.map.owner_checked} onClick={() => s.setOwnerChecked(!s.map?.owner_checked)}
                label={t(s.map.owner_checked ? 'ownerCheck.on' : 'ownerCheck.off')}><CircleCheck size={18} /></Btn>
            </section>
          )}

          {s.map && (
            <section className="flex flex-col gap-1 text-xs text-slate-300">
              <div className="font-medium">{t('legend.title')}</div>
              <div className="flex flex-wrap gap-x-3 gap-y-1">
                {(['door', 'drawer', 'panel', 'glass', 'plinth', 'opening', 'appliance', 'other'] as const).map((k) => (
                  <span key={k} className="flex items-center gap-1">
                    <span className="inline-block h-3 w-3 rounded-sm border border-slate-500" style={{ background: KIND_TINT[k].replace(/[\d.]+\)$/, '0.8)') }} />
                    {t(`kind.${k}`)}
                  </span>
                ))}
              </div>
              <span>{t('legend.out')}</span>
              <span>{t('legend.outside')}</span>
              <span>{t('legend.behind')}</span>
            </section>
          )}

          <section className="mt-auto">
            <Btn disabled={!s.kitchen} onClick={() => { if (confirmReset(t('confirm.reset'))) void s.resetToOriginal(); }} label={t('tool.reset')}>
              <RotateCcw size={18} />
            </Btn>
          </section>
        </aside>
      </div>

      {help && (
        <div className="absolute inset-0 flex items-center justify-center bg-black/60" onClick={() => setHelp(false)}>
          <div className="flex max-h-[85dvh] w-[34rem] max-w-[95vw] flex-col gap-2 overflow-y-auto rounded-xl bg-slate-800 p-4 text-sm"
            onClick={(e) => e.stopPropagation()}>
            <div className="text-base font-semibold">{t('help.title')}</div>
            {HELP_ITEMS.map((k) => (
              <div key={k} className="flex flex-col gap-0.5">
                <div className="font-medium text-amber-300">{t(`help.${k}.title`)}</div>
                <div className="text-slate-200">{t(`help.${k}.text`)}</div>
              </div>
            ))}
            <div className="flex justify-end"><Btn onClick={() => setHelp(false)} label={t('help.close')} /></div>
          </div>
        </div>
      )}

      {feedback !== null && (
        <div className="absolute inset-0 flex items-center justify-center bg-black/60">
          <div className="flex w-96 flex-col gap-2 rounded-xl bg-slate-800 p-4">
            <div className="font-medium">{t('feedback.title')}</div>
            <textarea autoFocus className="min-h-28 rounded bg-slate-900 p-2" value={feedback} onChange={(e) => setFeedback(e.target.value)} />
            <span className="text-xs text-slate-300">{t(!s.kitchen ? 'feedback.needKitchen' : feedback.trim() ? 'feedback.ready' : 'feedback.hint')}</span>
            <div className="flex justify-end gap-2">
              <Btn onClick={() => setFeedback(null)} label={t('feedback.cancel')} />
              <Btn on disabled={!s.kitchen || !feedback.trim()} onClick={() => void sendFeedback()} label={t('feedback.send')} />
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

// help notes approved by the owner (D-69: I10, I17, I20, I21, I25)
const HELP_ITEMS = ['stylus', 'cornerPanels', 'recessed', 'shortTop', 'overhang'] as const;

// @NATIVE_MIGRATION navigation: window.confirm; native: Alert.alert
function confirmReset(text: string): boolean {
  return window.confirm(text);
}
