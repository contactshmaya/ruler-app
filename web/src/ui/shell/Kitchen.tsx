// T-042 P1 (D-211, D-212): the Kitchen step – one kitchen from all of a job's photos, by hand (no matching yet).
// Photos left to right (‹ › moves a photo), every front with its kitchen-wide number, "Same front as…" links a front
// seen in two photos, the links to check ("Same front" / "Two different fronts", "Confirm all"), the photo a linked
// front is sized from (the best one unless the carpenter picks), "Renumber". All rules live in core/kitchen.ts; this
// screen draws and calls them. The physical order is never mirrored: photos and fronts run left to right in Hebrew
// too (only the chrome is RTL).
import { useEffect, useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useStore } from 'zustand';
import { Check, ChevronLeft, ChevronRight, Link2, ListOrdered, X } from 'lucide-react';
import { go } from '../../adapters/nav';
import { defaultPhoto, photoNumbers } from '../../core/photoPick';
import {
  autoSighting, confirmAll, confirmPair, frontOfSighting, link, linkRefusal, movePhoto, photoFronts, renumber, setQuoteFrom,
  split, unchecked, type KitchenDoc, type KitchenFront, type KitchenRow, type LinkRefusal, type Sighting,
} from '../../core/kitchen';
import type { PhotoMap, PhotoScale } from '../../core/quoteFlow';
import { quoteStore } from '../quote/deps';
import { countText, defaultTexts } from '../quote/common';
import { client } from './deps';
import { EngineImage, ReasonBanner, Stepper, TopBar } from './parts';

const ROWS_SHOWN: KitchenRow[] = [1, 0, 2];   // upper fronts above the base row, plinths under it

/** "Size from": the best photo (automatic) or the carpenter's pick, for a front seen in several photos. The automatic
 * choice is the quote's own (finding 2, core autoSighting): a typed width first, then the best photo WITH A SCALE –
 * `scales` (the job quote's, required) so the label can never name another photo than the quote sizes from (Vera's
 * P1 delta note 2; markup + wiring test in kitchenScreens.test.ts). Nothing for a front seen in one photo. */
export function SizeFrom({ doc, front, maps, scales, photoNo, onSave }:
  { doc: KitchenDoc; front: KitchenFront; maps: readonly PhotoMap[]; scales: Record<string, PhotoScale> | undefined;
    photoNo: ReadonlyMap<string, number>; onSave: (next: KitchenDoc) => void }) {
  const { t } = useTranslation();
  if (front.sightings.length < 2) return null;
  const best = autoSighting(front, maps, scales);
  return (
    <div className="vstack" style={{ gap: 6 }} role="group" aria-label={t('shell.kitchen.sizeFrom')} data-k-size="">
      <span>{t('shell.kitchen.sizeFrom')}:</span>
      <div className="hstack">
        <button type="button" className="btn btn-outline" aria-pressed={!front.quote_from} data-k-size-best={best.photo}
          onClick={() => onSave(setQuoteFrom(doc, front.gid, null))}>{t('shell.kitchen.sizeBest', { n: photoNo.get(best.photo) ?? 0 })}</button>
        {front.sightings.map((s) => (
          <button key={`${s.photo}/${s.front}`} type="button" className="btn btn-outline"
            aria-pressed={!!front.quote_from && front.quote_from.photo === s.photo && front.quote_from.front === s.front}
            onClick={() => onSave(setQuoteFrom(doc, front.gid, s))}>{t('shell.photo', { n: photoNo.get(s.photo) ?? 0 })}</button>
        ))}
      </div>
    </div>
  );
}

export default function Kitchen({ job }: { job: string }) {
  const { t } = useTranslation();
  const st = useStore(quoteStore);
  useEffect(() => { void quoteStore.getState().openJob(job, defaultTexts(t)); }, [job]);   // the texts only seed new settings
  const mine = st.job === job;
  const photos = mine ? st.photos : [];
  const maps = mine ? st.maps : [];
  const doc = mine ? st.kitchen : null;
  const [sel, setSel] = useState<Sighting | null>(null);
  const [linking, setLinking] = useState<Sighting | null>(null);
  const [refused, setRefused] = useState<LinkRefusal | null>(null);

  // the first numbering (or a front that came since) is kept on the engine at once
  useEffect(() => {
    if (mine && !st.loading && st.kitchenDirty && doc) void quoteStore.getState().saveKitchen(doc);
  }, [mine, st.loading, st.kitchenDirty, doc]);

  const photoNo = useMemo(() => photoNumbers(photos.map((p) => p.photo_id)), [photos]);   // T-044: one rule with the quote and the PDF
  const mapOf = useMemo(() => new Map(maps.map((m) => [m.photo, m] as const)), [maps]);
  const openPhoto = defaultPhoto(photos.map((x) => x.photo_id), (id) => mapOf.has(id)) ?? undefined;
  const save = (next: typeof doc) => { if (next) void quoteStore.getState().saveKitchen(next); };
  const kindOf = (s: Sighting) => photoFronts(mapOf.get(s.photo)!).find((f) => f.id === s.front)?.kind ?? 'other';

  function tap(s: Sighting) {
    if (!doc) return;
    setRefused(null);
    if (linking) {
      const why = linkRefusal(doc, linking, s);
      if (why) { setRefused(why); return; }
      save(link(doc, linking, s));
      setLinking(null);
      setSel(s);
      return;
    }
    setSel(sel && sel.photo === s.photo && sel.front === s.front ? null : s);
  }

  const front = doc && sel ? frontOfSighting(doc, sel) : undefined;
  const plinths = doc ? doc.fronts.filter((f) => { const s0 = f.sightings[0]; return !!s0 && mapOf.has(s0.photo) && kindOf(s0) === 'plinth'; }).length : 0;
  const left = unchecked(doc);
  const inPair = (s: Sighting) => doc?.pairs.filter((p) => p.status === 'proposed').some((p) =>
    (p.a.photo === s.photo && p.a.front === s.front) || (p.b.photo === s.photo && p.b.front === s.front)) ?? false;

  let body;
  if (!mine || st.loading) body = <span className="spin" aria-label={t('shell.loading')} />;
  else if (st.error) body = <ReasonBanner r={{ reason: st.error }} />;
  else if (!maps.length) body = <div className="banner banner-info" role="status"><div className="banner-text">{t('shell.kitchen.noMaps')}</div></div>;
  else if (!doc) body = null;   // the kitchen could not be read: the reason banner above says why
  else {
    body = (
      <>
        {/* photo order: physical left → right, never mirrored */}
        <section className="card vstack" aria-labelledby="k-order">
          <h2 id="k-order">{t('shell.kitchen.order')}</h2>
          <div className="k-strip" dir="ltr" data-k-order={doc.order.join(',')}>
            {doc.order.map((pid, i) => {
              const n = photoNo.get(pid) ?? 0;
              return (
                <div key={pid} className="k-photo" data-photo={pid} data-mapped={mapOf.has(pid)}>
                  <div className="thumb"><EngineImage path={client.photoImagePath(pid)} alt={t('shell.photo', { n })} /></div>
                  <div className="hstack">
                    <button type="button" className="btn btn-outline" disabled={i === 0} aria-label={t('shell.kitchen.moveLeft', { n })}
                      onClick={() => save(movePhoto(doc, pid, -1))}><ChevronLeft size={20} /></button>
                    <strong className="num">{t('shell.photo', { n })}</strong>
                    <button type="button" className="btn btn-outline" disabled={i === doc.order.length - 1} aria-label={t('shell.kitchen.moveRight', { n })}
                      onClick={() => save(movePhoto(doc, pid, 1))}><ChevronRight size={20} /></button>
                  </div>
                </div>
              );
            })}
          </div>
        </section>

        {/* the kitchen's fronts, photo by photo in that order */}
        <section className="card vstack" aria-labelledby="k-fronts">
          <div className="hstack">
            <h2 id="k-fronts">{t('shell.kitchen.heading')}</h2><span className="spacer" />
            {/* T-137 (owner's eye): the same split as the bar ("16 fronts + 1 toe kick"), never one total beside it */}
            <span className="muted num" data-k-count={doc.fronts.length} data-k-plinths={plinths}>
              {countText(t, 'shell.kitchen.count', doc.fronts.length, plinths)}</span>
            <button type="button" className="btn btn-outline" onClick={() => save(renumber(doc, maps))}><ListOrdered size={20} />{t('shell.kitchen.renumber')}</button>
          </div>
          {linking && <div className="banner banner-info" role="status" data-k-linking=""><Link2 size={20} />
            <div className="banner-text">{t('shell.kitchen.linking')}</div>
            <button type="button" className="btn btn-outline" onClick={() => { setLinking(null); setRefused(null); }}>{t('shell.kitchen.cancel')}</button></div>}
          {refused && <div className="banner banner-warn" role="alert" data-k-refused={refused}><div className="banner-text">{t(`shell.kitchen.refuse.${refused}`)}</div></div>}
          {doc.order.map((pid) => {
            const pm = mapOf.get(pid);
            const n = photoNo.get(pid) ?? 0;
            if (!pm) return <p key={pid} className="muted" data-k-unmapped={pid}>{t('shell.kitchen.notMapped', { n })}</p>;
            const pf = photoFronts(pm);
            return (
              <div key={pid} className="k-row" data-photo={pid}>
                <strong className="num">{t('shell.photo', { n })}</strong>
                <div className="vstack" style={{ gap: 6 }} dir="ltr">
                  {ROWS_SHOWN.map((row) => {
                    const here = pf.filter((f) => f.row === row);
                    if (!here.length) return null;
                    return (
                      <div key={row} className="k-fronts" data-row={row}>
                        {here.map((f) => {
                          const s = { photo: pid, front: f.id };
                          const kf = frontOfSighting(doc, s);
                          const on = !!sel && sel.photo === pid && sel.front === f.id;
                          const q = inPair(s);
                          return (
                            <button key={f.id} type="button" className={`k-front${kf && kf.sightings.length > 1 ? ' linked' : ''}${q ? ' unchecked' : ''}`}
                              aria-pressed={on} data-gid={kf?.gid} data-front={f.id} data-photo={pid}
                              aria-label={t('shell.kitchen.frontAria', { n: kf?.gid ?? 0, kind: t(`shell.kitchen.kind.${f.kind}`), photo: n })}
                              onClick={() => tap(s)}>
                              {/* T-137 (b): the kitchen number alone – the front's one name on every screen; its kind is said in
                                  words (the aria label here, the inspector's heading below), never as letters on the chip */}
                              <span className="num">{kf?.gid}{q ? '?' : ''}</span>
                              {kf && kf.sightings.length > 1 && <Link2 size={14} aria-hidden="true" />}
                            </button>
                          );
                        })}
                      </div>
                    );
                  })}
                </div>
              </div>
            );
          })}
        </section>

        {/* the chosen front */}
        {front && sel && (
          <section className="card vstack" aria-labelledby="k-front" data-k-inspector={front.gid}>
            <h2 id="k-front" className="num">{t('shell.kitchen.front', { n: front.gid })} · {t(`shell.kitchen.kind.${kindOf(sel)}`)}</h2>
            <div className="hstack"><span>{t('shell.kitchen.seenIn')}:</span>
              {front.sightings.map((s) => <span key={`${s.photo}/${s.front}`} className="chip chip-info num">{t('shell.photo', { n: photoNo.get(s.photo) ?? 0 })}</span>)}
            </div>
            <SizeFrom doc={doc} front={front} maps={maps} scales={st.quote?.scales} photoNo={photoNo} onSave={save} />
            <div className="hstack">
              <button type="button" className="btn btn-primary" data-k-same-as="" disabled={!!linking}
                onClick={() => { setLinking(sel); setRefused(null); }}><Link2 size={20} />{t('shell.kitchen.sameAs')}</button>
            </div>
          </section>
        )}

        {/* the links: each one checked, or "Confirm all"; unchecked ones only warn (D-212) */}
        <section className="card vstack" aria-labelledby="k-pairs" data-k-unchecked={left}>
          <div className="hstack">
            <h2 id="k-pairs">{t('shell.kitchen.pairs')}</h2><span className="spacer" />
            {left > 0 && <button type="button" className="btn btn-primary" data-k-confirm-all="" onClick={() => save(confirmAll(doc))}>
              <Check size={20} />{t('shell.kitchen.confirmAll')}</button>}
          </div>
          {!doc.pairs.length ? <p className="muted" style={{ margin: 0 }}>{t('shell.kitchen.pairsNone')}</p>
            : left > 0 ? <div className="banner banner-warn" role="status"><div className="banner-text">{t('shell.kitchen.pairsLeft', { n: left })}</div></div>
            : <p className="muted" style={{ margin: 0 }} data-k-all-checked="">{t('shell.kitchen.allChecked')}</p>}
          {doc.pairs.map((p, i) => {
            const gid = frontOfSighting(doc, p.a)?.gid ?? 0;
            // the two photos as they stand in the kitchen, left one first
            const [x, y] = doc.order.indexOf(p.a.photo) <= doc.order.indexOf(p.b.photo) ? [p.a, p.b] : [p.b, p.a];
            return (
              <div key={`${p.a.photo}/${p.a.front}|${p.b.photo}/${p.b.front}`} className="k-pair" data-status={p.status} data-gid={gid}>
                <span className="num">{t('shell.kitchen.pair', { n: gid, a: photoNo.get(x.photo) ?? 0, b: photoNo.get(y.photo) ?? 0 })}</span>
                <span className={`chip ${p.status === 'confirmed' ? 'chip-ok' : 'chip-warn'}`}>
                  {t(p.status === 'confirmed' ? 'shell.kitchen.checked' : 'shell.kitchen.unchecked')}</span>
                <span className="spacer" />
                {p.status === 'proposed' && <button type="button" className="btn btn-outline" onClick={() => save(confirmPair(doc, i))}>
                  <Check size={20} />{t('shell.kitchen.same')}</button>}
                <button type="button" className="btn btn-outline" onClick={() => { setSel(null); save(split(doc, i)); }}>
                  <X size={20} />{t(p.status === 'proposed' ? 'shell.kitchen.notSame' : 'shell.kitchen.split')}</button>
              </div>
            );
          })}
        </section>

        <div className="hstack">
          <span className="spacer" />
          <button type="button" className="btn btn-primary btn-lg" disabled={!openPhoto}
            onClick={() => openPhoto && go({ name: 'preview', job, photo: doc.order.find((p) => mapOf.has(p)) ?? openPhoto })}>
            {t('shell.kitchen.toPreview')}<ChevronRight size={20} className="rtl-flip" /></button>
        </div>
      </>
    );
  }

  return (
    <>
      <TopBar title={st.title || t('shell.kitchen.title')} screen="kitchen" context={{ job }} onBack={() => go({ name: 'processing', job })} />
      <Stepper job={job} on="kitchen" photos={photos.length} openPhoto={openPhoto} />
      <div className="content">
        {/* T-108: the sync state for tests (Q6: "saved" only once the device copy is gone), no text */}
        <div className="wrap kitchen" data-k-save={mine ? st.kitchenSave : 'idle'}>
          {mine && st.kitchenError && (
            <ReasonBanner r={{ reason: st.kitchenError }}>
              {/* Q6: the edit is kept on this device; "Try again" sends it, "Reload" takes the engine's (after a conflict) */}
              {doc && st.kitchenError !== 'KITCHEN_CONFLICT' && <span data-k-kept="">{t('shell.kitchen.keptHere')}</span>}
              <div className="hstack">
                {doc && st.kitchenError !== 'KITCHEN_CONFLICT' && <button type="button" className="btn btn-outline" data-k-retry=""
                  onClick={() => void quoteStore.getState().saveKitchen(doc)}>{t('shell.kitchen.retry')}</button>}
                <button type="button" className="btn btn-outline" onClick={() => void quoteStore.getState().reloadKitchen()}>
                  {t('shell.kitchen.reload')}</button></div>
            </ReasonBanner>
          )}
          {body}
        </div>
      </div>
    </>
  );
}
