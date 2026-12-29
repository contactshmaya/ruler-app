// @NATIVE_MIGRATION navigation: window keyboard shortcuts (undo / redo / nudge); native: on-screen buttons only (already present).
// Layout (D-80): top bar (kitchen, map, undo / redo, finish) · start-side tool rail · photo with a view bar under it ·
// end-side inspector (only what fits the selection) · Advanced drawer for the precision tools.
import { fillsOf } from '../core/fill';
import { currentPixels } from './pixels';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useStore } from 'zustand';
import {
  FolderOpen, ArrowDown, ArrowLeft, ArrowRight, ArrowUp, CircleCheck, CircleHelp, Columns2, Combine, Copy, Crosshair, Droplet, Equal, Eye, EyeOff, Flag,
  ChevronRight, EllipsisVertical, MoveHorizontal, Languages, Layers, Magnet, Maximize, MessageSquare, MousePointer2, RectangleHorizontal, Redo2, RotateCcw, Rows2,
  LoaderCircle, PanelBottom, PaintBucket, Ruler, Scaling, SlidersHorizontal, Split, SquarePlus, Trash2, Undo2, X, ZoomIn,
} from 'lucide-react';
import { MAP_SOURCES, type Api, type MapSource } from '../core/api';
import { finishedNow, type EditorStore, type Tool } from '../core/store';
import { frontKind, SETTABLE_KINDS } from '../core/ops';
import { inQuote, neverQuoted, partsToCheck, sizeSettled } from '../core/quote';
import { classChoices, NOT_QUOTED_REASONS, notQuotedClass, quoteChoice, quoteClass } from '../core/classes';
import { glassHintOpen, glassHints, glassIncluded, glassOn, glassToggleFor, isGlass, kindKey, shownKind } from '../core/glass';
import { featuresOf, messageFor, type Edition } from '../core/edition';
import { sendOnce } from '../core/feedback';
import { appliancesOver, floorHints, isPlinth, missingAppliances, pairOf, sizePairs, towerGaps } from '../core/rules';
import { canSplitSeam, nudgeAxis, seamGap, seamOf, splittableSeams } from '../core/seams';
import { INSPECT_MARGINS } from '../core/view';
import { editorNumbers } from '../core/kitchen';
import { KIND_TINT } from './draw';
import { canMark, coverOf, isUnderside, stripPainted, undersideChecks } from '../core/underside';
import { openBayNear, openBaysToCheck } from '../core/openBays';
import type { MapSpec } from '../core/schema';
import { blockPageZoom } from '../adapters/pagezoom';
import EditorCanvas from './EditorCanvas';
import { useTapFlash } from './tapFlash';
import { paintTargetIds } from '../core/tapFlash';
import SetDialog from './SetDialog';
import { setLang, type Lang } from './i18n';

// neutral swatches only (no supplier catalogue colours without permission)
const SWATCHES: readonly (readonly [string, string])[] = [['#4f7a6a', 'green'], ['#2f3e4e', 'navy'], ['#e8e4da', 'cream'],
  ['#8a6f55', 'brown'], ['#b85c4a', 'brick'], ['#7d8590', 'grey']];

/** `tight`: icon only on an upright tablet under 1024 px (T-050 F1: the top bar stays two rows); the label stays the accessible name. */
/** `quiet` (T-111 r2, review fix): a switch shown on by an outline, not the solid yellow of the active tool. */
/** `iconOnPhone` (T-135): icon only on a phone (the label stays the accessible name) and the name shown on a long press. */
/** T-149 (D-295): the wall-cabinet underside cover mark in the inspector – on / off, the measured depth, lighting /
 * cornice; "Which doors?" (tap the cabinet's doors) and "Mark it on the photo" (a strip to paint). Values only from the
 * map (core/underside.ts); the depth is never taken from the photo. */
function UndersideBox(p: { map: MapSpec; id: string; doorsOn: boolean; idOf: (id: string) => string;
  onCover: (patch: { cover?: boolean; depth_mm?: number; extra_work?: boolean }) => void; onDoors: () => void; onStrip: () => void }) {
  const { t } = useTranslation();
  const c = coverOf(p.map, p.id);
  const on = !!c?.cover;
  const [depth, setDepth] = useState(c?.depth_mm !== undefined ? String(c.depth_mm) : '');
  useEffect(() => setDepth(c?.depth_mm !== undefined ? String(c.depth_mm) : ''), [c?.depth_mm, p.id]);
  const saveDepth = (v: string) => {
    const n = Number(v.trim());
    if (v.trim() === '') { if (c?.depth_mm !== undefined) p.onCover({ depth_mm: undefined }); return; }
    if (Number.isFinite(n) && n > 0 && n <= 3000 && n !== c?.depth_mm) p.onCover({ depth_mm: n });
  };
  return (
    <div className="flex flex-col gap-1 rounded border border-teal-700/60 p-1.5" role="group" aria-label={t('underside.cover')} data-underside="">
      <Btn small on={on} onClick={() => p.onCover({ cover: !on })} label={t('underside.cover')} />
      {on && c && (
        <>
          <label className="flex items-center gap-2 text-xs">
            <span className="shrink-0">{t('underside.depth')}</span>
            <input type="text" inputMode="decimal" dir="ltr" value={depth} aria-label={t('underside.depth')}
              onChange={(e) => setDepth(e.target.value)} onBlur={(e) => saveDepth(e.target.value)}
              onKeyDown={(e) => { if (e.key === 'Enter') saveDepth((e.target as HTMLInputElement).value); }}
              className="min-h-11 w-24 rounded bg-slate-900 px-2 text-sm text-slate-100" data-underside-depth="" />
          </label>
          <p className="text-xs text-slate-400">{t('underside.depthHint')}</p>
          <Btn small on={!!c.extra_work} onClick={() => p.onCover({ extra_work: !c.extra_work })} label={t('underside.extra')} />
          <div className="flex flex-wrap items-center gap-1.5 text-xs">
            <span className="text-slate-300" dir="auto">{t('underside.doors', { ids: c.fronts.map(p.idOf).join(', ') })}</span>
            <Btn small on={p.doorsOn} onClick={p.onDoors} label={t('underside.whichDoors')} />
          </div>
          {p.doorsOn && <p className="text-xs text-amber-200">{t('underside.whichDoorsHint')}</p>}
          {c.strip ? (
            <p className="text-xs text-slate-400">{t(stripPainted(p.map, c.strip) ? 'underside.painted' : 'underside.notPainted')}</p>
          ) : (
            <>
              <Btn small onClick={p.onStrip} label={t('underside.markPhoto')} />
              <p className="text-xs text-slate-400">{t('underside.noStrip')}</p>
            </>
          )}
        </>
      )}
      {!on && c?.strip && <p className="text-xs text-slate-400">{t('underside.notPainted')}</p>}
    </div>
  );
}

function Btn(p: { on?: boolean; disabled?: boolean; onClick: () => void; label: string; children?: React.ReactNode; small?: boolean; ltr?: boolean; tight?: boolean; quiet?: boolean; iconOnPhone?: boolean }) {
  const [tip, setTip] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const longed = useRef(false);
  useEffect(() => () => clearTimeout(timer.current), []);
  const press = p.iconOnPhone ? {
    onPointerDown: () => { longed.current = false; clearTimeout(timer.current); timer.current = setTimeout(() => { longed.current = true; setTip(true); }, 500); },
    onPointerUp: () => { clearTimeout(timer.current); if (longed.current) timer.current = setTimeout(() => setTip(false), 1500); },
    onPointerCancel: () => { clearTimeout(timer.current); setTip(false); },
    onPointerLeave: () => { if (!longed.current) { clearTimeout(timer.current); setTip(false); } },
    onContextMenu: (e: React.MouseEvent) => e.preventDefault(),
  } : {};
  return (
    <button
      type="button"
      aria-pressed={p.on}
      disabled={p.disabled}
      onClick={() => { if (longed.current) { longed.current = false; return; } p.onClick(); }}
      title={p.label}
      {...press}
      className={`flex min-h-11 min-w-11 items-center justify-center gap-1.5 rounded-lg px-3 font-medium ${p.iconOnPhone ? 'relative phone:px-0' : ''} ${p.small ? 'phone:px-1' : ''}
        ${p.small ? 'text-xs' : 'text-sm'} ${p.on && !p.quiet ? 'bg-amber-400 text-slate-900' : 'bg-slate-700 text-slate-100'} ${p.on && p.quiet ? 'ring-2 ring-inset ring-amber-400' : ''} disabled:opacity-40`}
    >
      {p.children}
      <span dir={p.ltr ? 'ltr' : undefined} className={p.tight ? 'ntab:sr-only' : p.iconOnPhone ? 'phone:sr-only' : undefined}>{p.label}</span>
      {tip && <span role="tooltip" className="pointer-events-none absolute bottom-full end-0 z-30 mb-1 whitespace-nowrap rounded bg-black/85 px-2 py-1 text-xs text-white">{p.label}</span>}
    </button>
  );
}

/** T-135 r3 (owner's eye): "Move whole row" = arrows over a row (three stacked lines read as a list / menu next to ⋮). */
function RowMoveIcon({ size }: { size: number }) {
  return (
    <span className="flex flex-col items-center leading-none" aria-hidden="true">
      <MoveHorizontal size={size - 2} strokeWidth={2.25} />
      <RectangleHorizontal size={size - 4} className="-mt-1" />
    </span>
  );
}

/** Tool rail button: icon with a short label under it (44 pt target). */
function RailBtn(p: { on?: boolean; disabled?: boolean; onClick: () => void; label: string; children: React.ReactNode }) {
  return (
    <button type="button" aria-pressed={p.on} disabled={p.disabled} onClick={p.onClick} title={p.label}
      className={`flex min-h-14 w-full flex-col items-center justify-center gap-0.5 rounded-lg px-1 text-[11px] leading-tight font-medium
        phone:shrink-0 phone:whitespace-nowrap pland:px-2 pport:w-auto pport:min-w-[calc((100vw-86px)/4.5)] pport:px-1 ${p.on ? 'bg-amber-400 text-slate-900' : 'bg-slate-700 text-slate-100'} disabled:opacity-40`}>
      {p.children}
      <span className="text-center">{p.label}</span>
    </button>
  );
}

export interface EditorProps {
  api: Api;
  store: EditorStore;
  edition: Edition;
  /** Cloud app: back to the job (replaces the kitchen picker) and the screen's title. */
  onBack?: () => void;
  title?: string;
  /** Extra buttons at the end of the top bar (cloud app: the job's next step). */
  extra?: React.ReactNode;
  /** T-111 r2 (owner's eye): the review's Fix step – only the tools a fix needs (no Finish kitchen, Precise mapping,
   * Colour preview, Advanced or the rarer front tools); Snap / Move whole row as quiet switches, in the ⋮ menu on a phone. */
  lean?: boolean;
  /** A shorter title for the phone's one-row top bar (else the title is cut). */
  phoneTitle?: string;
  /** T-122: a slim bar under the whole editor (cloud app: the quote's count and the way to the list). */
  footer?: React.ReactNode;
  /** T-137: the job kitchen's numbers of this photo's fronts (front id → number; cloud app). None: the numbers a new
   * kitchen of this photo would give (core/kitchen.ts editorNumbers) – the same names the quote and the PDF use. */
  numbers?: ReadonlyMap<string, string>;
}

/** The map editor (D-80) on any Api: the local server's kitchens or one photo of a cloud job. */
export function EditorScreen({ api, store, edition, onBack, title, extra, lean = false, phoneTitle, footer, numbers }: EditorProps) {
  const feat = featuresOf(edition);
  const { t, i18n } = useTranslation();
  const s = useStore(store);
  const flash = useTapFlash();   // T-121: a colour swatch tap flashes the fronts the preview colour paints, then applies
  const [fit, setFit] = useState(0);
  const [feedback, setFeedback] = useState<string | null>(null);
  const [fbBusy, setFbBusy] = useState(false);
  const fbOnce = useRef(sendOnce()).current;   // T-057: one tap = one note (the send waits for the engine here)
  const [help, setHelp] = useState(false);
  const [advanced, setAdvanced] = useState(false);
  const [folders, setFolders] = useState(false);
  // T-048 phone (index.css variants: pport = upright phone < 600 px, pland = sideways ≤ 520 px high and ≤ 950 px wide, phone = either): the "more" menu (language, help, feedback) and the details sheet under the photo
  const [menu, setMenu] = useState(false);
  const [sheet, setSheet] = useState(false);
  // T-135: the phone's tool strip shows 4½ tiles; a chevron at its end edge scrolls it (owner's eye: it read as cut off)
  const strip = useRef<HTMLDivElement>(null);
  const [stripMore, setStripMore] = useState<{ over: boolean; end: boolean }>({ over: false, end: false });
  useEffect(() => {
    const el = strip.current;
    if (!el) return;
    const check = () => {
      const over = el.scrollWidth > el.clientWidth + 1;
      const end = Math.abs(el.scrollLeft) + el.clientWidth >= el.scrollWidth - 2;
      setStripMore((o) => (o.over === over && o.end === end ? o : { over, end }));
    };
    check();
    // @NATIVE_MIGRATION layout: ResizeObserver + scroll on the phone tool strip (chevron shown while it overflows); native: FlatList onContentSizeChange / onScroll
    const ro = new ResizeObserver(check);
    ro.observe(el);
    el.addEventListener('scroll', check, { passive: true });
    return () => { ro.disconnect(); el.removeEventListener('scroll', check); };
  }, [lean]);
  useEffect(() => { if (s.selectedFront || s.selectedLine) setSheet(true); }, [s.selectedFront, s.selectedLine]);
  useEffect(() => {
    if (!menu) return;
    // @NATIVE_MIGRATION keyboard: window keydown (Escape closes the phone menu); native: back gesture closes the sheet
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') setMenu(false); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [menu]);

  useEffect(() => { void store.getState().loadKitchens(); }, []);
  useEffect(() => blockPageZoom(), []);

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
      const arrow = { ArrowUp: [0, -1], ArrowDown: [0, 1], ArrowLeft: [-1, 0], ArrowRight: [1, 0] }[e.key] as [number, number] | undefined;
      if (mod && key === 'z' && !e.shiftKey) st.undo();
      else if (mod && (key === 'y' || (key === 'z' && e.shiftKey))) st.redo();
      else if (!mod && arrow && st.selectedLine) st.nudge(arrow[0], arrow[1]);   // D-80: ±1 px
      else if (!mod && (e.key === 'Delete' || e.key === 'Backspace') && st.selectedFront) st.remove();
      else if (e.key === 'Escape') { st.setTool('select'); st.set({ inspect: null }); }
      else return;
      e.preventDefault();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  const info = s.kitchens.find((k) => k.id === s.kitchen);
  const front = s.map?.fronts.find((f) => f.id === s.selectedFront) ?? null;
  const frontFills = s.map && front ? fillsOf(s.map).filter((f) => f.front === front.id) : [];
  const photoUrl = useMemo(() => (s.kitchen ? api.photoUrl(s.kitchen) : null), [s.kitchen]);
  const lang = i18n.language as Lang;
  const tool = (x: Tool) => s.setTool(s.tool === x ? 'select' : x);
  const toCheck = useMemo(() => (s.map ? partsToCheck(s.map, s.photo) : []), [s.map, s.photo]);
  const underChecks = useMemo(() => (s.map ? undersideChecks(s.map) : []), [s.map]);   // T-149: soft checks
  const openBays = useMemo(() => (s.map ? openBaysToCheck(s.map) : []), [s.map]);   // T-160: open bays to confirm (soft)
  const frontCheck = front ? toCheck.find((x) => x.id === front.id) : undefined;
  // a part whose size the photo can't fully show (listed to check, or already settled by the carpenter)
  const estimated = !!s.map && !!front && inQuote(front) && (!!frontCheck?.reasons.some((r) => r === 'outside' || r === 'behind' || r === 'appliance')
    || (sizeSettled(front) && partsToCheck({ ...s.map, fronts: s.map.fronts.map((f) => (f.id === front.id ? { ...f, checked: false, size_like: undefined } : f)) }, s.photo).some((x) => x.id === front.id)));
  const gaps = useMemo(() => (s.map ? towerGaps(s.map).length : 0), [s.map]);
  const appliances = useMemo(() => (s.map ? missingAppliances(s.map, s.agentMap).length : 0), [s.map, s.agentMap]);
  const undecided = !!front && front.quote === undefined && frontKind(front) === 'opening';
  const cls = front ? quoteClass(front) : null;
  // T-024 (D-178), feature flag `glass`: off = none of the glass controls below
  const glassUi = glassOn();
  const frontGlass = glassUi && !!front && isGlass(front);
  const hints = useMemo(() => (glassUi && s.map ? glassHints(s.map) : []), [glassUi, s.map]);
  const pair = useMemo(() => (s.map && front ? pairOf(sizePairs(s.map, true), front.id) : null), [s.map, front]);
  const hasPlinth = !!s.map?.fronts.some(isPlinth);
  const floorHint = useMemo(() => (s.map && front ? floorHints(s.map, s.photo).find((x) => x.id === front.id) ?? null : null), [s.map, s.photo, front]);
  const line = s.map && s.selectedLine && s.map.lines[s.selectedLine] ? s.selectedLine : null;
  const seam = s.map && line ? seamOf(s.map, line) : null;
  const gap = s.map && seam ? seamGap(s.map, seam.line) : null;
  const splittable = !!s.map && !!line && canSplitSeam(s.map, line);
  const allSeams = useMemo(() => (s.map ? splittableSeams(s.map).length : 0), [s.map]);
  const axis = s.map && line ? nudgeAxis(s.map, line) : null;
  // carpenter version: fronts are named by number only (owner's eye 12-16, B2); the internal version keeps map ids.
  // T-137 (CTO go): the number is the front's kitchen number – the one name on every screen and in the PDF – also in
  // the review's Fix step (before: the map ids there). Appliances and openings have no number: named by their kind.
  const shownIds = useMemo(() => numbers ?? editorNumbers(s.map, s.kitchen ?? ''), [numbers, s.map, s.kitchen]);
  const numbered = feat.numberIds;
  const idOf = useCallback((id: string) => {
    if (!numbered) return id;
    const n = shownIds.get(id);
    if (n !== undefined) return n;
    const f = s.map?.fronts.find((x) => x.id === id);
    return f ? t(kindKey(f)) : id;
  }, [numbered, shownIds, s.map, t]);

  function finish() {
    // owner 2026-12-05: "after approving a kitchen, I can't go back" – a second press reopens it
    if (finishedNow(s)) { s.reopen(); store.setState({ message: { code: 'info.reopened' } }); return; }
    const open = s.finish(false);
    if (!open.length) { store.setState({ message: { code: 'info.finished' } }); return; }
    if (!confirmReset(t('confirm.finish', { n: open.length, ids: open.map((x) => idOf(x.id)).join(', ') }))) return;
    s.finish(true);
    store.setState({ message: { code: 'info.finishedOpen', params: { n: open.length } } });
  }

  async function sendFeedback() {
    if (!feedback?.trim() || !fbOnce.start()) return;
    setFbBusy(true);
    try {
      // D-101: the open kitchen is attached when there is one, never required
      const r = await api.feedback({ screen: 'editor', text: feedback, t: new Date().toISOString(), ...(s.kitchen ? { kitchen: s.kitchen, base: s.base } : {}) });
      setFeedback(null);
      // T-047: the cloud app keeps a note it could not send on the device and says why (D-13)
      store.setState({ message: { code: r && r.state === 'refused' ? (r.kept ? 'info.feedbackRefusedKept' : 'info.feedbackRefusedDropped')
        : r && r.state === 'queued' ? (r.reason === 'busy' ? 'info.feedbackQueuedBusy' : r.reason === 'offline' ? 'info.feedbackQueuedOffline' : 'info.feedbackQueuedOther') : 'info.feedbackSent' } });
    } catch {
      store.setState({ message: { code: 'error.feedback' } });   // the text stays in the box
      fbOnce.open();                                               // ... and Send works again for it
    } finally { setFbBusy(false); }
  }

  return (
    <div className="flex h-full flex-col overflow-hidden bg-slate-900 text-slate-100">
      {/* ---- top bar: kitchen, map, status, undo / redo, the forward steps ---- */}
      {/* T-048 phone: one row – back, title, undo / redo, finish, "more", the next step; labels become accessible names */}
      <header className="no-select relative flex flex-wrap items-center gap-2 border-b border-slate-700 px-3 py-2
        phone:flex-nowrap phone:gap-1 phone:px-2 phone:py-1.5 phone:[&>button>span]:sr-only phone:[&>div>button>span]:sr-only">
        {onBack && <Btn onClick={onBack} label={t('shell.back')}><ArrowLeft size={18} className="rtl-flip" /></Btn>}
        <span className="me-1 font-semibold phone:min-w-0 phone:flex-1 phone:truncate">
          {phoneTitle ? <><span className="phone:hidden">{title ?? t('app.title')}</span><span className="big:hidden">{phoneTitle}</span></> : title ?? t('app.title')}
        </span>
        {edition === 'internal' && <span className="rounded bg-indigo-900 px-1.5 py-0.5 text-xs">{t('edition.internal')}</span>}
        {feat.folders && <button type="button" className="flex min-h-11 max-w-56 items-center gap-1 rounded-lg bg-slate-700 px-2"
          disabled={s.busy} onClick={() => setFolders(true)} aria-label={t('set.button')} title={s.setInfo?.path}>
          <FolderOpen size={18} /><span className="truncate">{s.setInfo?.name ?? t('set.button')}</span>
        </button>}
        {!onBack && <select
          className="min-h-11 rounded-lg bg-slate-700 px-2"
          value={s.kitchen ?? ''}
          onChange={(e) => e.target.value && void s.open(e.target.value, s.base)}
          aria-label={t('top.kitchen')}
        >
          <option value="">{t('top.pickKitchen')}</option>
          {s.kitchens.map((k) => (
            <option key={k.id} value={k.id}>{k.id}{k.edits.length ? ' ✎' : ''}{k.checked?.length ? ' ✓' : ''}</option>
          ))}
        </select>}
        {feat.mapSource && <div className="flex gap-1" role="group" aria-label={t('top.map')}>
          {MAP_SOURCES.map((m: MapSource) => (
            <Btn key={m} on={s.base === m} disabled={!s.kitchen || !info?.maps.includes(m)}
              onClick={() => s.kitchen && void s.open(s.kitchen, m)} label={t(`map.${m}`)} />
          ))}
        </div>}
        <span className="text-xs text-slate-300 phone:hidden">
          {s.kitchen ? `${s.fromEdit || s.edits ? t('top.editedCopy') : t('top.original')} · ${t('top.edits', { n: s.edits, count: s.edits })} · ${t(`save.${s.saveState}`)}` : ''}
        </span>
        <div className="ms-auto flex flex-wrap items-center gap-1.5 phone:flex-nowrap phone:gap-1">
          <Btn tight disabled={!s.past.length} onClick={s.undo} label={t('tool.undo')}><Undo2 size={18} /></Btn>
          <Btn tight disabled={!s.future.length} onClick={s.redo} label={t('tool.redo')}><Redo2 size={18} /></Btn>
          {s.map && (
            <>
              {!lean && <Btn on={finishedNow(s)} onClick={finish} label={t(finishedNow(s) ? 'finish.reopen' : 'finish.button')}><Flag size={18} /></Btn>}
              {feat.ownerCheck && <Btn on={!!s.map.owner_checked} onClick={() => s.setOwnerChecked(!s.map?.owner_checked)}
                label={t(s.map.owner_checked ? 'ownerCheck.on' : 'ownerCheck.off')}><CircleCheck size={18} /></Btn>}
            </>
          )}
          <button type="button" className="flex min-h-11 min-w-11 items-center justify-center rounded-lg bg-slate-700 big:hidden"
            aria-expanded={menu} aria-label={t('rail.more')} title={t('rail.more')} onClick={() => setMenu((x) => !x)}><EllipsisVertical size={18} /></button>
          {/* tablet: in the row as before (big:contents); phone: the "more" menu under the top bar */}
          <div className={`big:contents phone:absolute phone:end-2 phone:top-full phone:z-30 phone:mt-1 phone:flex phone:flex-col
            phone:items-stretch phone:gap-1.5 phone:rounded-xl phone:bg-slate-800 phone:p-2 phone:shadow-xl ${menu ? '' : 'phone:hidden'}`}
            onClick={() => setMenu(false)}>
          {s.kitchen && <span className="px-1 text-xs text-slate-300 big:hidden">{t(`save.${s.saveState}`)} · {t('top.edits', { n: s.edits, count: s.edits })} · {t('undoSteps', { n: s.past.length, count: s.past.length })}</span>}
          <Btn onClick={() => setLang(lang === 'he' ? 'en' : 'he')} label={t('lang.other')}><Languages size={18} /></Btn>
          {/* T-135: on a phone the view bar's switches are here too (as in the lean review screen, T-111 r2): precise and
              colour preview only here (in the bar they ran off the screen's edge), the two drag modes also in the bar */}
          <div className="contents big:hidden">
            <Btn quiet={lean} on={s.snapOn} onClick={() => s.set({ snapOn: !s.snapOn })} label={t('opt.snap')}><Magnet size={18} /></Btn>
            <Btn quiet={lean} on={s.rowMode} onClick={() => s.set({ rowMode: !s.rowMode })} label={t('opt.rowMode')}><RowMoveIcon size={18} /></Btn>
            {!lean && <Btn on={s.precise} disabled={!s.map} onClick={() => s.setPrecise(!s.precise)} label={t('opt.precise')}><Crosshair size={18} /></Btn>}
            {!lean && <Btn on={s.preview} onClick={() => s.set({ preview: !s.preview })} label={t('opt.preview')}>
              {s.preview ? <Eye size={18} /> : <EyeOff size={18} />}
            </Btn>}
          </div>
          <Btn tight onClick={() => setHelp(true)} label={t('help.button')}><CircleHelp size={18} /></Btn>
          <Btn tight onClick={() => { fbOnce.open(); setFbBusy(false); setFeedback(''); }} label={t('feedback.button')}><MessageSquare size={18} /></Btn>
          </div>
          {extra}
        </div>
      </header>
      {menu && <div className="fixed inset-0 z-20 big:hidden" onClick={() => setMenu(false)} />}

      {/* T-050 upright tablet under 1024 px (ntab): the tool column at the start, the photo over the details panel */}
      <div className="flex min-h-0 flex-1 pport:flex-col ntab:grid ntab:grid-cols-[auto_minmax(0,1fr)] ntab:grid-rows-[minmax(0,1fr)_auto]">
        {/* ---- tool rail (start side): the quick tools ---- */}
        {/* T-048 phone portrait: a bottom strip that scrolls sideways, under the photo and the details sheet; landscape: the side column scrolls.
            T-135: portrait shows 4½ tiles (the half tile says "more") and a chevron at the end edge that scrolls the strip */}
        <nav className="no-select flex w-20 shrink-0 flex-col gap-1.5 border-e border-slate-700 p-1.5
          ntab:row-span-2 ntab:overflow-y-auto pport:order-2 pport:w-full pport:flex-row pport:border-e-0 pport:border-t pland:w-auto pland:min-w-20 pland:overflow-y-auto pland:pb-6 pland:ed-fade-y" aria-label={t('rail.title')}>
          <div ref={strip} data-rail-strip className="contents pport:flex pport:min-w-0 pport:flex-1 pport:flex-row pport:gap-1.5 pport:overflow-x-auto">
          <div className="contents big:hidden">
            <RailBtn on={sheet} onClick={() => setSheet((x) => !x)} label={t('rail.details')}><PanelBottom size={20} /></RailBtn>
          </div>
          <RailBtn on={s.tool === 'select'} disabled={!s.map} onClick={() => s.setTool('select')} label={t('rail.select')}><MousePointer2 size={20} /></RailBtn>
          <RailBtn on={s.tool === 'add'} disabled={!s.map} onClick={() => tool('add')} label={t('tool.add')}><SquarePlus size={20} /></RailBtn>
          <RailBtn on={s.tool === 'join'} disabled={!front} onClick={() => tool('join')} label={t('tool.join')}><Combine size={20} /></RailBtn>
          {!lean && <>
            <RailBtn on={s.tool === 'behind'} disabled={!front} onClick={() => tool('behind')} label={t('tool.behind')}><Layers size={20} /></RailBtn>
            <RailBtn on={s.tool === 'copy'} disabled={!front} onClick={() => tool('copy')} label={t('tool.copy')}><Copy size={20} /></RailBtn>
            <RailBtn on={s.tool === 'like'} disabled={!front} onClick={() => tool('like')} label={t('tool.like')}><Scaling size={20} /></RailBtn>
            <RailBtn on={s.tool === 'fill'} onClick={() => tool('fill')} label={t('tool.fill')}><PaintBucket size={20} /></RailBtn>
          </>}
          <RailBtn disabled={!front} onClick={s.remove} label={t('front.delete')}><Trash2 size={20} /></RailBtn>
          <div className="mt-auto" />
          {!lean && <RailBtn on={advanced} onClick={() => { if (!advanced) setSheet(true); setAdvanced((x) => !x); }} label={t('adv.button')}><SlidersHorizontal size={20} /></RailBtn>}
          </div>
          {stripMore.over && (
            <button type="button" data-rail-more aria-label={t('rail.scroll')} title={t('rail.scroll')} disabled={stripMore.end}
              onClick={() => strip.current?.scrollBy({ left: (lang === 'he' ? -1 : 1) * strip.current.clientWidth * 0.75, behavior: 'smooth' })}
              className="hidden min-h-11 w-11 shrink-0 items-center justify-center self-stretch rounded-lg bg-slate-600 text-slate-100 disabled:opacity-40 pport:flex">
              <ChevronRight size={22} className="rtl-flip" />
            </button>
          )}
        </nav>

        {/* ---- photo + view bar ---- */}
        <main className="relative flex min-w-0 flex-1 flex-col pport:min-h-0 ntab:min-h-0">
          <div className="relative min-h-0 flex-1">
            <EditorCanvas store={store} photoUrl={photoUrl} fitSignal={fit} idOf={idOf} review={lean ? { fitFronts: true } : undefined}
              flash={flash.flashing ? { key: flash.flashing, still: flash.still } : null} />
            {!s.kitchen && <p className="absolute inset-0 flex items-center justify-center text-slate-400">{t('hint.pick')}</p>}
            <div data-ed-overlay="badge" className="pointer-events-none absolute start-2 top-2 rounded bg-black/60 px-2 py-1 text-xs phone:max-w-[calc(50%-0.75rem)]">
              {t('label.preview')}{s.inspect !== null ? ` · ${t('view.inspecting', { id: s.selectedFront ? idOf(s.selectedFront) : '' })}` : ''}
            </div>
            {s.tool !== 'select' && (
              <div data-ed-overlay="hint" className="pointer-events-none absolute end-2 top-2 rounded bg-black/70 px-2 py-1 text-xs text-amber-300 phone:max-w-[calc(50%-0.75rem)]">{t(`hint.${s.tool}`)}</div>
            )}
            {s.message && (
              <div role="status"
                className={`absolute bottom-2 start-2 end-2 rounded-lg px-3 py-2 text-sm ${s.message.code.startsWith('info.') ? 'bg-slate-700/90' : 'bg-rose-900/90'}`}>
                {t(messageFor(s.message.code, edition), s.message.params)}
              </div>
            )}
            {/* T-156 r5: the straighten can wait seconds while the server finds the photo's handles; say so, pause editing
                visibly, and let it be cancelled (the map then stays as it is) */}
            {s.straightening && (
              <div data-ed-overlay="straightening" role="status" aria-live="polite"
                className="absolute inset-x-2 bottom-2 flex flex-wrap items-center gap-3 rounded-lg bg-slate-800/95 px-3 py-2 text-sm text-slate-100 ring-1 ring-amber-300/60">
                <LoaderCircle size={18} className="shrink-0 animate-spin text-amber-300" aria-hidden="true" />
                <span className="min-w-0 flex-1">{t('tool.straightenWorking')}</span>
                <button type="button" onClick={() => s.cancelStraighten()}
                  className="min-h-11 min-w-11 rounded-lg bg-slate-600 px-4 font-medium text-white active:bg-slate-500">
                  {t('tool.straightenCancel')}
                </button>
              </div>
            )}
          </div>
          {/* T-135: on a phone the bar holds the whole-photo button, the zoom row and the two drag modes (icon only), in one row
              that is seen whole (precise and colour preview went to the top bar's menu, the modes are there too); it wraps rather than scrolling, so the colour chips are never cut either.
              The narrow upright tablet keeps its one scrolling row (T-050) */}
          <footer className="no-select flex flex-wrap items-center gap-1.5 border-t border-slate-700 px-2 py-1.5
            phone:gap-1 phone:[&_span]:whitespace-nowrap
            ntab:flex-nowrap ntab:overflow-x-auto ntab:[&>*]:shrink-0 ntab:[&_span]:whitespace-nowrap ntab:pe-6 ntab:ed-fade-x">
            <Btn small disabled={!s.map} onClick={() => { s.set({ inspect: null }); setFit((x) => x + 1); }} label={t('tool.fit')}><Maximize size={16} /></Btn>
            <span className="flex items-center gap-1" role="group" aria-label={t('view.inspect')}>
              <ZoomIn size={16} className="text-slate-400 max-[369px]:hidden" />
              {INSPECT_MARGINS.map((m) => (
                <Btn small key={m} on={s.inspect === m} disabled={!front}
                  onClick={() => s.set({ inspect: s.inspect === m ? null : m })} label={t('view.margin', { pct: Math.round(m * 100) })} ltr />
              ))}
            </span>
            {/* T-135 r2 (owner's eye): the two drag modes stay in sight on a phone too, icon only (name on a long press) */}
            <Btn small iconOnPhone quiet={lean} on={s.snapOn} onClick={() => s.set({ snapOn: !s.snapOn })} label={t('opt.snap')}><Magnet size={16} /></Btn>
            <Btn small iconOnPhone quiet={lean} on={s.rowMode} onClick={() => s.set({ rowMode: !s.rowMode })} label={t('opt.rowMode')}><RowMoveIcon size={16} /></Btn>
            {!lean && <span className="contents phone:hidden"><Btn small on={s.precise} disabled={!s.map} onClick={() => s.setPrecise(!s.precise)} label={t('opt.precise')}><Crosshair size={16} /></Btn></span>}
            {!lean && <span className="contents phone:hidden"><Btn small on={s.preview} onClick={() => s.set({ preview: !s.preview })} label={t('opt.preview')}>
              {s.preview ? <Eye size={16} /> : <EyeOff size={16} />}
            </Btn></span>}
            {!lean && s.preview && SWATCHES.map(([c, name]) => (
              <button key={c} type="button" aria-label={t(`swatch.${name}`)} aria-pressed={s.previewColor === c} data-swatch={name}
                onClick={() => flash.tap(c, s.previewColor, paintTargetIds(s.map).length, () => store.getState().set({ previewColor: c }))}
                className={`h-11 w-11 rounded-lg border-2 ${s.previewColor === c ? 'border-amber-400' : 'border-slate-600'}`}
                style={{ background: c }} />
            ))}
          </footer>
        </main>

        {/* ---- inspector (end side): Advanced drawer, then what fits the selection ---- */}
        {/* T-048 phone: the details (rail "Details"), never over the photo – portrait: a sheet between the photo and the tool strip; landscape: the side panel */}
        <aside className={`no-select flex w-72 shrink-0 flex-col gap-3 overflow-y-auto border-s border-slate-700 p-3
          pport:order-1 pport:max-h-[34dvh] pport:w-full pport:border-s-0 pport:border-t pport:p-2
          ntab:max-h-[38dvh] ntab:w-auto ntab:border-s-0 ntab:border-t ${sheet ? '' : 'phone:hidden'}`}>
          {advanced && (
            <section className="flex flex-col gap-1.5 rounded-lg border border-slate-600 p-2">
              <div className="flex items-center justify-between font-medium">
                {t('adv.title')}
                <button type="button" className="min-h-11 min-w-11" onClick={() => setAdvanced(false)} aria-label={t('help.close')}><X size={18} /></button>
              </div>
              <label className="flex items-center gap-2 text-sm">
                {t('opt.snapRange', { n: s.snapPx })}
                <input type="range" min={3} max={30} step={1} value={s.snapPx} className="flex-1"
                  onChange={(e) => s.set({ snapPx: Number(e.target.value) })} />
              </label>
              {feat.straighten && <Btn disabled={!s.map || s.busy} onClick={() => void s.straighten()} label={t('tool.straighten')}><Ruler size={18} /></Btn>}
              <Btn disabled={!s.map || s.busy || !allSeams} onClick={() => void s.splitSeam(true)} label={t('seam.splitAll', { n: allSeams })}><Split size={18} /></Btn>
              {s.map && (
                <div className="flex flex-col gap-1 text-xs text-slate-300">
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
                </div>
              )}
              <Btn disabled={!s.kitchen} onClick={() => { if (confirmReset(t('confirm.reset'))) void s.resetToOriginal(); }} label={t('tool.reset')}>
                <RotateCcw size={18} />
              </Btn>
            </section>
          )}

          {s.map && <p className="text-xs text-slate-400 phone:hidden">{t('undoSteps', { n: s.past.length, count: s.past.length })}</p>}

          {/* selected line: seam (two edges), nudge, last move */}
          {line && s.tool === 'select' && (
            <section className="flex flex-col gap-1.5 rounded-lg bg-slate-800 p-2 text-sm">
              <div className="font-semibold">{t('line.title')} <span dir="ltr">{line}</span></div>
              <p className="text-xs text-cyan-300">{t('hint.line')}</p>
              {seam && gap !== null && <p className="text-xs text-slate-300">{t('seam.info', { gap })}</p>}
              {splittable && <Btn disabled={s.busy} onClick={() => void s.splitSeam(false)} label={t('seam.split')}><Split size={18} /></Btn>}
              {<Btn on={s.edgeOnly} onClick={() => s.set({ edgeOnly: !s.edgeOnly })} label={t('seam.edgeOnly')}><Split size={18} /></Btn>}
              {axis && (
                <div className="flex items-center gap-1.5">
                  <span className="text-xs text-slate-400">{t('nudge.title')}</span>
                  {axis === 'y' ? (
                    <>
                      <Btn onClick={() => s.nudge(0, -1)} label={t('nudge.up')}><ArrowUp size={18} /></Btn>
                      <Btn onClick={() => s.nudge(0, 1)} label={t('nudge.down')}><ArrowDown size={18} /></Btn>
                    </>
                  ) : (
                    <>
                      <Btn onClick={() => s.nudge(-1, 0)} label={t('nudge.left')}><ArrowLeft size={18} /></Btn>
                      <Btn onClick={() => s.nudge(1, 0)} label={t('nudge.right')}><ArrowRight size={18} /></Btn>
                    </>
                  )}
                </div>
              )}
              {s.lastMove && (
                <div className="rounded bg-slate-900/60 p-1.5 text-xs">
                  <div className="font-medium">{t('move.title')}</div>
                  {Object.entries(s.lastMove.lines).map(([n, px]) => (
                    <div key={n} className="flex justify-between gap-2"><span dir="ltr">{n}</span><span dir="ltr">{px.toFixed(1)} px</span></div>
                  ))}
                  <div className="text-slate-400">
                    {s.lastMove.snapped ? t('move.snapped') : t('move.notSnapped', { why: s.lastMove.snapAction ?? '-' })}
                  </div>
                </div>
              )}
            </section>
          )}

          {front ? (
            <section className="flex flex-col gap-1.5 rounded-lg bg-slate-800 p-2">
              <div className="flex items-center gap-2 text-base font-semibold">
                <span className="inline-block h-4 w-4 rounded border border-slate-400" style={{ background: KIND_TINT[frontKind(front)].replace(/[\d.]+\)$/, '0.8)') }} />
                {t('front.selected', { id: idOf(front.id) })} · {t(kindKey(front))}
                <button type="button" className="ms-auto min-h-11 min-w-11" onClick={() => s.selectFront(null)} aria-label={t('front.deselect')}><X size={18} /></button>
              </div>
              <div className={`text-xs ${undecided ? 'text-amber-300' : inQuote(front) ? 'text-emerald-300' : 'text-slate-400'}`}>
                {frontGlass ? t(glassIncluded(front) ? 'glass.isIncluded' : cls === 'paintOnly' ? 'front.isPaintOnly' : 'glass.isOut')
                  : undecided ? t(isPlinth(front) ? 'check.plinth' : 'check.opening') : inQuote(front) ? t('front.isInQuote')
                  : cls === 'paintOnly' ? t('front.isPaintOnly') : cls === 'notReplaced' && classChoices(front).length ? t('front.isNotReplaced') : t('front.isOutOfQuote')}
              </div>
              {(estimated || front.checked || front.size_like) && (
                <div className="flex flex-col gap-1 rounded bg-amber-900/40 p-1.5 text-xs">
                  {frontCheck && <span>{frontCheck.reasons.map((r) => t(`check.${r}`, { n: frontCheck.outside })).join(' · ')}</span>}
                  {estimated && !sizeSettled(front) && <span className="text-slate-200">{t('front.estimated')}</span>}
                  {s.map && appliancesOver(s.map, front.id).map((a) => (
                    <Btn key={a} onClick={() => s.behindOf(a)} label={t('appliance.behind', { id: idOf(a) })}><Layers size={18} /></Btn>
                  ))}
                  {front.size_like ? (
                    <Btn on onClick={() => s.sizeLike(null)} label={`${t('front.sizeLike', { id: front.size_like ? idOf(front.size_like) : '' })} ✕`}><Scaling size={18} /></Btn>
                  ) : (
                    <>
                      <Btn on={!!front.checked} onClick={() => s.setChecked(!front.checked)} label={t(front.checked ? 'front.checked' : 'front.sizeOpen')}>
                        {front.checked ? <CircleCheck size={18} /> : <X size={18} />}
                      </Btn>
                      {!front.checked && <Btn on={s.tool === 'like'} onClick={() => tool('like')} label={t('tool.like')}><Scaling size={18} /></Btn>}
                    </>
                  )}
                </div>
              )}
              {/* owner 12-12 (I43): "same size as…" also for a fully visible front, e.g. one seen at an angle */}
              {!estimated && !front.checked && !front.size_like && inQuote(front) && (
                <Btn small on={s.tool === 'like'} onClick={() => tool('like')} label={t('tool.like')}><Scaling size={16} /></Btn>
              )}
              {frontFills.length > 0 && (
                <div className="flex flex-col gap-1 rounded bg-yellow-900/40 p-1.5 text-xs">
                  <span>{t('front.fillCount', { n: frontFills.length })}</span>
                  <div className="flex flex-wrap gap-1">
                    {frontFills.some((f) => f.id === s.lastFill) && (
                      <>
                        <Btn small onClick={() => { const px = currentPixels(); if (px) s.fillMore(px, 1); }} label={t('front.fillMore')} />
                        <Btn small onClick={() => { const px = currentPixels(); if (px) s.fillMore(px, -1); }} label={t('front.fillLess')} />
                      </>
                    )}
                    <Btn small onClick={() => s.clearFrontFills()} label={t('front.fillClear')} />
                  </div>
                </div>
              )}
              {/* compact: the inspector must fit the tablet screen without scrolling (D-80; owner 12-12) */}
              <div className="grid grid-cols-4 gap-1 pport:grid-cols-3 pland:grid-cols-2">
                {/* T-024 flag on (owner-eye r3 #2): no Glass in the kind row; a glass front keeps its kind lit */}
                {SETTABLE_KINDS.filter((k) => !(glassUi && k === 'glass')).map((k) => (
                  <Btn small key={k} on={(glassUi ? shownKind(front) : frontKind(front)) === k} onClick={() => s.setKind(k)}
                    label={t(k === 'glass' && glassIncluded(front) ? 'glass.kindIncluded' : `kind.${k}`)} />
                ))}
              </div>
              <div className="flex flex-wrap gap-1.5">
                <Btn small onClick={() => s.split('v')} label={t('front.splitV')}><Columns2 size={16} /></Btn>
                <Btn small onClick={() => s.split('h')} label={t('front.splitH')}><Rows2 size={16} /></Btn>
                <Btn small onClick={s.square} label={t('front.square')}><RectangleHorizontal size={16} /></Btn>
              </div>
              <div className="flex flex-wrap gap-1.5">
                {isPlinth(front) ? (
                  <Btn on={inQuote(front)} onClick={() => s.setQuote(!inQuote(front))} label={t(inQuote(front) ? 'plinth.replace' : 'plinth.keep')} />
                ) : frontKind(front) === 'opening' ? (
                  <>
                    <Btn onClick={() => s.setKind('door')} label={t('opening.paint')} />
                    <Btn on={front.quote === false} onClick={() => s.setQuote(false)} label={t('opening.leave')} />
                  </>
                ) : frontGlass || classChoices(front).length ? null : neverQuoted(front) ? (
                  <p className="text-xs text-slate-400">{t('front.neverQuoted')}</p>
                ) : (
                  <Btn on={inQuote(front)} onClick={() => s.setQuote(!inQuote(front))} label={t('front.inQuote')} />
                )}
                {!isPlinth(front) && !isUnderside(front) && <Btn small on={!!front.sink} onClick={s.underSink} label={t('front.underSink')}><Droplet size={16} /></Btn>}
              </div>
              {s.map && canMark(s.map, front.id) && (
                <UndersideBox map={s.map} id={front.id} idOf={idOf} doorsOn={s.tool === 'doors'}
                  onCover={(patch) => s.setCover(patch)} onDoors={() => tool('doors')} onStrip={s.addUndersideStrip} />
              )}
              {isUnderside(front) && <p className="text-xs text-slate-400">{t('underside.drawHint')}</p>}
              {/* D-96 classes, T-131 part 1 (D-289): in quote / not in quote / not a front; out of the quote, a reason:
                  not our work (not painted) or can't be measured in this photo (painted, "measure on site" in the quote) */}
              {classChoices(front).length > 0 && cls && (
                <div className="flex flex-col gap-1" role="group" aria-label={t('quoteClass.title')} data-quote-class="">
                  <div className="grid grid-cols-3 gap-1">
                    <Btn small on={cls === 'quoted'} onClick={() => s.setClass('quoted')} label={t('quoteClass.quoted')} />
                    <Btn small on={quoteChoice(cls) === 'notQuoted'} onClick={() => quoteChoice(cls) !== 'notQuoted' && s.setClass(notQuotedClass(cls))}
                      label={t('quoteClass.notQuoted')} />
                    <Btn small onClick={() => s.setClass('notFront')} label={t('quoteClass.notFront')} />
                  </div>
                  {quoteChoice(cls) === 'notQuoted' && (
                    <div className="flex flex-col gap-1 rounded border border-slate-600 p-1.5" data-not-quoted-reason="">
                      <span className="text-xs text-slate-300" id="nq-why">{t('quoteClass.why')}</span>
                      <div className="grid grid-cols-2 gap-1" role="radiogroup" aria-labelledby="nq-why">
                        {NOT_QUOTED_REASONS.map((r) => (
                          <button key={r} type="button" role="radio" aria-checked={cls === r} onClick={() => cls !== r && s.setClass(r)}
                            className={`flex min-h-11 items-center justify-center rounded-lg px-2 text-center text-xs font-medium
                              ${cls === r ? 'bg-amber-400 text-slate-900' : 'bg-slate-700 text-slate-100'}`}>
                            {t(`quoteClass.reason.${r}`)}
                          </button>
                        ))}
                      </div>
                      <p className="text-xs text-slate-400">{t(cls === 'paintOnly' ? 'quoteClass.hintPaintOnly' : 'quoteClass.hintNotReplaced')}</p>
                    </div>
                  )}
                  <p className="text-xs text-slate-400">{t('quoteClass.hint')}</p>
                </div>
              )}
              {/* T-024 (D-178): glass is left as it is and out of the quote; the carpenter includes it by hand */}
              {glassUi && glassToggleFor(front) && (
                <div className="flex flex-col gap-1 rounded border border-cyan-700/60 p-1.5" role="group" aria-label={t('glass.title')}>
                  {glassHintOpen(front) && (
                    <div className="flex flex-col gap-1 rounded bg-cyan-900/50 p-1.5 text-xs">
                      <span>{t('glass.hint', { id: idOf(front.id) })}</span>
                      <Btn small onClick={() => s.acceptGlassHint(front.id)} label={t('glass.accept')} />
                    </div>
                  )}
                  {/* owner-eye r3 #2: one glass control – with an open hint the hint box's "Mark as glass" is it */}
                  {!glassHintOpen(front) && (
                    <div className="grid grid-cols-2 gap-1">
                      <Btn small on={frontGlass} onClick={() => s.setGlass(!frontGlass)} label={t('glass.toggle')} />
                      {frontGlass && <Btn small on={front.quote === true} onClick={() => s.setGlassInclude(front.quote !== true)} label={t('glass.include')} />}
                    </div>
                  )}
                </div>
              )}
              {isPlinth(front) && <p className="text-xs text-slate-400">{t('plinth.hint')}</p>}
              {floorHint && (
                <Btn onClick={() => s.reachFloorLike(floorHint.like)} label={t('front.reachFloor', { id: idOf(floorHint.like) })}><Rows2 size={18} /></Btn>
              )}
              {pair && (
                <Btn on={!front.own_size} onClick={() => s.setSameSize(!!front.own_size)}
                  label={t(pair.axis === 'w' ? 'front.sameWidth' : pair.sure ? 'front.sameSize' : 'front.sameSizeLikely', { id: idOf(pair.other), pct: Math.round(pair.diff * 100) })}><Equal size={18} /></Btn>
              )}
              {!!front.behind?.length && (
                <div className="flex flex-wrap items-center gap-1.5 text-xs">
                  {t('front.behindList')}
                  {front.behind.map((id) => (
                    <Btn key={id} onClick={() => s.behindOf(id)} label={`${idOf(id)} ✕`} />
                  ))}
                </div>
              )}
            </section>
          ) : s.map && (
            <section className="flex flex-col gap-1 rounded-lg bg-slate-800 p-2 text-xs">
              <div className="font-medium">{t('check.title', { n: toCheck.length + underChecks.length + openBays.length })}</div>
              {toCheck.length === 0 && underChecks.length === 0 && openBays.length === 0 && <span className="text-slate-400">{t('check.none')}</span>}
              {underChecks.map((x) => (
                <button key={`${x.code}:${x.id}`} type="button" onClick={() => s.selectFront(x.id)} data-underside-check=""
                  className="min-h-11 rounded bg-amber-900/50 px-2 text-start">{t(x.code, { id: idOf(x.id) })}</button>
              ))}
              {toCheck.map((x) => (
                <button key={x.id || 'kitchen'} type="button" onClick={() => { if (x.id) s.selectFront(x.id); }}
                  className="min-h-11 rounded bg-amber-900/50 px-2 text-start">
                  {x.id && <><span dir="ltr">{idOf(x.id)}</span>: </>}{x.reasons.map((r) => t(`check.${r}`, { n: x.outside })).join(' · ')}
                </button>
              ))}
              {openBays.map((h) => {
                // T-160 r2: a calmer card than the warnings (the hints' tone); each names its place by the neighbouring
                // front's plain number (D-312); tapping the question picks it, so its box stands out on the photo
                const near = s.map ? openBayNear(s.map, h) : null;
                const picked = s.selectedOpenBay === h.id;
                return (
                  <div key={h.id} className={`flex flex-col gap-1 rounded bg-cyan-900/40 p-1.5 ${picked ? 'ring-2 ring-inset ring-amber-400' : ''}`}
                    role="group" aria-label={t('check.openBay')} data-open-bay={h.id} data-picked={picked ? '' : undefined}>
                    <button type="button" aria-pressed={picked} onClick={() => s.pickOpenBay(picked ? null : h.id)}
                      className="min-h-11 rounded px-1 text-start font-medium">
                      {t('check.openBay')}{near && <> <span className="whitespace-nowrap">· {t('openBay.place', { name: idOf(near) })}</span></>}
                    </button>
                    <span className="text-slate-300">{t('openBay.note')}</span>
                    <div className="flex flex-wrap gap-1.5">
                      <Btn small onClick={() => s.answerOpenBay(h.id, 'front')} label={t('openBay.front')} />
                      <Btn small onClick={() => s.answerOpenBay(h.id, 'open')} label={t('openBay.open')} />
                    </div>
                  </div>
                );
              })}
              {hints.length > 0 && (
                <div className="flex flex-col gap-1 rounded bg-cyan-900/40 p-1.5" role="group" aria-label={t('glass.hintsTitle', { n: hints.length })}>
                  <div className="font-medium">{t('glass.hintsTitle', { n: hints.length })}</div>
                  {hints.map((id) => (
                    <div key={id} className="flex items-center gap-1.5">
                      <button type="button" onClick={() => s.selectFront(id)} className="min-h-11 flex-1 rounded bg-slate-700 px-2 text-start">
                        {t('glass.hint', { id: idOf(id) })}
                      </button>
                      <Btn small onClick={() => s.acceptGlassHint(id)} label={t('glass.accept')} />
                    </div>
                  ))}
                </div>
              )}
              {!hasPlinth && <Btn small on={!!s.map.no_plinth} onClick={() => s.setNoPlinth(!s.map?.no_plinth)} label={t('plinth.none')} />}
              {!hasPlinth && <Btn small on={!!s.map.tile_plinth} onClick={() => s.setTilePlinth(!s.map?.tile_plinth)} label={t('plinth.tile')} />}
              {gaps > 0 && <Btn small onClick={s.closeGaps} label={gaps === 1 ? t('tower.closeGap') : t('tower.closeGaps', { n: gaps })} />}
              {feat.agentAppliances && appliances > 0 && <Btn small onClick={s.addAgentAppliances} label={t('appliance.addFound', { n: appliances })} />}
            </section>
          )}
        </aside>
      </div>
      {footer}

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

      {folders && (
        <SetDialog api={api} current={s.setInfo?.path ?? null} recent={s.setInfo?.recent ?? []}
          onOpen={(p) => s.openSet(p)} onClose={() => setFolders(false)} />
      )}

      {feedback !== null && (
        <div className="absolute inset-0 flex items-center justify-center bg-black/60">
          {/* T-047 r2 (owner's eye): no raw id and no how-to line in the box; the open kitchen's id is still sent */}
          <div className="flex w-96 max-w-[95vw] flex-col gap-2 rounded-xl bg-slate-800 p-4">
            <div className="font-medium">{t('feedback.title')}</div>
            <textarea autoFocus className="min-h-28 rounded bg-slate-900 p-2" value={feedback} aria-label={t('feedback.title')} onChange={(e) => setFeedback(e.target.value)} />
            <div className="flex justify-end gap-2">
              <Btn onClick={() => setFeedback(null)} label={t('feedback.cancel')} />
              <Btn on disabled={fbBusy || !feedback.trim()} onClick={() => void sendFeedback()} label={t('feedback.send')} />
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

// help notes approved by the owner (D-69: I10, I17, I20, I21, I25)
const HELP_ITEMS = ['stylus', 'cornerPanels', 'recessed', 'shortTop', 'plinth', 'gaps', 'overhang'] as const;

// @NATIVE_MIGRATION navigation: window.confirm; native: Alert.alert
function confirmReset(text: string): boolean {
  return window.confirm(text);
}
