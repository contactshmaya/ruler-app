// @NATIVE_MIGRATION photo: <img> with a CSS transform for pinch-zoom / pan, ResizeObserver + getBoundingClientRect + offsetLeft to turn a touch into box px, pointer capture (maths in core/zoom.ts); on a sideways phone a ResizeObserver on the page + getComputedStyle size the picture to the room under the bars (T-067, core previewFitHeight); on a sideways tablet matchMedia moves the photo chips into the top bar (T-152 r3); native: an Image in a gesture-handler view with the same core maths.
// Colour preview of one photo (server render, $0, refused on any paint outside the fronts). Always labelled
// "preview" (app-CLAUDE §6: no screen claims measurement accuracy).
// T-023 (flag `straighten`, off = this screen exactly as before): a second button "Align fronts" (D-176 step 2) after
// the as-is preview, on checked maps only (D-177); then a toggle As is | Aligned. Rules in core/straighten.ts.
import { useEffect, useMemo, useRef, useState, type CSSProperties, type PointerEvent } from 'react';
import { useTranslation } from 'react-i18next';
import { useStore } from 'zustand';
import { AlignCenterVertical, Check, Palette, PenLine } from 'lucide-react';
import { go } from '../../adapters/nav';
import { mappedFirst } from '../../core/photoPick';
import { previewFitHeight, previewPhase, previewTag, swatchState, swatchTap } from '../../core/previews';
import { jobOpen, reasonText } from '../../core/shell';
import { straightenKey, straightenScreen, type NotShownCode } from '../../core/straighten';
import { client, flags, shellStore, straightenStore } from './deps';
import { ReasonBanner, Stepper, TopBar, useEngineImage } from './parts';
import { isTap } from '../../core/scalePoints';
import type { Pt } from '../../core/schema';
import { clipInset, isDoubleTap, type Frame } from '../../core/zoom';
import { useZoom, ZoomButtons } from '../zoom';
import { parseMap } from '../../core/schema';
import { migrateMap } from '../../core/classes';
import { paintTargets } from '../../core/tapFlash';
import { FlashOverlay, useTapFlash } from '../tapFlash';
import { TurnHint } from '../TurnHint';
import { SummaryBar } from './SummaryBar';
import { JOB_COLOURS, startColour, type JobLook } from '../../core/setupSteps';
import { quoteBackend } from '../quote/deps';
import { DoorIcon } from '../DoorIcon';

// neutral swatches only (no supplier catalogue colours without permission) – same set as the editor's preview and the
// job setup (T-123: core/setupSteps.ts JOB_COLOURS)
const SWATCHES = JOB_COLOURS;
/** T-152: px kept free between the colour card and the bottom bar on a tablet. */
const PREVIEW_CARD_SPARE = 4;
/** T-152 r3: a tablet held sideways (shell.css's tablet media, landscape). */
const SIDE_TABLET = '(orientation: landscape) and (min-width: 600px) and (min-height: 521px), (orientation: landscape) and (min-width: 951px)';
function useMedia(q: string): boolean {
  const [on, setOn] = useState(() => typeof window !== 'undefined' && window.matchMedia(q).matches);   // no window: markup tests
  useEffect(() => {
    const m = window.matchMedia(q);
    const f = () => setOn(m.matches);
    f();
    m.addEventListener('change', f);
    return () => m.removeEventListener('change', f);
  }, [q]);
  return on;
}

// one message key per engine "not shown" code (written out, so the i18n test checks each one)
const NOT_SHOWN_TEXT: Record<NotShownCode, string> = {
  not_checked: 'preview.straighten.notShown.not_checked', wide_lens: 'preview.straighten.notShown.wide_lens',
  no_fronts: 'preview.straighten.notShown.no_fronts', weak_vp: 'preview.straighten.notShown.weak_vp',
  qa_failed: 'preview.straighten.notShown.qa_failed', other: 'preview.straighten.notShown.other',
};

export default function Preview({ job, photo }: { job: string; photo: string }) {
  const { t } = useTranslation();
  const s = useStore(shellStore);
  const [color, setColorNow] = useState(SWATCHES[0]![0]);
  // T-123: the door style and colour chosen in the job setup (device); the colour is the preview's first colour
  const [look, setLook] = useState<JobLook | null>(null);
  const lookRef = useRef<JobLook | null>(null);
  const picked = useRef(false);
  const setColor = (c: string) => { picked.current = true; setColorNow(c); };   // the carpenter's own pick wins
  useEffect(() => {
    let on = true;
    void quoteBackend.loadJobLook?.(job).then((l) => {
      if (!on || !l) return;
      setLook(l);
      lookRef.current = l;
      if (!picked.current) setColorNow(startColour(l));
    }, () => { /* none kept: the default colour */ });
    return () => { on = false; };
  }, [job]);
  // T-137 (d): another photo starts from the job's colour, never the pick made on the photo before (its own picture's
  // colour shows as soon as it has one)
  const firstPhoto = useRef(photo);
  useEffect(() => {
    if (firstPhoto.current === photo) return;
    firstPhoto.current = photo;
    picked.current = false;
    setColorNow(lookRef.current ? startColour(lookRef.current) : SWATCHES[0]![0]);
  }, [photo]);
  // T-121: a colour tap first flashes the fronts the render paints (quoted + "paint, don't quote"; never "client keeps
  // it" or a part that is not a front), read from the photo's latest map ($0), then the colour is chosen
  const flash = useTapFlash();
  const [targets, setTargets] = useState<Pt[][]>([]);
  const mapVersion = s.maps[photo];
  useEffect(() => {
    let on = true;
    setTargets([]);
    if (mapVersion == null) return;
    client.getMap(photo).then((mv) => {
      const r = mv?.map ? parseMap(mv.map) : null;
      if (on) setTargets(r?.ok ? paintTargets(migrateMap(r.map).map) : []);
    }).catch(() => { /* no flash; the colour still applies */ });
    return () => { on = false; };
  }, [photo, mapVersion]);
  useEffect(() => {
    void shellStore.getState().loadHealth();
    // T-041: always (re)read the job's maps, so a photo mapped by hand since shows as mapped; the same job keeps its
    // previews (shellStore.openProject clears them only for another job)
    void shellStore.getState().openProject(job);
  }, [job]);

  const p = s.project?.project_id === job ? s.project : null;
  const photos = p?.photos ?? [];
  const n = photos.findIndex((x) => x.photo_id === photo) + 1;
  // T-041 (D-210): every photo of the job as a chip, mapped ones first; each photo keeps its own preview (shellStore)
  const ids = photos.map((x) => x.photo_id);
  const isMapped = (id: string) => s.maps[id] != null;
  const chips = mappedFirst(ids, isMapped);
  const pv = s.previews[photo];
  // T-041b: a photo without a map can't be painted: no preview button, the reason instead (null = read, no map;
  // undefined = not read yet, the button waits)
  const noMap = s.maps[photo] === null;
  // asked (request on its way) or running on the server: the button waits (the store also starts only one)
  const running = jobOpen(pv?.job ?? undefined) || (!!pv && !pv.job && !pv.error);
  const done = pv?.job?.status === 'done' ? pv.job : null;

  // T-023 "align fronts": flag off → sv.show false, sv.toggle false, the shown image is `done` as before
  const st = useStore(straightenStore);
  useEffect(() => { if (flags.straighten) void straightenStore.getState().loadMap(photo); }, [photo]);
  useEffect(() => { if (flags.straighten) straightenStore.getState().noteAsIs(photo, done); }, [photo, done]);
  const mc = st.maps[photo];
  // T-137 (d): the colour of the picture on screen (or on its way), the carpenter's pick only before the first preview
  const shownColour = swatchState({ pv, busy: false, chosen: color }).tick;
  const key = mc?.version != null ? straightenKey(photo, shownColour, mc.version) : null;
  const sv = straightenScreen({ flag: flags.straighten, server: s.health ? s.health.straighten : null, map: mc,
    asIs: key ? st.asIs[key] : undefined, aligned: key ? st.aligned[key] : undefined, view: key ? st.view[key] : undefined });
  const shownJob = sv.toggle && key ? (sv.shown === 'aligned' ? st.aligned[key]!.job : st.asIs[key]!) : done;
  const why = sv.why === 'needPreview' ? t('preview.straighten.needPreview')
    : sv.why === 'needCheck' ? t('preview.straighten.needCheck')
    : sv.serverReason ? (() => { const r = reasonText({ reason: sv.serverReason }, new Date()); return t(r.key, r.params); })() : null;
  const notShown = sv.notShown ? t(NOT_SHOWN_TEXT[sv.notShown]) : null;

  const render = useEngineImage(shownJob ? client.jobImagePath(shownJob.job_id) : null);
  const base = useEngineImage(client.photoImagePath(photo));
  const rd = s.health?.render;

  // T-053 part 2: the button stays busy until the new picture is on screen (its load event), not only until the job
  // ends (it came back on 3–4 s early: the download and decode were not waited for). The status line names the step and,
  // after a tap, the seconds since it; the step times are kept on the stage (data-preview-ms: tap → job done, job done
  // → picture shown) for the timing check.
  const [loadedUrl, setLoadedUrl] = useState<string | null>(null);
  const phase = previewPhase({ running, status: pv?.job?.status ?? null, shownJob: shownJob?.job_id ?? null,
    imageUrl: render.url, imageFailed: render.failed, loadedUrl });
  const busy = phase !== 'idle';
  const [since, setSince] = useState<number | null>(null);
  const [now, setNow] = useState(0);
  const doneAt = useRef<number | null>(null);
  const [stepMs, setStepMs] = useState<string | null>(null);
  useEffect(() => {
    if (since === null) return;
    const at = Date.now();
    if (phase === 'loading' && doneAt.current === null) doneAt.current = at;
    if (phase === 'idle') {
      if (doneAt.current !== null) setStepMs(`${doneAt.current - since},${at - doneAt.current}`);
      doneAt.current = null;
      setSince(null);
    }
  }, [phase, since]);
  useEffect(() => {
    if (since === null) return;
    const id = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(id);
  }, [since]);
  // T-137 (d) (Yuval: "the marked colour was not the colour in the picture"): the tick is the picture's colour (or the
  // one being painted); the swatches are locked while a render runs; a tap on another colour starts its render – one
  // tap, one result; the screen names the colour in the picture
  const sw = swatchState({ pv, busy, chosen: color });
  const canRender = !noMap && s.maps[photo] != null && (rd ? rd.available : true);
  const makePreview = (c: string) => { const at = Date.now(); doneAt.current = null; setSince(at); setNow(at); void s.preview(photo, c); };
  const colourName = (c: string) => { const sw0 = SWATCHES.find(([h]) => h.toUpperCase() === c.toUpperCase()); return sw0 ? t(`swatch.${sw0[1]}`) : c; };
  const tapSwatch = (c: string) => {
    const what = swatchTap(sw, c, canRender);
    // (the ticked colour of a photo with no preview yet: no flash to show, its render starts at once)
    if (what === 'render' && c.toUpperCase() === sw.tick) { setColor(c); makePreview(c); }
    else if (what === 'render') flash.tap(c, sw.tick, targets.length, () => { setColor(c); makePreview(c); });
    else if (what === 'pick') flash.tap(c, sw.tick, targets.length, () => setColor(c));
  };
  const phaseText = phase === 'queued' ? t('shell.preview.queued') : phase === 'painting' ? t('shell.preview.running') : t('shell.preview.loading');
  const secs = since !== null ? Math.max(0, Math.floor((now - since) / 1000)) : null;

  // T-053: pinch-zoom and pan on the render (and the photo before it), inside the stage. The image's own layout box is
  // the zoom box (fit = the image as laid out); zoomed, a CSS transform moves it and the stage clips it. Not zoomed,
  // one finger scrolls the page (pan-y); zoomed, it pans. A double tap zooms in one step, or back to the whole photo.
  const stage = useRef<HTMLDivElement>(null);
  const [imgEl, setImgEl] = useState<HTMLImageElement | null>(null);
  const [ibox, setIbox] = useState<{ w: number; h: number } | null>(null);
  const [ipos, setIpos] = useState<{ x: number; y: number; nw: number; nh: number } | null>(null);   // T-121: the flash's place
  useEffect(() => {
    if (!imgEl) { setIbox(null); setIpos(null); return; }
    const ro = new ResizeObserver(() => {
      const w = imgEl.offsetWidth, h = imgEl.offsetHeight;
      setIbox(w && h ? { w, h } : null);
      setIpos({ x: imgEl.offsetLeft, y: imgEl.offsetTop, nw: imgEl.naturalWidth, nh: imgEl.naturalHeight });
    });
    ro.observe(imgEl);
    if (stage.current) ro.observe(stage.current);
    return () => ro.disconnect();
  }, [imgEl, loadedUrl]);
  // T-067 (owner's eye, T-065 N1): on a sideways phone the picture's height comes from the real room under the bars
  // (core previewFitHeight; shell.css uses it there), so the whole picture and its zoom buttons show on the first view.
  // Measured in the page that scrolls (.shell); the stage's top does not follow the picture's height (no loop).
  // T-152 (stack 2 owner's eye): on a tablet (the page does not scroll, its content does) the picture leaves room for the
  // colour card under it, so the colour row and "Show the preview" sit above the bottom bar on the first view (at
  // 1366 x 1024 with two photos they were 108 px under it). The card's height does not follow the picture's (no loop).
  const card = useRef<HTMLDivElement>(null);
  const [fitH, setFitH] = useState(0);
  useEffect(() => {
    const st = stage.current;
    const page = st?.closest('.shell');
    const content = st?.closest('.content');
    if (!st || !(page instanceof HTMLElement) || !(content instanceof HTMLElement)) return;
    const measure = () => {
      const cs = getComputedStyle(st);
      const pads = { padTop: parseFloat(cs.paddingTop) || 0, padBottom: parseFloat(cs.paddingBottom) || 0 };
      if (getComputedStyle(page).overflowY === 'hidden') {
        const wrap = st.parentElement;
        const rowGap = wrap ? parseFloat(getComputedStyle(wrap).rowGap) || 0 : 0;
        setFitH(previewFitHeight({ view: content.clientHeight, top: st.getBoundingClientRect().top - content.getBoundingClientRect().top + content.scrollTop,
          ...pads, gap: rowGap + (card.current?.offsetHeight ?? 0) + PREVIEW_CARD_SPARE }));
        return;
      }
      setFitH(previewFitHeight({ view: page.clientHeight, top: st.getBoundingClientRect().top - page.getBoundingClientRect().top + page.scrollTop,
        ...pads, gap: parseFloat(getComputedStyle(content).paddingBottom) || 0 }));
    };
    const ro = new ResizeObserver(measure);
    ro.observe(page);
    ro.observe(content);
    if (st.parentElement) ro.observe(st.parentElement);
    if (card.current) ro.observe(card.current);
    return () => ro.disconnect();
  }, []);
  const frame: Frame | null = useMemo(() => (ibox ? { imgW: ibox.w, imgH: ibox.h, boxW: ibox.w, boxH: ibox.h } : null), [ibox]);
  const zm = useZoom(frame);
  useEffect(() => { zm.fit(); }, [photo]);   // eslint-disable-line react-hooks/exhaustive-deps
  const press = useRef<{ id: number; at: Pt } | null>(null);
  const lastTap = useRef<{ t: number; at: Pt } | null>(null);
  const boxAt = (e: PointerEvent<HTMLDivElement>): Pt => {
    const r = stage.current!.getBoundingClientRect();
    return [e.clientX - r.left - (imgEl?.offsetLeft ?? 0), e.clientY - r.top - (imgEl?.offsetTop ?? 0)];
  };
  function zDown(e: PointerEvent<HTMLDivElement>) {
    if (!imgEl || !stage.current || (e.target as Element).closest('button') || (e.pointerType === 'mouse' && e.button !== 0)) return;
    const at = boxAt(e);
    const k = zm.down(e.pointerId, at);
    if (k !== 'none') e.currentTarget.setPointerCapture(e.pointerId);
    press.current = k === 'pinch' ? null : { id: e.pointerId, at };
  }
  function zMove(e: PointerEvent<HTMLDivElement>) {
    if (!stage.current) return;
    const at = boxAt(e);
    if (zm.move(e.pointerId, at)) { press.current = null; return; }
    const pr = press.current;
    if (pr && pr.id === e.pointerId && !isTap(pr.at, at)) press.current = null;
  }
  function zUp(e: PointerEvent<HTMLDivElement>) {
    zm.up(e.pointerId);
    const pr = press.current;
    if (!pr || pr.id !== e.pointerId || !stage.current) return;
    press.current = null;
    const at = boxAt(e);
    if (!isTap(pr.at, at)) return;
    if (isDoubleTap(lastTap.current, e.timeStamp, at)) {
      lastTap.current = null;
      if (zm.zoomed) zm.fit(); else zm.inAt(at);
    } else lastTap.current = { t: e.timeStamp, at };
  }
  function zCancel(e: PointerEvent<HTMLDivElement>) { zm.up(e.pointerId); press.current = null; }
  const zv = zm.zoomed ? zm.view : null;

  // T-152 r3 (owner's eye FIX, picture height): on a tablet held sideways the photo chips sit in the top bar, so their row's
  // room goes to the picture; everywhere else they stay above it
  const sideTablet = useMedia(SIDE_TABLET);
  const photoChips = (
    <div className="photo-chips" role="group" aria-label={t('shell.preview.photos')}>
      {chips.map((id) => (
        <button key={id} type="button" className="btn btn-outline" data-photo={id} data-mapped={isMapped(id)}
          aria-pressed={id === photo} onClick={() => { if (id !== photo) go({ name: 'preview', job, photo: id }); }}>
          {isMapped(id) && <Check size={18} />}
          {t('shell.photo', { n: ids.indexOf(id) + 1 })}
          {!isMapped(id) && <span className="not-mapped">· {t('shell.preview.notMapped')}</span>}
        </button>
      ))}
    </div>
  );

  return (
    <>
      <TopBar title={n > 0 ? t('shell.photo', { n }) : t('shell.steps.preview')} screen="preview" context={{ job, photo }}
        onBack={() => go({ name: 'processing', job })}>
        {chips.length > 1 && sideTablet && photoChips}
        <button type="button" className="btn btn-outline" onClick={() => go({ name: 'editor', job, photo })}><PenLine size={18} />{t('shell.steps.map')}</button>
      </TopBar>
      <Stepper job={job} on="preview" photos={photos.length} openPhoto={photo} />
      <div className="content">
        <div className="wrap preview-wrap">
          {chips.length > 1 && !sideTablet && photoChips}
          {rd && !rd.available && rd.reason && <ReasonBanner r={{ reason: rd.reason }} />}
          {pv?.error && <ReasonBanner r={pv.error} />}
          {sv.error && <ReasonBanner r={sv.error} />}
          {/* T-122 (D-277): upright phone only, closable, in the flow above the picture (never over it) */}
          <TurnHint className="turn-hint-row" />
          <div ref={stage} className={`stage zoomable${zm.zoomed ? ' zoomed' : ''}`} data-zoomed={zm.zoomed ? 'true' : undefined}
            data-preview-ms={stepMs ?? undefined} style={fitH ? ({ '--pv-h': `${fitH}px` } as CSSProperties) : undefined}
            onPointerDown={zDown} onPointerMove={zMove} onPointerUp={zUp} onPointerCancel={zCancel}>
            {(render.url ?? base.url) && <img ref={setImgEl} src={render.url ?? base.url!} alt={t('shell.photo', { n: Math.max(n, 1) })} draggable={false}
              onLoad={(e) => setLoadedUrl(e.currentTarget.getAttribute('src'))} onError={(e) => setLoadedUrl(e.currentTarget.getAttribute('src'))}
              style={zv && ibox ? { transform: `translate(${zv.tx}px, ${zv.ty}px) scale(${zv.scale})`,
                // T-053 r3 (N1): zoomed, the picture stays inside its own box, clear of the label band above it
                clipPath: `inset(${clipInset(zv, ibox.w, ibox.h).map((n) => `${n}px`).join(' ')})` } : undefined} />}
            {flash.flashing && ibox && ipos && (
              <FlashOverlay key={flash.flashing} quads={targets} width={ipos.nw} height={ipos.nh} still={flash.still}
                style={{ inset: 'auto', left: ipos.x, top: ipos.y, width: ibox.w, height: ibox.h, transformOrigin: '0 0',
                  ...(zv ? { transform: `translate(${zv.tx}px, ${zv.ty}px) scale(${zv.scale})`,
                    clipPath: `inset(${clipInset(zv, ibox.w, ibox.h).map((n) => `${n}px`).join(' ')})` } : {}) }} />
            )}
            {!base.url && !base.failed && <span className="spin" style={{ color: '#fff' }} />}
            {/* CLAUDE.md §6 / T-137 owner's eye r2: the tag stays on in every preview state – painting and done, phone and
                tablet (it was tied to a finished render, so it went away while painting). The plain photo with no
                preview yet (or no map) is no preview and carries none. */}
            {previewTag(render.url, busy) && <span className="chip chip-est tag" data-label="preview">{t('label.preview')}</span>}
            {sv.toggle && key && (
              <div className="seg seg-tag" role="group" aria-label={t('preview.straighten.view')} data-straighten-view={sv.shown}>
                <button type="button" className="btn" aria-pressed={sv.shown === 'asIs'}
                  onClick={() => st.setView(key, 'asIs')}>{t('preview.straighten.asIs')}</button>
                <button type="button" className="btn" aria-pressed={sv.shown === 'aligned'}
                  onClick={() => st.setView(key, 'aligned')}>{t('preview.straighten.aligned')}</button>
              </div>
            )}
            {(render.url ?? base.url) && <ZoomButtons zoom={zm} />}
          </div>
          <div ref={card} className="card hstack preview-card">
            {/* T-137 (owner's eye): the colour's name above the swatches, on a line of its own – under them it fell
                below the phone's edge once the 6th swatch wrapped */}
            {(sw.making ?? sw.picture) && <span className="muted preview-colour-name" data-picture-colour={sw.making ?? sw.picture} data-making={sw.making ? 'true' : undefined}>
              {sw.making ? t('shell.preview.makingColour', { colour: colourName(sw.making) }) : t('shell.preview.pictureColour', { colour: colourName(sw.picture!) })}</span>}
            <div className="swatches" role="group" aria-label={t('shell.preview.colour')} data-locked={sw.locked ? 'true' : undefined}>
              {SWATCHES.map(([c, name]) => {
                const on = sw.tick === c.toUpperCase();
                return (
                  <button key={c} type="button" className="swatch" style={{ background: c }} aria-label={t(`swatch.${name}`)} aria-pressed={on}
                    disabled={sw.locked} data-swatch={name} onClick={() => tapSwatch(c)}>
                    {on && <span className="swatch-tick" aria-hidden="true"><Check size={14} strokeWidth={3} /></span>}</button>
                );
              })}
            </div>
            {look?.model && <span className="chip" data-job-model={look.model}><DoorIcon profile={look.model} size={0.7} />{t(`setup.model.${look.model}`)}</span>}
            <span className="spacer" />
            {busy && <span className="muted" role="status" data-preview-phase={phase}><span className="spin" /> {phaseText}
              {secs !== null && <> · <span className="num">{t('shell.preview.seconds', { count: secs })}</span></>}</span>}
            {noMap
              ? <span className="muted" role="status" data-why="notMapped">{t('shell.preview.needMap')}</span>
              : <button type="button" className="btn btn-primary btn-lg" disabled={busy || s.maps[photo] == null || (rd ? !rd.available : false)}
                data-busy={busy ? 'true' : undefined}
                onClick={() => makePreview(sw.tick)}><Palette size={20} />{t('shell.preview.make')}</button>}
            {sv.button && (
              <div className="straighten-step">
                {sv.running && <span className="muted"><span className="spin" /> {t('preview.straighten.running')}</span>}
                <button type="button" className="btn btn-outline btn-lg" disabled={!sv.enabled} data-straighten="make"
                  aria-describedby={why ? 'straighten-why' : undefined}
                  onClick={() => void straightenStore.getState().straighten(photo, shownColour)}>
                  <AlignCenterVertical size={20} />{t('preview.straighten.make')}</button>
                {why && <span id="straighten-why" className="muted straighten-why" data-why={sv.why ?? sv.serverReason}>{why}</span>}
                {notShown && <span className="muted straighten-why" role="status" data-not-shown={sv.notShown}>{notShown}</span>}
              </div>
            )}
          </div>
        </div>
      </div>
      {/* T-122: the quote's count and the way to the list, at the bottom edge (the picture keeps its room) */}
      <SummaryBar job={job} load />
    </>
  );
}
