// Colour preview of one photo (server render, $0, refused on any paint outside the fronts). Always labelled
// "preview" (app-CLAUDE §6: no screen claims measurement accuracy).
// T-023 (flag `straighten`, off = this screen exactly as before): a second button "Align fronts" (D-176 step 2) after
// the as-is preview, on checked maps only (D-177); then a toggle As is | Aligned. Rules in core/straighten.ts.
import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useStore } from 'zustand';
import { AlignCenterVertical, Check, Palette, PenLine } from 'lucide-react';
import { go } from '../../adapters/nav';
import { mappedFirst } from '../../core/photoPick';
import { jobOpen, reasonText } from '../../core/shell';
import { straightenKey, straightenScreen, type NotShownCode } from '../../core/straighten';
import { client, flags, shellStore, straightenStore } from './deps';
import { ReasonBanner, Stepper, TopBar, useEngineImage } from './parts';

// neutral swatches only (no supplier catalogue colours without permission) – same set as the editor's preview
const SWATCHES: readonly (readonly [string, string])[] = [['#4F7A6A', 'green'], ['#2F3E4E', 'navy'], ['#E8E4DA', 'cream'],
  ['#8A6F55', 'brown'], ['#B85C4A', 'brick'], ['#7D8590', 'grey']];

// one message key per engine "not shown" code (written out, so the i18n test checks each one)
const NOT_SHOWN_TEXT: Record<NotShownCode, string> = {
  not_checked: 'preview.straighten.notShown.not_checked', wide_lens: 'preview.straighten.notShown.wide_lens',
  no_fronts: 'preview.straighten.notShown.no_fronts', weak_vp: 'preview.straighten.notShown.weak_vp',
  qa_failed: 'preview.straighten.notShown.qa_failed', other: 'preview.straighten.notShown.other',
};

export default function Preview({ job, photo }: { job: string; photo: string }) {
  const { t } = useTranslation();
  const s = useStore(shellStore);
  const [color, setColor] = useState(SWATCHES[0]![0]);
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
  const key = mc?.version != null ? straightenKey(photo, color, mc.version) : null;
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

  return (
    <>
      <TopBar title={n > 0 ? t('shell.photo', { n }) : t('shell.steps.preview')} screen="preview" context={{ job, photo }}
        onBack={() => go({ name: 'processing', job })}>
        <button type="button" className="btn btn-outline" onClick={() => go({ name: 'editor', job, photo })}><PenLine size={18} />{t('shell.steps.map')}</button>
      </TopBar>
      <Stepper job={job} on="preview" photos={photos.length} openPhoto={photo} />
      <div className="content">
        <div className="wrap">
          {chips.length > 1 && (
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
          )}
          {rd && !rd.available && rd.reason && <ReasonBanner r={{ reason: rd.reason }} />}
          {pv?.error && <ReasonBanner r={pv.error} />}
          {sv.error && <ReasonBanner r={sv.error} />}
          <div className="stage">
            {(render.url ?? base.url) && <img src={render.url ?? base.url!} alt={t('shell.photo', { n: Math.max(n, 1) })} draggable={false} />}
            {!base.url && !base.failed && <span className="spin" style={{ color: '#fff' }} />}
            {render.url && <span className="chip chip-est tag" data-label="preview">{t('label.preview')}</span>}
            {sv.toggle && key && (
              <div className="seg seg-tag" role="group" aria-label={t('preview.straighten.view')} data-straighten-view={sv.shown}>
                <button type="button" className="btn" aria-pressed={sv.shown === 'asIs'}
                  onClick={() => st.setView(key, 'asIs')}>{t('preview.straighten.asIs')}</button>
                <button type="button" className="btn" aria-pressed={sv.shown === 'aligned'}
                  onClick={() => st.setView(key, 'aligned')}>{t('preview.straighten.aligned')}</button>
              </div>
            )}
          </div>
          <div className="card hstack">
            <div className="swatches" role="group" aria-label={t('shell.preview.colour')}>
              {SWATCHES.map(([c, name]) => (
                <button key={c} type="button" className="swatch" style={{ background: c }} aria-label={t(`swatch.${name}`)} aria-pressed={color === c}
                  onClick={() => setColor(c)} />
              ))}
            </div>
            <span className="spacer" />
            {running && <span className="muted"><span className="spin" /> {t('shell.preview.running')}</span>}
            {noMap
              ? <span className="muted" role="status" data-why="notMapped">{t('shell.preview.needMap')}</span>
              : <button type="button" className="btn btn-primary btn-lg" disabled={running || s.maps[photo] == null || (rd ? !rd.available : false)}
                onClick={() => void s.preview(photo, color)}><Palette size={20} />{t('shell.preview.make')}</button>}
            {sv.button && (
              <div className="straighten-step">
                {sv.running && <span className="muted"><span className="spin" /> {t('preview.straighten.running')}</span>}
                <button type="button" className="btn btn-outline btn-lg" disabled={!sv.enabled} data-straighten="make"
                  aria-describedby={why ? 'straighten-why' : undefined}
                  onClick={() => void straightenStore.getState().straighten(photo, color)}>
                  <AlignCenterVertical size={20} />{t('preview.straighten.make')}</button>
                {why && <span id="straighten-why" className="muted straighten-why" data-why={sv.why ?? sv.serverReason}>{why}</span>}
                {notShown && <span className="muted straighten-why" role="status" data-not-shown={sv.notShown}>{notShown}</span>}
              </div>
            )}
          </div>
        </div>
      </div>
    </>
  );
}
