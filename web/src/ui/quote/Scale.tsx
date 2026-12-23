// @NATIVE_MIGRATION photo: SVG <image> + getBoundingClientRect to turn a tap into photo pixels (maths in core/view.ts); native: react-native-svg + onLayout.
// Scale step (D-111): the carpenter taps one front and types its real width; optionally marks a floor tile (two taps
// across one whole tile) and its size, and the app cross-checks the two. One scale per photo. No how-to text (D-131).
import { useMemo, useState, type PointerEvent } from 'react';
import { useTranslation } from 'react-i18next';
import { AlertTriangle, ArrowLeft, Coins, Grid2x2, Lock, Ruler as RulerIcon } from 'lucide-react';
import { go } from '../../adapters/nav';
import { quads, centroid } from '../../core/geom';
import { fitView, toImage } from '../../core/view';
import type { Pt } from '../../core/schema';
import {
  frontLabels, jobFronts, mmPerPx, quotedArea, quoteUnits, scaleMeasured, tileCheck, tileWidth, type JobQuote, type PhotoMap, type PhotoScale, type QuoteSettings,
} from '../../core/quoteFlow';
import { client } from '../shell/deps';
import { useEngineImage } from '../shell/parts';
import { MM_PER_IN } from '../../core/numbers';
import { ActionBar, InchField, labelText, NumField, SvgFrontName, useFmt, useSizes, withHead } from './common';

export default function Scale({ job, s, q, maps, photoNo, update, measurer = false }:
  { job: string; s: QuoteSettings; q: JobQuote; maps: PhotoMap[]; photoNo: ReadonlyMap<string, number>; update: (f: (q: JobQuote) => JobQuote) => Promise<void>;
    measurer?: boolean }) {
  const { t } = useTranslation();
  const f = useFmt();
  const units = quoteUnits(q);   // T-020: the width and the tile in inches on a US quote
  const sz = useSizes(units);
  const { i18n } = useTranslation();
  const lang = i18n.language;
  const [photo, setPhoto] = useState<string | null>(maps[0]?.photo ?? null);
  const [marking, setMarking] = useState<Pt[] | null>(null);
  const [tileMm, setTileMm] = useState<number | null>(null);   // typed before the tile is marked
  const pm = maps.find((m) => m.photo === photo) ?? maps[0] ?? null;
  const sc: PhotoScale | null = pm ? q.scales[pm.photo] ?? null : null;
  const labels = useMemo(() => (pm ? frontLabels(pm.map, pm.codes, pm.gids) : new Map()), [pm]);
  const qs = useMemo(() => (pm ? quads(pm.map) : new Map<string, Pt[]>()), [pm]);
  const img = useEngineImage(pm ? client.photoImagePath(pm.photo) : null);
  const tc = pm && sc ? tileCheck(pm.map, sc) : null;
  const all = useMemo(() => jobFronts(maps, q.scales, units), [maps, q.scales, units]);
  const area = all.fronts.length ? quotedArea(all.fronts, s) : null;
  const ratio = pm && sc ? mmPerPx(pm.map, sc) : null;
  const selLabel = sc ? labelText(t, labels.get(sc.frontId), sc.frontId) : '';
  const measured = scaleMeasured(sc);   // T-040: a front chosen and its real width typed – opens the tile step
  // T-043 FIX 2: an inch box is a bare number (InchField), so its label carries the unit ("(in)"); a mm box has its unit box
  const widthLabel = withHead(t('quote.scale.width', { label: selLabel }), sz.head, t);
  const tileLabel = withHead(t('quote.scale.tileSize'), sz.head, t);

  const setScale = (p: Partial<PhotoScale> | null) => pm && void update((x) => {
    const scales = { ...x.scales };
    if (p === null) delete scales[pm.photo];
    else scales[pm.photo] = { frontId: '', widthMm: 0, ...scales[pm.photo], ...p };
    return { ...x, scales };
  });

  function tap(e: PointerEvent<SVGSVGElement>) {
    if (!pm) return;
    const r = e.currentTarget.getBoundingClientRect();
    const v = fitView(pm.w, pm.h, r.width, r.height, 0);
    const p = toImage(v, [e.clientX - r.left, e.clientY - r.top]);
    if (marking && !measured) { setMarking(null); return; }   // the width was cleared while marking: step 2 is shut again
    if (marking) {
      const pts = [...marking, p];
      if (pts.length === 2) { setScale({ tile: { a: pts[0]!, b: pts[1]!, mm: sc?.tile?.mm || tileMm || 0 } }); setMarking(null); }
      else setMarking(pts);
      return;
    }
    const id = (e.target as Element).getAttribute('data-front');
    if (id) setScale({ frontId: id });
  }

  return (
    <>
      <div className="content">
        {maps.length > 1 && (
          <div className="hstack tabs" role="tablist">
            {maps.map((m) => (
              <button key={m.photo} type="button" role="tab" aria-selected={m.photo === pm?.photo} className={`chip chip-tap${m.photo === pm?.photo ? ' on' : ''}`}
                onClick={() => { setPhoto(m.photo); setMarking(null); }}>
                {t('shell.photo', { n: photoNo.get(m.photo) ?? 0 })}{q.scales[m.photo] ? ' ✓' : ''}</button>
            ))}
          </div>
        )}
        {!pm ? <div className="banner banner-info"><div className="banner-text">{t('quote.scale.noMap')}</div></div> : (
          <div className="qgrid">
            <section className="cv" aria-label={t('quote.scale.photoAria', { n: maps.indexOf(pm) + 1 })}>
              <svg className="scale-svg" viewBox={`0 0 ${pm.w} ${pm.h}`} preserveAspectRatio="xMidYMid meet" onPointerDown={tap}>
                {img.url && <image href={img.url} x={0} y={0} width={pm.w} height={pm.h} />}
                {[...qs].map(([id, qd]) => {
                  const l = labels.get(id);
                  if (!l || l.kind === 'other') return null;
                  const on = sc?.frontId === id;
                  return <polygon key={id} data-front={id} points={qd.map((p) => p.join(',')).join(' ')}
                    className={on ? 'fr on' : 'fr'} vectorEffect="non-scaling-stroke" />;
                })}
                {[...qs].map(([id, qd]) => {
                  const l = labels.get(id);
                  if (!l || l.kind === 'other') return null;
                  const c = centroid(qd);
                  const fs = Math.max(pm.w, pm.h) / 40;
                  return <text key={`t${id}`} x={c[0]} y={c[1] + fs / 3} fontSize={fs} className="fr-label"
                    direction={l.gid !== undefined ? 'ltr' : undefined}><SvgFrontName l={l} small={0.8} /></text>;
                })}
                {(marking ?? (sc?.tile ? [sc.tile.a, sc.tile.b] : [])).map((p, i) => (
                  <circle key={i} cx={p[0]} cy={p[1]} r={Math.max(pm.w, pm.h) / 160} className="tile-pt" />
                ))}
                {!marking && sc?.tile && <line x1={sc.tile.a[0]} y1={sc.tile.a[1]} x2={sc.tile.b[0]} y2={sc.tile.b[1]} className="tile-ln" vectorEffect="non-scaling-stroke" />}
              </svg>
              <span className="chip chip-est tag">{t('label.preview')}</span>
            </section>

            <aside className="vstack">
              <div className="card vstack">
                <h2>{t('quote.scale.title')}</h2>
                {/* T-040 item 2: each step has a plain heading; the tile (step 2) stays locked, with the reason, until a
                    front is chosen and its real width typed. T-043 (A1): no how-to lines under the headings; the lock
                    reason is a short status only */}
                <div className="hstack" style={{ alignItems: 'flex-start' }} data-scale-step="1"><span className="step-n">1</span>
                  <div className="vstack" style={{ gap: 8, flex: 1 }}>
                    <h3 className="step-h">{t('quote.scale.step1')}</h3>
                    <span>{sc?.frontId ? t('quote.scale.selected', { label: selLabel }) : t('quote.scale.none')}</span>
                    {sc?.frontId && <label className="field"><span>{widthLabel}</span>
                      {units === 'in'
                        ? <InchField label={widthLabel} value={sc.widthMm || null} onChange={(v) => setScale({ widthMm: v ?? 0 })} />
                        : <NumField label={widthLabel} unit={t('quote.mm')} step="int" width={96}
                          value={sc.widthMm || null} onChange={(v) => setScale({ widthMm: v ?? 0 })} />}</label>}
                  </div>
                </div>
                <div className={`hstack${measured ? '' : ' step-locked'}`} style={{ alignItems: 'flex-start' }} data-scale-step="2"
                  data-locked={measured ? undefined : 'true'}><span className="step-n opt">{measured ? '2' : <Lock size={16} aria-hidden="true" />}</span>
                  <fieldset className="vstack step-set" style={{ gap: 8, flex: 1 }} disabled={!measured} aria-describedby={measured ? undefined : 'tile-locked'}>
                    <h3 className="step-h">{t('quote.scale.step2')} <span className="muted">{t('quote.scale.optional')}</span></h3>
                    {!measured && <span id="tile-locked" className="muted" role="status">{t('quote.scale.step2Locked')}</span>}
                    {/* T-043 FIX 2: the tile box has a visible label too, so the inch box shows its unit like the width box */}
                    <label className="field" data-scale-tile=""><span>{tileLabel}</span>
                      {units === 'in'
                        ? <InchField label={tileLabel} value={sc?.tile?.mm || tileMm}
                          onChange={(v) => { setTileMm(v); if (sc?.tile) setScale({ tile: { ...sc.tile, mm: v ?? 0 } }); }} />
                        : <NumField label={tileLabel} unit={t('quote.mm')} step="int" width={72}
                          value={sc?.tile?.mm || tileMm} onChange={(v) => { setTileMm(v); if (sc?.tile) setScale({ tile: { ...sc.tile, mm: v ?? 0 } }); }} />}</label>
                    <div className="hstack">
                      <button type="button" className={`chip chip-tap${marking || sc?.tile ? ' on' : ''}`} disabled={!measured}
                        aria-pressed={!!marking} onClick={() => setMarking(marking ? null : [])}>
                        <Grid2x2 size={18} />{marking ? t('quote.scale.tilePoints', { n: marking.length }) : sc?.tile ? t('quote.scale.tileMarked') : t('quote.scale.markTile')}</button>
                      <button type="button" className="btn btn-outline" disabled={!sc?.tile} onClick={() => { setMarking(null); setScale({ tile: null }); }}>{t('quote.scale.noTiles')}</button>
                    </div>
                  </fieldset>
                </div>
              </div>

              {tc && !tc.agree && (
                <div className="banner banner-warn" role="status"><AlertTriangle size={20} />
                  <div className="banner-text vstack" style={{ gap: 8 }}>
                    <b>{t('quote.scale.disagree')}</b>
                    <span>{units === 'in'
                      ? t('quote.scale.byTilesIn', { label: selLabel, a: `\u2066${sz.size(tc.byTile, lang)}\u2069`, b: `\u2066${sz.size(tc.byWidth, lang)}\u2069` })
                      : t('quote.scale.byTiles', { label: selLabel, a: f.mm(tc.byTile), b: f.mm(tc.byWidth) })}</span>
                    <div className="hstack">
                      <button type="button" className="btn btn-outline" onClick={() => setScale({ tile: null })}>{t('quote.scale.useWidth', { label: selLabel })}</button>
                      <button type="button" className="btn btn-outline" onClick={() => sc && pm && setScale(tileWidth(sc, pm.map))}>{t('quote.scale.useTiles')}</button>
                      <button type="button" className="btn btn-outline" onClick={() => { setScale({ tile: null }); setMarking([]); }}>{t('quote.scale.again')}</button>
                    </div>
                  </div>
                </div>
              )}

              <div className="card res">
                <span className="muted">{t('quote.scale.result')}</span><span>{ratio ? (units === 'in' ? t('quote.scale.pxPerIn', { n: f.ratio(MM_PER_IN / ratio) }) : t('quote.scale.mmPerPx', { n: f.ratio(ratio) })) : '—'}</span>
                <span className="muted">{t('quote.scale.area')}</span>
                <span>{area !== null ? <><span className="estv wh" dir={i18n.dir()} data-scale-area="">≈ {f.area(area)}</span> {t(`quote.unit.${s.areaUnit}`)} <span className="chip chip-est">{t('quote.estSize')}</span></> : '—'}</span>
                <span className="muted">{t('quote.scale.photos')}</span><span className="num" dir="ltr" data-scale-count="">{all.scaled.length} / {maps.length}</span>
              </div>
            </aside>
          </div>
        )}
      </div>
      <ActionBar>
        <button type="button" aria-label={t('quote.scale.backMap')} className="btn btn-outline btn-lg" disabled={!pm} onClick={() => pm && go({ name: 'editor', job, photo: pm.photo })}>
          <ArrowLeft size={20} className="rtl-flip" /><span className="hide-phone">{t('quote.scale.backMap')}</span></button>
        <span className="spacer" />
        {measurer
          ? <button type="button" className="btn btn-primary btn-lg" onClick={() => go({ name: 'quote', job, step: 'measure' })}><RulerIcon size={20} />{t('quote.flow.measure')}</button>
          : <button type="button" className="btn btn-primary btn-lg" disabled={!all.scaled.length}
            onClick={() => go({ name: 'quote', job, step: 'price' })}><Coins size={20} />{t('quote.scale.next')}</button>}
      </ActionBar>
    </>
  );
}
