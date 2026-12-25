// Processing: every photo's automatic map, with its stage; any refusal shows the exact reason, when it ends and what
// still works (D-13). A photo without an automatic map can always be opened and marked by hand.
// T-039 (D-209): before any photo is sent for automatic mapping, a one-tap notice says that a blurred copy goes to
// Anthropic; only its "Send for mapping" tap sends (with the notice version). "Cancel" sends nothing.
// T-095 (D-250): while a photo maps, its elapsed time moves, an honest expectation (T-090 times) and after about 2 min a
// calmer line; "You can leave this screen" once the map has begun (core/mappingWait.ts). No percentage bar.
import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useStore } from 'zustand';
import { Check, ChevronRight, Eye, PenLine, RotateCcw } from 'lucide-react';
import { go } from '../../adapters/nav';
import { defaultPhoto } from '../../core/photoPick';
import { mappingWait } from '../../core/mappingWait';
import { MAP_CONSENT_VERSION, photosNeedingConsent, photoStage, type Stage } from '../../core/shell';
import { client, shellStore } from './deps';
import { EngineImage, ReasonBanner, Stepper, TopBar, UnfinishedMapNote } from './parts';

const CHIP: Record<Stage, string> = { uploaded: '', queued: 'chip-info', mapping: 'chip-info', mapped: 'chip-ok', failed: 'chip-err' };

export default function Processing({ job }: { job: string }) {
  const { t } = useTranslation();
  const s = useStore(shellStore);

  useEffect(() => {
    let alive = true;
    void (async () => {
      await shellStore.getState().loadHealth();
      await shellStore.getState().openProject(job);
      if (alive) await shellStore.getState().startMaps();
    })();
    return () => { alive = false; };
  }, [job]);

  const p = s.project?.project_id === job ? s.project : null;
  const photos = p?.photos ?? [];
  const stages = photos.map((ph) => photoStage(s.maps[ph.photo_id] != null, s.jobs[ph.photo_id]));
  const done = stages.filter((x) => x === 'mapped').length;
  const am = s.health?.auto_map;
  const [declined, setDeclined] = useState(false);
  const [morePrivacy, setMorePrivacy] = useState(false);
  const [checking, setChecking] = useState<string | null>(null);   // T-094: the photo whose "Mark as checked" is on its way   // T-039 (D-214): the privacy paragraph, closed by default
  const pending = photosNeedingConsent(photos.map((ph) => ph.photo_id), s.maps, s.jobs, s.mapConsent);
  const mapOff = !!am && !am.available;
  // T-095: a 1 s tick while a photo maps (the elapsed time); `seen` = when this screen first saw each running job (the
  // fallback when the device clock is far off the engine's)
  const [now, setNow] = useState(() => Date.now());
  const seen = useRef<Record<string, number>>({});
  const anyMapping = stages.includes('mapping');
  useEffect(() => {
    if (!anyMapping) return;
    setNow(Date.now());
    const id = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(id);
  }, [anyMapping]);
  const waits = photos.map((ph, i) => {
    if (stages[i] !== 'mapping') return null;
    seen.current[ph.photo_id] ??= now;
    return mappingWait(s.jobs[ph.photo_id], now, seen.current[ph.photo_id]!);
  });
  const leave = waits.some((w) => w?.leave);

  return (
    <>
      <TopBar title={p?.title || t('shell.processing.title')} screen="processing" context={{ job }} onBack={() => go({ name: 'jobs' })} />
      <Stepper job={job} on="map" photos={photos.length} openPhoto={defaultPhoto(photos.map((x) => x.photo_id), (id) => s.maps[id] != null) ?? undefined} />
      <div className="content">
        <div className="wrap">
          <div className="card vstack">
            <div className="hstack">
              <h2>{t('shell.processing.heading')}</h2><span className="spacer" />
              <span className="muted num">{t('shell.processing.done', { n: done, total: photos.length })}</span>
              {/* T-042 P1: next is the whole kitchen, once a photo has a map */}
              {done > 0 && <button type="button" className="btn btn-primary" data-to-kitchen=""
                onClick={() => go({ name: 'kitchen', job })}>{t('shell.processing.toKitchen')}<ChevronRight size={20} className="rtl-flip" /></button>}
            </div>
            <div className="progress" role="progressbar" aria-valuemin={0} aria-valuemax={photos.length} aria-valuenow={done}>
              <i style={{ width: `${photos.length ? (100 * done) / photos.length : 0}%` }} />
            </div>
            {leave && <p className="muted" data-map-leave="">{t('shell.processing.wait.leave')}</p>}
          </div>
          {pending.length > 0 && !mapOff && !declined && (
            <div className="card vstack map-consent" role="dialog" aria-labelledby="map-consent-title" data-map-consent="">
              <h2 id="map-consent-title">{t('shell.mapConsent.title')}</h2>
              <p>{t('shell.mapConsent.text')}</p>
              <button type="button" className="btn btn-outline" style={{ alignSelf: 'flex-start' }} data-map-consent-more=""
                aria-expanded={morePrivacy} aria-controls="map-consent-privacy"
                onClick={() => setMorePrivacy((x) => !x)}>{t('shell.mapConsent.more')}</button>
              {morePrivacy && (
                <div id="map-consent-privacy" className="vstack" data-map-consent-privacy="">
                  <p>{t('privacy.autoMap.text')}</p>
                </div>
              )}
              <div className="hstack">
                <button type="button" className="btn btn-primary" data-map-consent-send=""
                  onClick={() => void s.consentToMaps(MAP_CONSENT_VERSION)}>{t('shell.mapConsent.send')}</button>
                <button type="button" className="btn btn-outline" data-map-consent-cancel=""
                  onClick={() => setDeclined(true)}>{t('shell.mapConsent.cancel')}</button>
              </div>
            </div>
          )}
          {pending.length > 0 && !mapOff && declined && (
            <div className="hstack">
              <button type="button" className="btn btn-outline" data-map-consent-ask=""
                onClick={() => setDeclined(false)}>{t('shell.mapConsent.ask')}</button>
            </div>
          )}
          {am && !am.available && am.reason && <ReasonBanner r={{ reason: am.reason, resetsAt: am.paused_until }} />}
          {s.refusal && s.refusal.at !== 'jobs' && !(am && !am.available && s.refusal.reason === am.reason) && <ReasonBanner r={s.refusal} />}
          {photos.map((ph, i) => {
            const st = stages[i]!;
            const j = s.jobs[ph.photo_id];
            const err = st === 'failed' ? j?.error : null;
            // T-094: kept, but needs checking (the engine's flag, or this session's job) until marked checked
            const unfinished = st === 'mapped' ? (s.unfinished[ph.photo_id] ?? null) : null;
            return (
              <article key={ph.photo_id} className="card job" data-stage={st}>
                <div className="thumb"><EngineImage path={client.photoImagePath(ph.photo_id)} alt={t('shell.photo', { n: i + 1 })} /></div>
                <div className="vstack" style={{ gap: 6 }}>
                  <strong>{t('shell.photo', { n: i + 1 })}</strong>
                  <span className={`chip ${unfinished ? 'chip-warn' : CHIP[st]}`} style={{ alignSelf: 'flex-start' }}>
                    {st === 'mapped' && !unfinished ? <Check size={16} /> : st === 'queued' || st === 'mapping' ? <span className="spin" /> : null}
                    {unfinished ? t('shell.unfinished.chip') : t(`shell.stage.${st}`)}
                  </span>
                  {waits[i] && (
                    <div className="vstack map-wait" data-map-wait={waits[i]!.phase}>
                      <span className="num" data-map-elapsed="">{t('shell.processing.wait.elapsed', { time: waits[i]!.clock })}</span>
                      <span className="muted">{t(`shell.processing.wait.${waits[i]!.line}`)}</span>
                    </div>
                  )}
                  {err && <ReasonBanner r={{ reason: err.reason, resetsAt: err.resets_at, params: err.params }} />}
                </div>
                {/* T-094 r2 (owner's eye): its own grid row, so at phone width it is full width under the photo row */}
                {unfinished && <UnfinishedMapNote why={unfinished} className="job-note" busy={checking === ph.photo_id}
                  onChecked={() => { setChecking(ph.photo_id); void s.markMapChecked(ph.photo_id).finally(() => setChecking(null)); }} />}
                <div className="acts">
                  {st === 'failed' && <button type="button" className="btn btn-outline" onClick={() => void s.retryMap(ph.photo_id)}>
                    <RotateCcw size={18} />{t('shell.processing.retry')}</button>}
                  <button type="button" className={`btn ${st === 'mapped' ? 'btn-primary' : 'btn-outline'}`}
                    disabled={st === 'queued' || st === 'mapping'} onClick={() => go({ name: 'editor', job, photo: ph.photo_id })}>
                    <PenLine size={18} />{t(st === 'mapped' ? 'shell.processing.openMap' : 'shell.processing.markByHand')}</button>
                  {/* T-041b note (Vera): a photo without a map offers no preview */}
                  {st === 'mapped' && <button type="button" className="btn btn-outline"
                    onClick={() => go({ name: 'preview', job, photo: ph.photo_id })}><Eye size={18} />{t('shell.steps.preview')}</button>}
                </div>
              </article>
            );
          })}
        </div>
      </div>
    </>
  );
}
