// @NATIVE_MIGRATION photo: <input type="file"> picks camera or library photos (the OS offers both); native: expo-image-picker / camera.
// Photo upload: 5–8 photos per kitchen (D-98). Each is reduced on the device to the work image (≤ 2016 px), a photo
// under 1600 px on its long side is held back with the reason and "use it anyway" (D-37), then uploaded.
import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useStore } from 'zustand';
import { Archive, ArchiveRestore, Camera, ChevronRight, Info, Trash2 } from 'lucide-react';
import { go } from '../../adapters/nav';
import { toWorkImage, type WorkImage } from '../../adapters/photo';
import { formatDay } from '../../core/dates';
import { defaultPhoto } from '../../core/photoPick';
import { MIN_LONG_SIDE, photoCount, stopsUploads } from '../../core/shell';
import { useCountry } from '../quote/common';
import { forgetJobHere, forgetPhotoHere } from '../quote/deps';
import { client, shellStore } from './deps';
import { ConfirmDialog, EngineImage, ReasonBanner, Stepper, TopBar } from './parts';

export default function Photos({ job }: { job: string }) {
  const { t } = useTranslation();
  const s = useStore(shellStore);
  const input = useRef<HTMLInputElement>(null);
  const [small, setSmall] = useState<WorkImage[]>([]);           // waiting for "use it anyway" / skip
  const [working, setWorking] = useState(0);
  const [bad, setBad] = useState(false);
  // T-025: the delete asked about (a photo by its number, or the whole job), waiting for "Delete" / "Cancel"
  const [ask, setAsk] = useState<{ photo: string; n: number } | 'job' | null>(null);
  const country = useCountry();
  const day = (iso: string) => formatDay(new Date(iso), country);

  useEffect(() => { void shellStore.getState().openProject(job); }, [job]);
  const p = s.project?.project_id === job ? s.project : null;
  const photos = p?.photos ?? [];
  const c = photoCount(photos.length);

  async function add(files: FileList | null) {
    if (!files?.length) return;
    setBad(false);
    const list = [...files].slice(0, Math.max(0, c.max - photos.length - small.length));
    setWorking(list.length);
    for (const f of list) {
      try {
        const w = await toWorkImage(f);
        if (w.longSide < MIN_LONG_SIDE) setSmall((x) => [...x, w]);
        else if (!await shellStore.getState().upload(w.bytes, w.contentType, { allowSmall: false, longSide: w.longSide })
          && stopsUploads(shellStore.getState().refusal?.reason ?? '')) {
          setWorking(0);   // D-196: uploads are not open for this account: the rest of the batch is not sent
          break;
        }
      } catch {
        setBad(true);
      }
      setWorking((n) => n - 1);
    }
    if (input.current) input.current.value = '';
  }

  async function confirmDelete() {
    const st = shellStore.getState();
    if (ask === 'job') {
      const photoIds = await st.deleteProject(job);
      setAsk(null);
      if (photoIds) { await forgetJobHere(job, photoIds); go({ name: 'jobs' }); }
    } else if (ask) {
      const ok = await st.deletePhoto(ask.photo);
      if (ok) forgetPhotoHere(ask.photo);
      setAsk(null);
    }
  }

  async function useAnyway(w: WorkImage) {
    setSmall((x) => x.filter((y) => y !== w));
    await shellStore.getState().upload(w.bytes, w.contentType, { allowSmall: true, longSide: w.longSide });
  }

  return (
    <>
      <TopBar title={p?.title || t('shell.photos.title')} screen="photos" context={{ job }} onBack={() => go({ name: 'jobs' })} />
      <Stepper job={job} on="photos" photos={photos.length} openPhoto={defaultPhoto(photos.map((x) => x.photo_id), (id) => s.maps[id] != null) ?? undefined} />
      <div className="content">
        <div className="wrap">
          <div className="hstack">
            <h2>{t('shell.photos.heading')}</h2>
            <span className={`chip ${c.enough ? 'chip-ok' : 'chip-warn'} num`}><bdi dir="ltr">{t('shell.photos.count', { n: c.n, min: c.min, max: c.max })}</bdi></span>
            <span className="spacer" />
            <button type="button" className="btn btn-primary btn-lg" disabled={!c.enough || working > 0 || s.busy}
              onClick={() => go({ name: 'processing', job })}>{t('shell.photos.next')}<ChevronRight size={20} className="rtl-flip" /></button>
          </div>
          {/* D-156: photo use for internal quality control, per job, stored by the engine. Unticked until the carpenter
              ticks it (opt-in until the lawyer answers); un-ticking later deletes any training copy (app-CLAUDE §3). */}
          <label className="check"><input type="checkbox" checked={p?.training_consent ?? false} disabled={!p || s.busy}
            onChange={(e) => void shellStore.getState().setTrainingConsent(e.target.checked)} />
            {t('shell.photos.consent')}</label>
          {/* T-042 P1 (D-212 answer 1): how to take the photos so they make one kitchen */}
          <section className="card vstack" style={{ gap: 6 }} aria-labelledby="photo-howto" data-photo-howto="">
            <strong id="photo-howto">{t('shell.photoHowTo.title')}</strong>
            <ul className="photo-howto">
              <li>{t('shell.photoHowTo.order')}</li>
              <li>{t('shell.photoHowTo.overlap')}</li>
              <li>{t('shell.photoHowTo.corners')}</li>
            </ul>
          </section>
          {s.refusal?.at === 'upload' && <ReasonBanner r={s.refusal} />}
          {s.refusal?.at === 'project' && <ReasonBanner r={s.refusal} />}
          {s.refusal?.at === 'delete' && <ReasonBanner r={s.refusal} />}
          {/* T-025: a closed job says when its photos go (or that they went, or that they are kept) */}
          {p?.photos_deleted_at ? <div className="banner banner-info" role="status"><Info size={20} />
            <div className="banner-text">{t('jobData.close.deleted', { date: day(p.photos_deleted_at) })}</div></div>
            : p?.closed_at && <div className="banner banner-info" role="status"><Info size={20} />
              <div className="banner-text">{p.photos_delete_at
                ? t('jobData.close.closed', { date: day(p.closed_at), deleteDate: day(p.photos_delete_at) })
                : t('jobData.close.closedKept', { date: day(p.closed_at) })}</div></div>}
          {bad && <ReasonBanner r={{ reason: 'PHOTO_TYPE' }} />}
          {small.map((w, i) => (
            <ReasonBanner key={i} r={{ reason: 'PHOTO_TOO_SMALL' }} extra={{ long_side: w.longSide }}>
              <div className="hstack">
                {/* Vera T-030 QA: once uploads are refused for this login (UPLOAD_NOT_ALLOWED) a waiting photo can't be
                    sent: no button that would only send another refused request, the reason instead */}
                {s.uploadsClosed
                  ? <span data-upload-closed="">{t('shell.photos.uploadsClosed')}</span>
                  : <button type="button" className="btn btn-outline" disabled={s.busy} onClick={() => void useAnyway(w)}>{t('shell.photos.useAnyway')}</button>}
                <button type="button" className="btn btn-outline" onClick={() => setSmall((x) => x.filter((y) => y !== w))}>{t('shell.photos.skip')}</button>
              </div>
            </ReasonBanner>
          ))}
          {/* T-058 (D-43): from the 2nd photo on, a quiet line on how to take close-ups (they link best facing the same
              wall); hidden at 0 photos (the first is the whole wall), when the job is full and on a closed job. Never blocks:
              a photo from the side is still accepted. */}
          {/* T-117 (owner D-270): while photos can still be added, a quiet line asks the carpenter to offer the homeowner
              to put away personal items first (the blur covers only faces, framed pictures and papers). Never blocks. */}
          {!c.full && !p?.closed_at && (
            <p className="shot-hint" role="note" data-privacy-hint=""><Info size={20} aria-hidden="true" />{t('shell.photos.privacyHint')}</p>
          )}
          {photos.length >= 1 && !c.full && !p?.closed_at && (
            <p className="shot-hint" role="note" data-shot-hint=""><Camera size={20} aria-hidden="true" />{t('shell.photos.straightHint')}</p>
          )}
          <div className="photos" data-busy={working > 0 || s.busy ? 'yes' : 'no'}>
            {photos.map((ph, i) => (
              <div key={ph.photo_id} className="ph">
                <EngineImage path={client.photoImagePath(ph.photo_id)} alt={t('shell.photo', { n: i + 1 })} />
                <span className="no num">{i + 1}</span>
                <button type="button" className="btn del" disabled={s.busy} aria-label={t('jobData.photo.delete', { n: i + 1 })}
                  onClick={() => setAsk({ photo: ph.photo_id, n: i + 1 })}><Trash2 size={20} /></button>
              </div>
            ))}
            {working > 0 && <div className="ph" style={{ display: 'grid', placeItems: 'center' }}><span className="spin" aria-label={t('shell.loading')} /></div>}
            {!c.full && (
              <button type="button" className="ph add" disabled={working > 0} onClick={() => input.current?.click()}>
                <span className="vstack" style={{ alignItems: 'center', gap: 4 }}><Camera size={28} />{t('shell.photos.add')}</span>
              </button>
            )}
          </div>
          <input ref={input} type="file" accept="image/jpeg,image/png,image/heic,image/heif" multiple hidden
            onChange={(e) => void add(e.target.files)} />
          {/* T-025: close the job (its photos are deleted later unless photo use is ticked) or delete it now */}
          {p && <div className="job-data">
            <button type="button" className="btn btn-outline" disabled={s.busy}
              onClick={() => void shellStore.getState().setClosed(!p.closed_at)}>
              {p.closed_at ? <><ArchiveRestore size={20} />{t('jobData.close.reopen')}</> : <><Archive size={20} />{t('jobData.close.close')}</>}</button>
            <span className="spacer" />
            <button type="button" className="btn btn-danger-outline" disabled={s.busy} onClick={() => setAsk('job')}>
              <Trash2 size={20} />{t('jobData.job.delete')}</button>
          </div>}
          {/* owner-eye r1 #3: the title names the job (as typed, isolated for RTL); no name → the general question */}
          {ask === 'job' && <ConfirmDialog id="delete-job" title={p?.title.trim()
            ? t('jobData.job.confirmTitle', { name: `\u2068${p.title.trim()}\u2069` }) : t('jobData.job.confirmTitleNoName')}
            text={t('jobData.job.confirmText', { n: photos.length })} yes={t('jobData.job.delete')} busy={s.busy}
            onYes={() => void confirmDelete()} onNo={() => setAsk(null)} />}
          {ask && ask !== 'job' && <ConfirmDialog id="delete-photo" title={t('jobData.photo.confirmTitle', { n: ask.n })}
            text={t('jobData.photo.confirmText')} yes={t('jobData.photo.yes')} busy={s.busy}
            onYes={() => void confirmDelete()} onNo={() => setAsk(null)} />}
        </div>
      </div>
    </>
  );
}
