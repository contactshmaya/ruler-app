// @NATIVE_MIGRATION photo: <input type="file" multiple> for the kitchen photos and URL.createObjectURL thumbnails; native: expo-image-picker.
// @NATIVE_MIGRATION navigation: requestAnimationFrame + ResizeObserver + getBoundingClientRect + scrollLeft keep the selected chip of a sideways colour / model strip in view (T-109); native: FlatList.scrollToIndex / ScrollView.scrollTo on layout.
// T-073: the maker-site simulator (/s/<maker>): landing → photos → automatic map (no editor, no numbers) → the
// kitchen in the maker's models and colours with before / after, save or share with the maker's watermark → "send
// to a carpenter" (stored only). Hebrew RTL first, phone first. Never any price. Every text from messages/{he,en}.json.
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Lock } from 'lucide-react';
import { appConfig } from '../../adapters/config';
import { cloudHttp } from '../../adapters/cloudHttp';
import { fetchImageUrl, releaseImageUrl } from '../../adapters/authImage';
import { toWorkImage } from '../../adapters/photo';
import { newId, sleep } from '../../adapters/storage';
import { markNoIndex, setPageTitle, shareOrSave, simCode, simPass, simVisitor, watermarked } from '../../adapters/sim';
import { EngineError } from '../../core/cloud';
import { reasonText } from '../../core/shell';
import {
  createSimClient, headlineKey, inkOn, leadBody, lightChip, shownModelCode, leadProblems, renderKey, SIM_MAX_PHOTOS, SIM_REGIONS, waitJob, wantsContact,
  watermarkChips, watermarkLines, shareFileName, type LeadDraft, type LeadField, type SimColour, type SimConfig, type SimGallery,
  type SimLang, type SimModel, type SimProfile,
} from '../../core/sim';
import { createRenderCache, simBusy, simShouldPaint } from '../../core/simRenders';
import { SIM_TIMEOUT_S, simChoiceKey, simChoiceOpen, simShowsExamples, simStepDetailKey, simStepKey, simWait, type SimStage } from '../../core/simWait';
import { setLang } from '../i18n';
import { BeforeAfter } from './BeforeAfter';
import { useTapFlash } from '../tapFlash';
import type { Pt } from '../../core/schema';
import { TurnHint } from '../TurnHint';
import { DoorIcon as SharedDoorIcon } from '../DoorIcon';

type Screen = 'code' | 'landing' | 'upload' | 'working' | 'result' | 'lead' | 'sent' | 'gallery' | 'contact';
interface Picked { id: string; file: File; thumb: string }
// T-121: width / height (work image px) and the painted fronts' outlines, for the swatch tap flash
interface SimPhotoState { photoId: string; before: string | null; mapped: boolean; fronts: number; error: string | null; width: number; height: number; outlines: Pt[][] }

function useReason() {
  const { t } = useTranslation();
  return (e: unknown) => {
    const r = e instanceof EngineError ? e : new EngineError(e instanceof Error ? e.message : 'SERVER_ERROR', 0);
    const rt = reasonText({ reason: r.reason, resetsAt: r.resetsAt, params: r.params }, new Date());
    return { reason: r.reason, text: t(rt.key, rt.params) };
  };
}

/** A small drawing of the door style (the catalogue code is what counts; the drawing only tells the styles apart). */
function DoorIcon({ profile }: { profile: SimProfile }) {
  return <SharedDoorIcon profile={profile} className="shrink-0" />;
}

function Btn(p: { onClick?: () => void; children: React.ReactNode; kind?: 'main' | 'plain'; disabled?: boolean; type?: 'button' | 'submit'; testId?: string }) {
  const main = (p.kind ?? 'main') === 'main';
  return (
    <button type={p.type ?? 'button'} onClick={p.onClick} disabled={p.disabled} data-testid={p.testId}
      className={`min-h-12 rounded-xl px-5 text-base font-semibold disabled:opacity-50 ${main
        ? 'bg-[var(--sim-primary)] text-[var(--sim-on-primary)]'
        : 'border border-[var(--sim-primary)] bg-transparent text-[var(--sim-primary)]'}`}>
      {p.children}
    </button>
  );
}

function Strip<T extends { code: string; name: { he: string; en: string } }>(p: {
  title: string; items: T[]; selected: string | null; lang: SimLang; onPick: (code: string) => void; swatch: (x: T) => React.ReactNode; testId: string;
  codeOf?: (x: T) => string | null;   // T-141: the code shown under the name (null = none); default: the item's code
  locked?: boolean;   // T-124: the wait screen's strips lock once the paint begins
  lockedText?: string;   // T-124 r2: the visible word beside the title while locked
}) {
  // T-141 (owner's eye, all info visible): the strip wraps into rows, so every chip is in view. T-109 (kept for a row
  // that still overflows, e.g. one very long name): keep the selected chip fully in view, with a margin, on open, after a
  // change and when the strip changes size (swatch pictures or fonts loaded, screen turned). Relative scrolling only,
  // so RTL works the same (the scrollLeft sign differs between browsers in RTL; a delta does not).
  const row = useRef<HTMLDivElement>(null);
  const n = p.items.length;
  useEffect(() => {
    let raf = 0;
    const show = () => {
      cancelAnimationFrame(raf);
      raf = requestAnimationFrame(() => {
        const box = row.current;
        const el = box?.querySelector<HTMLElement>('[aria-pressed="true"]');
        if (!box || !el) return;
        const r = el.getBoundingClientRect(), b = box.getBoundingClientRect(), pad = 12;
        if (r.width + 2 * pad > b.width) return;
        if (r.left < b.left + pad) box.scrollLeft -= b.left + pad - r.left;
        else if (r.right > b.right - pad) box.scrollLeft += r.right - (b.right - pad);
      });
    };
    show();
    const ro = new ResizeObserver(show);
    if (row.current) for (const x of [row.current, ...row.current.children]) ro.observe(x);
    return () => { cancelAnimationFrame(raf); ro.disconnect(); };
  }, [p.selected, p.lang, n]);
  return (
    <section className="min-w-0">
      <h2 className="mb-1 flex items-center gap-2 text-sm font-semibold opacity-80">{p.title}
        {p.locked && p.lockedText && (
          <span className="inline-flex items-center gap-1 rounded-full bg-black/5 px-2 py-0.5 text-xs font-medium" data-testid={`${p.testId}-locked`}>
            <Lock size={12} aria-hidden="true" />{p.lockedText}
          </span>
        )}
      </h2>
      <div ref={row} className="flex flex-wrap gap-2 pb-1" data-testid={p.testId}>
        {p.items.map((x) => { const code = p.codeOf ? p.codeOf(x) : x.code; return (
          <button key={x.code} type="button" onClick={() => p.onPick(x.code)} aria-pressed={p.selected === x.code} disabled={p.locked}
            className={`flex min-h-14 shrink-0 items-center gap-2 rounded-xl border-2 bg-white px-3 py-1 text-start disabled:opacity-60 ${p.selected === x.code
              ? 'border-[var(--sim-primary)]' : 'border-transparent'}`}>
            {p.swatch(x)}
            <span className="flex flex-col leading-tight">
              <span className="text-sm font-medium whitespace-nowrap">{x.name[p.lang]}</span>
              {code && <span dir="ltr" className="font-mono text-xs opacity-70">{code}</span>}
            </span>
          </button>
        ); })}
      </div>
    </section>
  );
}

/** T-122 (D-276 b): the chosen model and colour as two chips under the picture, so what the visitor picked is in view
 * (and in a screenshot); the saved / shared picture carries the same names in its band (core watermarkLines). */
export function ChosenChips({ model, colour, lang, swatch, label }:
  { model?: SimModel; colour?: SimColour; lang: SimLang; swatch: (c: SimColour) => React.CSSProperties; label: { group: string; model: string; colour: string } }) {
  if (!model && !colour) return null;
  const pill = 'inline-flex min-h-9 max-w-full items-center gap-2 rounded-full border border-black/10 bg-white px-3 py-1 text-sm';
  return (
    <div className="mt-1 flex flex-wrap gap-2" role="group" aria-label={label.group} data-testid="sim-chips">
      {model && (
        <span className={pill} data-testid="sim-chip-model" data-code={model.code} title={label.model}>
          <span className="text-[var(--sim-primary)]"><DoorIcon profile={model.profile} /></span>
          <span className="sr-only">{label.model}: </span>
          <span className="truncate font-medium">{model.name[lang]}</span>
          {shownModelCode(model) && <span dir="ltr" className="font-mono text-xs opacity-70">{shownModelCode(model)}</span>}
        </span>
      )}
      {colour && (
        <span className={pill} data-testid="sim-chip-colour" data-code={colour.code} title={label.colour}>
          <span className="h-5 w-5 shrink-0 rounded-full border border-black/15 bg-cover bg-center" style={swatch(colour)} aria-hidden="true" />
          <span className="sr-only">{label.colour}: </span>
          <span className="truncate font-medium">{colour.name[lang]}</span>
          <span dir="ltr" className="font-mono text-xs opacity-70">{colour.code}</span>
        </span>
      )}
    </div>
  );
}

export default function SimApp({ maker }: { maker: string }) {
  const { t, i18n } = useTranslation();
  const lang: SimLang = i18n.language === 'en' ? 'en' : 'he';
  const reasonOf = useReason();
  const [code, setCode] = useState<string | null>(() => simCode.get(maker));
  const codeRef = useRef(code);
  codeRef.current = code;
  const langRef = useRef(lang);
  langRef.current = lang;
  const client = useMemo(() => createSimClient({ http: cloudHttp, root: appConfig().engineRoot, maker,
    code: () => codeRef.current, pass: { get: () => simPass.get(maker), set: (p: string) => simPass.set(maker, p) },
    visitor: simVisitor, lang: () => langRef.current }), [maker]);

  const [screen, setScreen] = useState<Screen>(code ? 'landing' : 'code');
  const [cfg, setCfg] = useState<SimConfig | null>(null);
  const [codeDraft, setCodeDraft] = useState('');
  const [codeError, setCodeError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [contactText, setContactText] = useState<string | null>(null);
  const [picked, setPicked] = useState<Picked[]>([]);
  const [photos, setPhotos] = useState<SimPhotoState[]>([]);
  const [active, setActive] = useState(0);
  const [model, setModel] = useState<string | null>(null);
  const [colour, setColour] = useState<string | null>(null);
  // T-124 (D-276 c): the visitor may change model / colour on the wait screen; start() reads the latest choice from
  // these refs when the paint begins (never a stale closure, so never a second render), and choiceLock shuts the wait
  // screen's strips at that same moment, before the next paint of the screen.
  const modelRef = useRef(model);
  modelRef.current = model;
  const colourRef = useRef(colour);
  colourRef.current = colour;
  const choiceLock = useRef(false);
  // T-134: the colours already received stay on the page for this visit (bounded, core/simRenders.ts), so going back
  // is instant and asks the engine for nothing; `kept` re-draws when one arrives. A failed colour waits for a new tap.
  const cache = useRef(createRenderCache());
  const [kept, setKept] = useState(0);
  const [failed, setFailed] = useState<Record<string, true>>({});
  const [painting, setPainting] = useState(false);
  const [stage, setStageOnly] = useState<SimStage>('upload');
  // T-115: the "still working" clock: when the working screen's stage began, when each photo's map and the current
  // paint began (device time), and a 1 s tick while anything waits (core/simWait.ts)
  const [stageAt, setStageAt] = useState<number | null>(null);
  const setStage = (s: SimStage) => { setStageOnly(s); setStageAt(Date.now()); };
  const [paintAt, setPaintAt] = useState<number | null>(null);
  const [mapAt, setMapAt] = useState<Record<string, number>>({});
  const [now, setNow] = useState(() => Date.now());
  const [nPhotos, setNPhotos] = useState(1);   // T-115 r1: singular / plural upload wording
  const [saved, setSaved] = useState(false);
  const [logoUrl, setLogoUrl] = useState<string | null>(null);
  const [swatchUrls, setSwatchUrls] = useState<Record<string, string>>({});
  const flash = useTapFlash();   // T-121: first tap on a model / colour flashes the fronts it paints, then it applies
  const fileInput = useRef<HTMLInputElement>(null);
  const urls = useRef<string[]>([]);
  const mapJobs = useRef<Record<string, Promise<void>>>({});

  useEffect(() => { markNoIndex(); }, []);
  useEffect(() => () => { urls.current.forEach(releaseImageUrl); cache.current.clear().forEach(releaseImageUrl); }, []);
  const keepUrl = (u: string) => { urls.current.push(u); return u; };
  const ring = (c: SimColour) => (lightChip(c.hex) ? { borderColor: 'rgba(0, 0, 0, 0.35)' } : {});   // T-141: light chips read on white
  const chipStyle = (c: SimColour) => swatchUrls[c.code]
    ? { backgroundColor: c.hex, backgroundImage: `url(${swatchUrls[c.code]})`, ...ring(c) } : { backgroundColor: c.hex, ...ring(c) };

  const loadConfig = useCallback(async () => {
    try {
      const c = await client.config();
      setCfg(c);
      setModel((m) => m ?? c.models[0]?.code ?? null);
      setColour((x) => x ?? c.lead_colour ?? c.colours[0]?.code ?? null);   // F6: the maker's opening colour
      setPageTitle(c.name[langRef.current]);
      if (c.logo) fetchImageUrl(client.assetPath(c.logo), client.headers()).then((u) => setLogoUrl(keepUrl(u))).catch(() => setLogoUrl(null));
      for (const col of c.colours) {                          // the maker's swatch pictures; the hex fill until loaded
        if (col.image) fetchImageUrl(client.assetPath(col.image), client.headers())
          .then((u) => setSwatchUrls((x) => ({ ...x, [col.code]: keepUrl(u) }))).catch(() => { /* hex fill stays */ });
      }
      return c;
    } catch (e) {
      const r = reasonOf(e);
      if (r.reason === 'SIM_CODE' || r.reason === 'SIM_CODE_LOCKED' || r.reason === 'SIM_CODE_PAUSED' || r.reason === 'SIM_OFF') {
        simCode.clear(maker);
        simPass.clear(maker);
        setCode(null);
        setCodeError(r.text);
        setScreen('code');
      } else {
        setMessage(r.text);
      }
      return null;
    }
  }, [client, maker]);  // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { if (code) void loadConfig(); }, [code, loadConfig]);
  useEffect(() => { if (cfg) setPageTitle(cfg.name[lang]); }, [cfg, lang]);

  const submitCode = () => {
    const c = codeDraft.trim();
    if (!c) return;
    simCode.set(maker, c);
    codeRef.current = c;
    setCodeError(null);
    setCode(c);
    setScreen('landing');
  };

  const showContact = (text: string) => { setContactText(text); setScreen('contact'); };

  // -- photos
  const onFiles = (list: FileList | null) => {
    if (!list) return;
    const add = [...list].slice(0, SIM_MAX_PHOTOS - picked.length).map((file) => ({ id: newId(), file, thumb: keepUrl(URL.createObjectURL(file)) }));
    setPicked((p) => [...p, ...add].slice(0, SIM_MAX_PHOTOS));
  };

  const paint = useCallback(async (photoId: string, colourCode: string, modelCode: string) => {
    const key = renderKey(photoId, colourCode);
    if (cache.current.get(photoId, colourCode)) return;
    setPainting(true);
    setPaintAt(Date.now());
    setMessage(null);
    try {
      const j = await waitJob(client, await client.render(photoId, colourCode, modelCode, newId()), sleep, Date.now, SIM_TIMEOUT_S.paint! * 1000, 700);
      const u = await fetchImageUrl(client.jobImagePath(j.job_id), client.headers());
      cache.current.put(photoId, colourCode, u).forEach(releaseImageUrl);
      setKept((n) => n + 1);
    } catch (e) {
      const r = reasonOf(e);
      setFailed((f) => ({ ...f, [key]: true }));
      setMessage(r.text);
    } finally {
      setPainting(false);
    }
  }, [client]);  // eslint-disable-line react-hooks/exhaustive-deps

  const mapOne = useCallback((photoId: string, requestId: string) => {
    setMapAt((m) => ({ ...m, [photoId]: Date.now() }));
    const p = (async () => {
      try {
        const j = await waitJob(client, await client.startMap(photoId, requestId), sleep, Date.now, SIM_TIMEOUT_S.map! * 1000);
        setPhotos((ps) => ps.map((x) => (x.photoId === photoId ? { ...x, mapped: true, fronts: j.fronts ?? 0, outlines: (j.outlines ?? []) as Pt[][] } : x)));
      } catch (e) {
        const r = reasonOf(e);
        setPhotos((ps) => ps.map((x) => (x.photoId === photoId ? { ...x, error: r.reason } : x)));
        throw e;
      }
    })();
    mapJobs.current[photoId] = p;
    return p;
  }, [client]);  // eslint-disable-line react-hooks/exhaustive-deps

  const start = async () => {
    if (!picked.length || !cfg) return;
    setScreen('working');
    setStage('upload');
    setNPhotos(picked.length);
    setMessage(null);
    choiceLock.current = false;
    try {
      const done: SimPhotoState[] = [];
      let firstMap: Promise<void> | null = null;
      for (const p of picked) {
        const work = await toWorkImage(p.file);
        const up = await client.upload(work.bytes, p.id);
        const before = keepUrl(await fetchImageUrl(client.photoImagePath(up.photo_id), client.headers()));
        const st: SimPhotoState = { photoId: up.photo_id, before, mapped: false, fronts: 0, error: null, width: up.width, height: up.height, outlines: [] };
        done.push(st);
        setPhotos([...done]);
        const m = mapOne(up.photo_id, newId());
        if (!firstMap) { firstMap = m; setStage('map'); }
        else m.catch(() => { /* shown on that photo's tab */ });
      }
      setActive(0);
      await firstMap;
      choiceLock.current = true;   // the server's word: the map is done; the choice is final from here
      setStage('paint');
      const first = done[0]!;
      await paint(first.photoId, colourRef.current ?? cfg.colours[0]!.code, modelRef.current ?? cfg.models[0]!.code);
      setScreen('result');
      setPicked([]);
    } catch (e) {
      const r = reasonOf(e);
      if (wantsContact(r.reason)) showContact(r.text);
      else { setMessage(r.text); setScreen(photos.length || picked.length ? 'upload' : 'landing'); }
    }
  };

  const current = photos[active];
  void kept;   // T-134: the cache lives in a ref; `kept` changes when a colour arrives, so this screen reads it again
  const renderUrl = current && colour ? cache.current.get(current.photoId, colour) ?? null : null;
  const mappingNow = screen === 'result' && !!current && !current.mapped && !current.error;
  const ticking = screen === 'working' || mappingNow || (screen === 'result' && painting);
  useEffect(() => {
    if (!ticking) return;
    setNow(Date.now());
    const id = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(id);
  }, [ticking]);

  useEffect(() => {
    if (screen !== 'result' || !current || !colour || !model) return;
    if (!simShouldPaint({ mapped: current.mapped, chosen: true, kept: !!renderUrl, painting, failed: !!failed[renderKey(current.photoId, colour)] })) return;
    void paint(current.photoId, colour, model);
  }, [screen, current, colour, model, renderUrl, painting, failed, paint]);

  const save = async () => {
    if (!cfg || !renderUrl) return;
    try {
      const blob = await watermarked(renderUrl, { lines: watermarkLines(cfg, lang, model, colour), chips: watermarkChips(cfg, lang, model, colour) || undefined, primary: cfg.theme.primary, ink: inkOn(cfg.theme.primary), rtl: lang === 'he' });
      const how = await shareOrSave(blob, shareFileName(cfg.id, model, colour), cfg.name[lang]);
      if (how !== 'cancelled') { setSaved(true); setTimeout(() => setSaved(false), 2500); }
    } catch { setMessage(t('reason.SERVER_ERROR')); }
  };

  // -- lead form
  const [draft, setDraft] = useState<LeadDraft>({ firstName: '', contact: '', region: null, privacy: false, marketing: false });
  const [tried, setTried] = useState(false);
  const [sending, setSending] = useState(false);
  const leadRid = useRef(newId());
  const problems = leadProblems(draft);
  const sendLead = async () => {
    setTried(true);
    if (problems.length || sending) return;
    setSending(true);
    setMessage(null);
    try {
      await client.lead(leadBody(draft, { requestId: leadRid.current, photoIds: photos.map((p) => p.photoId), model, colour, lang }));
      leadRid.current = newId();
      setScreen('sent');
    } catch (e) {
      setMessage(reasonOf(e).text);
    } finally {
      setSending(false);
    }
  };

  // -- gallery
  const [gallery, setGallery] = useState<SimGallery | null>(null);
  const [gk, setGk] = useState(0);
  const [gv, setGv] = useState<string | null>(null);
  const [gUrls, setGUrls] = useState<Record<string, string>>({});
  const openGallery = async () => {
    setScreen('gallery');
    try {
      const g = gallery ?? await client.gallery();
      setGallery(g);
      setGk(0);
      setGv(g.kitchens[0]?.variants[0]?.colour_code ?? null);
    } catch (e) { setMessage(reasonOf(e).text); }
  };
  const gKitchen = gallery?.kitchens[gk];
  useEffect(() => {
    if (screen !== 'gallery' || !gKitchen) return;
    for (const v of ['before', gv]) {
      if (!v) continue;
      const key = `${gKitchen.id}/${v}`;
      if (gUrls[key]) continue;
      fetchImageUrl(client.galleryImagePath(gKitchen.id, v), client.headers())
        .then((u) => setGUrls((x) => ({ ...x, [key]: keepUrl(u) }))).catch(() => { /* the slider shows what loaded */ });
    }
  }, [screen, gKitchen, gv, gUrls, client]);  // eslint-disable-line react-hooks/exhaustive-deps

  // -- look
  const theme = cfg?.theme ?? { primary: '#2F4858', accent: '#C8A96A', background: '#F6F4EF', text: '#1D232A' };
  const vars = { '--sim-primary': theme.primary, '--sim-on-primary': inkOn(theme.primary), '--sim-accent': theme.accent,
    '--sim-bg': theme.background, '--sim-text': theme.text } as React.CSSProperties;
  const brand = cfg ? cfg.name[lang] : '';
  const colourOf = (c: string | null): SimColour | undefined => cfg?.colours.find((x) => x.code === c);

  const header = (
    <header className="flex min-h-14 items-center gap-3 px-4 pt-2">
      {logoUrl
        ? <img src={logoUrl} alt={brand} className="h-9 w-auto max-w-[45vw] object-contain" />
        : <span className="truncate text-lg font-bold tracking-tight text-[var(--sim-primary)]" data-testid="sim-brand">{brand}</span>}
      <button type="button" className="ms-auto min-h-11 min-w-11 rounded-lg px-3 text-sm font-medium underline"
        onClick={() => setLang(lang === 'he' ? 'en' : 'he')} data-testid="sim-lang">{t('sim.lang')}</button>
    </header>
  );

  const note = message && <p role="alert" className="mx-4 my-2 rounded-lg bg-amber-100 px-3 py-2 text-sm text-amber-950" data-testid="sim-message">{message}</p>;

  let body: React.ReactNode = null;
  if (screen === 'code') {
    body = (
      <form className="mx-auto flex w-full max-w-sm flex-col gap-3 px-4 pt-10" onSubmit={(e) => { e.preventDefault(); submitCode(); }}>
        <h1 className="text-xl font-bold">{t('sim.code.title')}</h1>
        <label className="flex flex-col gap-1 text-sm">
          {t('sim.code.label')}
          <input value={codeDraft} onChange={(e) => setCodeDraft(e.target.value)} autoComplete="off" autoCapitalize="off" spellCheck={false}
            dir="ltr" className="min-h-12 rounded-xl border border-black/20 bg-white px-3 text-base" data-testid="sim-code" />
        </label>
        {codeError && <p role="alert" className="text-sm text-red-800" data-testid="sim-code-error">{codeError}</p>}
        <Btn type="submit" testId="sim-code-go">{t('sim.code.go')}</Btn>
      </form>
    );
  } else if (!cfg) {
    body = note;
  } else if (screen === 'landing') {
    body = (
      <div className="mx-auto flex w-full max-w-xl flex-col items-center gap-5 px-4 pt-8 text-center pland:pt-2">
        <h1 className="text-2xl leading-snug font-bold" data-testid="sim-headline">{t(headlineKey(brand), { maker: brand })}</h1>
        {cfg.tagline && <p className="opacity-80">{cfg.tagline[lang]}</p>}
        <div className="flex gap-2" aria-hidden="true">
          {cfg.colours.slice(0, 6).map((c) => <span key={c.code} className="h-8 w-8 rounded-full border border-black/10 bg-cover bg-center" style={chipStyle(c)} />)}
        </div>
        <Btn onClick={() => { setMessage(null); setScreen('upload'); }} testId="sim-start">{t('sim.landing.upload')}</Btn>
        {cfg.gallery && <Btn kind="plain" onClick={openGallery} testId="sim-examples">{t('sim.landing.examples')}</Btn>}
      </div>
    );
  } else if (screen === 'upload') {
    body = (
      <div className="mx-auto flex w-full max-w-xl flex-col gap-4 px-4 pt-4 pb-6">
        <h1 className="text-xl font-bold">{t('sim.upload.title')}</h1>
        <section className="rounded-xl bg-white px-4 py-3">
          <h2 className="text-sm font-semibold">{t('sim.upload.tipTitle')}</h2>
          <ul className="mt-1 list-disc ps-5 text-sm leading-relaxed">
            <li>{t('sim.upload.tip1')}</li><li>{t('sim.upload.tip2')}</li><li>{t('sim.upload.tip3')}</li><li data-privacy-tip="">{t('sim.upload.tip4')}</li>
          </ul>
        </section>
        <input ref={fileInput} type="file" accept="image/*" multiple className="hidden" data-testid="sim-file"
          onChange={(e) => { onFiles(e.target.files); e.target.value = ''; }} />
        <div className="flex flex-wrap gap-3">
          {picked.map((p, i) => (
            <div key={p.id} className="relative">
              <img src={p.thumb} alt="" className="h-24 w-24 rounded-lg object-cover" />
              <button type="button" aria-label={t('sim.upload.remove', { n: i + 1 })} onClick={() => setPicked((x) => x.filter((y) => y.id !== p.id))}
                className="absolute end-0 top-0 flex h-11 w-11 items-center justify-center rounded-ss-none rounded-ee-none rounded-es-lg rounded-se-lg bg-black/65 text-lg text-white">×</button>
            </div>
          ))}
          {picked.length < SIM_MAX_PHOTOS && (
            <button type="button" onClick={() => fileInput.current?.click()} data-testid="sim-pick"
              className="flex h-24 min-w-24 items-center justify-center rounded-lg border-2 border-dashed border-[var(--sim-primary)] px-3 text-sm font-medium text-[var(--sim-primary)]">
              {picked.length ? t('sim.upload.more') : t('sim.upload.pick')}
            </button>
          )}
        </div>
        <p className="text-xs opacity-70">{t('sim.upload.max')}</p>
        <p className="rounded-lg bg-white/70 px-3 py-2 text-sm" data-testid="sim-notice">{t('sim.upload.notice')}</p>
        <div className="flex flex-wrap gap-2">
          <Btn onClick={start} disabled={!picked.length} testId="sim-agree">{t('sim.upload.agree')}</Btn>
          <Btn kind="plain" onClick={() => setScreen('landing')}>{t('sim.upload.back')}</Btn>
        </div>
      </div>
    );
  } else if (screen === 'working') {
    const steps: [SimStage, string][] = (['upload', 'map', 'paint'] as const).map((k) => [k, t(simStepKey(k, nPhotos))]);
    const at = steps.findIndex(([k]) => k === stage);
    const w = simWait(stage, stage === 'paint' ? paintAt ?? stageAt : stageAt, now, nPhotos);
    const detail = simStepDetailKey(w);   // D-276 d: one fixed line under the current step
    const open = simChoiceOpen(stage);
    const pick = (set: (c: string) => void) => (c: string) => { if (!choiceLock.current) set(c); };
    body = (
      <div className="mx-auto flex w-full max-w-md flex-col gap-4 px-4 pt-10 big:max-w-5xl" data-testid="sim-working">
        <div className="flex flex-col gap-4" role="status">
        <h1 className="text-xl font-bold">{t('sim.working.title')}</h1>
        <ol className="flex flex-col gap-2">
          {steps.map(([k, label], i) => (
            <li key={k} className={`flex flex-col ${i > at ? 'opacity-40' : ''}`}>
              <span className="flex items-center gap-3">
                <span className={`h-3 w-3 shrink-0 rounded-full ${i < at ? 'bg-[var(--sim-primary)]' : i === at ? 'animate-pulse bg-[var(--sim-accent)]' : 'bg-black/20'}`} />
                {label}
              </span>
              {i === at && detail && <span className="ms-6 text-sm opacity-80" data-testid="sim-step-detail">{t(detail)}</span>}
            </li>
          ))}
        </ol>
        {w && (
          <div className="flex flex-col gap-1 rounded-xl bg-white/70 px-4 py-3" data-testid="sim-wait" data-stage={w.stage} data-phase={w.line}>
            <span className="text-lg font-semibold tabular-nums" data-testid="sim-elapsed">{t(w.elapsedKey, { time: w.clock })}</span>
            <span className="text-sm" data-testid="sim-wait-line">{t(w.lineKey, w.lineParams)}</span>
          </div>
        )}
        {simShowsExamples(w) && cfg.gallery && (
          <div className="flex flex-col gap-2" data-testid="sim-slow"><p className="text-sm">{t('sim.working.slow')}</p>
            <Btn kind="plain" onClick={openGallery}>{t('sim.landing.examples')}</Btn></div>
        )}
        </div>
        {/* T-124 (D-276 c): choose while the photo uploads and maps; locked once the paint begins */}
        <section className="flex min-w-0 flex-col gap-3 pb-6" data-testid="sim-wait-choice" data-open={open ? 'true' : 'false'}>
          <p className="text-sm font-medium" data-testid="sim-wait-choice-line">{t(simChoiceKey(stage))}</p>
          <Strip title={t('sim.result.models')} items={cfg.models} selected={model} lang={lang} testId="sim-wait-models" codeOf={shownModelCode} locked={!open} lockedText={t('sim.working.locked')}
            onPick={pick(setModel)} swatch={(m: SimModel) => <span className="text-[var(--sim-primary)]"><DoorIcon profile={m.profile} /></span>} />
          <Strip title={t('sim.result.colours')} items={cfg.colours} selected={colour} lang={lang} testId="sim-wait-colours" locked={!open} lockedText={t('sim.working.locked')}
            onPick={pick(setColour)} swatch={(c: SimColour) => <span className="h-8 w-8 shrink-0 rounded-full border border-black/15 bg-cover bg-center" style={chipStyle(c)} />} />
        </section>
      </div>
    );
  } else if (screen === 'result' && current) {
    const band = simBusy({ mapping: mappingNow, painting, kept: !!renderUrl });   // T-134: a kept colour shows without the band
    const busy = band === 'mapping' ? t('sim.result.mapping') : band === 'painting' ? t('sim.result.painting') : null;
    const busyWait = band === 'mapping' ? simWait('map', mapAt[current.photoId] ?? null, now) : band === 'painting' ? simWait('paint', paintAt, now) : null;
    // T-134: a tap on a colour whose paint failed asks once more (never on its own)
    const retry = (c: string) => setFailed((f) => { const k = renderKey(current.photoId, c); if (!f[k]) return f; const n = { ...f }; delete n[k]; return n; });
    body = (
      <div className="flex flex-col gap-3 px-4 pt-2 pb-6 pland:flex-row pland:items-start big:mx-auto big:max-w-5xl">
        <div className="min-w-0 pland:w-[58%] pland:shrink-0">
          {photos.length > 1 && (
            <div className="mb-2 flex gap-2" role="tablist">
              {photos.map((p, i) => (
                <button key={p.photoId} type="button" role="tab" aria-selected={i === active} onClick={() => setActive(i)}
                  className={`min-h-11 rounded-lg px-3 text-sm ${i === active ? 'bg-[var(--sim-primary)] text-[var(--sim-on-primary)]' : 'bg-white'}`}>
                  {t('sim.result.photo', { n: i + 1 })}
                </button>
              ))}
            </div>
          )}
          {/* T-122 (D-277): upright phone only, closable, above the picture (never over it) */}
          <TurnHint className="mb-2" />
          {current.before && <BeforeAfter rtl={lang === 'he'} before={current.before} after={renderUrl} label={t('sim.result.slider')}
            beforeText={t('sim.result.before')} afterText={t('sim.result.after')} busy={busy} wait={busyWait}
            flash={flash.flashing && current.mapped ? { quads: current.outlines, width: current.width, height: current.height, still: flash.still, key: flash.flashing } : null}
            chips={<ChosenChips model={cfg.models.find((m) => m.code === model)} colour={colourOf(colour)} lang={lang} swatch={chipStyle}
              label={{ group: t('sim.result.chosen'), model: t('sim.result.models'), colour: t('sim.result.colours') }} />} />}
          {current.error && <p role="alert" className="mt-2 text-sm text-red-800">{reasonOf(new EngineError(current.error, 0)).text}</p>}
        </div>
        <div className="flex min-w-0 flex-col gap-3 pland:flex-1">
          <Strip title={t('sim.result.models')} items={cfg.models} selected={model} lang={lang} testId="sim-models"
            onPick={(c) => flash.tap(`model:${c}`, model && `model:${model}`, current.mapped ? current.outlines.length : 0, () => setModel(c))}
            codeOf={shownModelCode} swatch={(m: SimModel) => <span className="text-[var(--sim-primary)]"><DoorIcon profile={m.profile} /></span>} />
          <Strip title={t('sim.result.colours')} items={cfg.colours} selected={colour} lang={lang} testId="sim-colours"
            onPick={(c) => { retry(c); flash.tap(`colour:${c}`, colour && `colour:${colour}`, current.mapped ? current.outlines.length : 0, () => setColour(c)); }}
            swatch={(c: SimColour) => <span className="h-8 w-8 shrink-0 rounded-full border border-black/15 bg-cover bg-center" style={chipStyle(c)} />} />
          {note}
          <div className="flex flex-wrap gap-2">
            <Btn onClick={save} disabled={!renderUrl} testId="sim-save">{t('sim.result.save')}</Btn>
            <Btn kind="plain" onClick={() => { setMessage(null); setTried(false); setScreen('lead'); }} testId="sim-send">{t('sim.result.send')}</Btn>
          </div>
          {saved && <p role="status" className="text-sm">{t('sim.result.saved')}</p>}
        </div>
      </div>
    );
  } else if (screen === 'lead') {
    const err = (f: LeadField) => (tried && problems.includes(f) ? <span className="text-sm text-red-800" role="alert">{t(`sim.lead.fix.${f}`)}</span> : null);
    body = (
      <form className="mx-auto flex w-full max-w-md flex-col gap-3 px-4 pt-4 pb-8" noValidate onSubmit={(e) => { e.preventDefault(); void sendLead(); }} data-testid="sim-lead">
        <h1 className="text-xl font-bold">{t('sim.lead.title')}</h1>
        <label className="flex flex-col gap-1 text-sm">{t('sim.lead.firstName')}
          <input value={draft.firstName} onChange={(e) => setDraft({ ...draft, firstName: e.target.value })} autoComplete="given-name" maxLength={60}
            className="min-h-12 rounded-xl border border-black/20 bg-white px-3 text-base" data-testid="sim-first-name" />{err('firstName')}</label>
        <label className="flex flex-col gap-1 text-sm">{t('sim.lead.contact')}
          <input value={draft.contact} onChange={(e) => setDraft({ ...draft, contact: e.target.value })} autoComplete="tel" maxLength={254} dir="ltr"
            className="min-h-12 rounded-xl border border-black/20 bg-white px-3 text-base text-start" data-testid="sim-contact" />{err('contact')}</label>
        <fieldset className="flex flex-col gap-1 text-sm">
          <legend className="mb-1">{t('sim.lead.region')}</legend>
          <div className="flex gap-2">
            {SIM_REGIONS.map((r) => (
              <button key={r} type="button" aria-pressed={draft.region === r} onClick={() => setDraft({ ...draft, region: r })} data-testid={`sim-region-${r}`}
                className={`min-h-12 flex-1 rounded-xl border-2 px-2 text-base ${draft.region === r ? 'border-[var(--sim-primary)] bg-white font-semibold' : 'border-black/15 bg-white/60'}`}>
                {t(`sim.lead.regions.${r}`)}
              </button>
            ))}
          </div>{err('region')}
        </fieldset>
        <label className="flex min-h-11 items-start gap-3 text-sm">
          <input type="checkbox" checked={draft.privacy} onChange={(e) => setDraft({ ...draft, privacy: e.target.checked })} className="mt-0.5 h-6 w-6 shrink-0" data-testid="sim-privacy" />
          <span>{t('sim.lead.privacy')}</span></label>
        {err('privacy')}
        <label className="flex min-h-11 items-start gap-3 text-sm">
          <input type="checkbox" checked={draft.marketing} onChange={(e) => setDraft({ ...draft, marketing: e.target.checked })} className="mt-0.5 h-6 w-6 shrink-0" data-testid="sim-marketing" />
          <span>{t('sim.lead.marketing')}</span></label>
        {note}
        <div className="flex flex-wrap gap-2">
          <Btn type="submit" disabled={sending} testId="sim-lead-send">{sending ? t('sim.lead.sending') : t('sim.lead.send')}</Btn>
          <Btn kind="plain" onClick={() => setScreen(photos.length ? 'result' : 'landing')}>{t('sim.lead.back')}</Btn>
        </div>
      </form>
    );
  } else if (screen === 'sent') {
    body = (
      <div className="mx-auto flex w-full max-w-md flex-col gap-4 px-4 pt-10 text-center" data-testid="sim-sent">
        <h1 className="text-xl font-bold">{t('sim.sent.title')}</h1>
        <p>{t('sim.sent.body')}</p>
        <Btn onClick={() => setScreen(photos.length ? 'result' : 'landing')}>{t('sim.sent.back')}</Btn>
      </div>
    );
  } else if (screen === 'contact') {
    body = (
      <div className="mx-auto flex w-full max-w-md flex-col gap-4 px-4 pt-10" data-testid="sim-contact-us">
        <h1 className="text-xl font-bold">{t('sim.contact.title')}</h1>
        {contactText && <p>{contactText}</p>}
        <Btn onClick={() => { setTried(false); setScreen('lead'); }}>{t('sim.contact.form')}</Btn>
        {cfg.gallery && <Btn kind="plain" onClick={openGallery}>{t('sim.landing.examples')}</Btn>}
      </div>
    );
  } else if (screen === 'gallery') {
    const before = gKitchen ? gUrls[`${gKitchen.id}/before`] : undefined;
    const after = gKitchen && gv ? gUrls[`${gKitchen.id}/${gv}`] ?? null : null;
    const gColours = (gKitchen?.variants ?? []).map((v) => colourOf(v.colour_code)).filter((x): x is SimColour => !!x);
    body = (
      <div className="flex flex-col gap-3 px-4 pt-2 pb-6 pland:flex-row pland:items-start big:mx-auto big:max-w-5xl" data-testid="sim-gallery">
        <div className="min-w-0 pland:w-[58%] pland:shrink-0">
          <h1 className="mb-2 text-xl font-bold">{t('sim.gallery.title')}</h1>
          {(gallery?.kitchens.length ?? 0) > 1 && (
            <div className="mb-2 flex gap-2" role="tablist">
              {gallery!.kitchens.map((k, i) => (
                <button key={k.id} type="button" role="tab" aria-selected={i === gk} onClick={() => { setGk(i); setGv(k.variants[0]?.colour_code ?? null); }}
                  className={`min-h-11 rounded-lg px-3 text-sm ${i === gk ? 'bg-[var(--sim-primary)] text-[var(--sim-on-primary)]' : 'bg-white'}`}>
                  {t('sim.gallery.kitchen', { n: i + 1 })}
                </button>
              ))}
            </div>
          )}
          {before && <BeforeAfter rtl={lang === 'he'} before={before} after={after} label={t('sim.result.slider')} beforeText={t('sim.result.before')} afterText={t('sim.result.after')} />}
        </div>
        <div className="flex min-w-0 flex-col gap-3 pland:flex-1">
          <Strip title={t('sim.result.colours')} items={gColours} selected={gv} lang={lang} onPick={setGv} testId="sim-gallery-colours"
            swatch={(c: SimColour) => <span className="h-8 w-8 shrink-0 rounded-full border border-black/15 bg-cover bg-center" style={chipStyle(c)} />} />
          {note}
          <div className="flex flex-wrap gap-2">
            <Btn onClick={() => { setTried(false); setScreen('lead'); }}>{t('sim.result.send')}</Btn>
            <Btn kind="plain" onClick={() => setScreen(photos.length ? 'result' : 'landing')}>{t('sim.gallery.back')}</Btn>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div style={vars} className="h-full overflow-y-auto bg-[var(--sim-bg)] text-[var(--sim-text)]" data-testid="sim-root">
      {header}
      {screen !== 'result' && screen !== 'lead' && screen !== 'gallery' && screen !== 'code' && cfg && note}
      {body}
    </div>
  );
}
