// Colour preview of one photo (server render, $0, refused on any paint outside the fronts). Always labelled
// "preview" (app-CLAUDE §6: no screen claims measurement accuracy).
import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useStore } from 'zustand';
import { Palette, PenLine } from 'lucide-react';
import { go } from '../../adapters/nav';
import { jobOpen } from '../../core/shell';
import { client, shellStore } from './deps';
import { ReasonBanner, Stepper, TopBar, useEngineImage } from './parts';

// neutral swatches only (no supplier catalogue colours without permission) – same set as the editor's preview
const SWATCHES = ['#4F7A6A', '#2F3E4E', '#E8E4DA', '#8A6F55', '#B85C4A', '#7D8590'];

export default function Preview({ job, photo }: { job: string; photo: string }) {
  const { t } = useTranslation();
  const s = useStore(shellStore);
  const [color, setColor] = useState(SWATCHES[0]!);
  useEffect(() => {
    void shellStore.getState().loadHealth();
    if (shellStore.getState().project?.project_id !== job) void shellStore.getState().openProject(job);
  }, [job]);

  const p = s.project?.project_id === job ? s.project : null;
  const photos = p?.photos ?? [];
  const n = photos.findIndex((x) => x.photo_id === photo) + 1;
  const pv = s.previews[photo];
  const running = jobOpen(pv?.job ?? undefined);
  const done = pv?.job?.status === 'done' ? pv.job : null;
  const render = useEngineImage(done ? client.jobImagePath(done.job_id) : null);
  const base = useEngineImage(client.photoImagePath(photo));
  const rd = s.health?.render;

  return (
    <>
      <TopBar title={n > 0 ? t('shell.photo', { n }) : t('shell.steps.preview')} screen="preview" context={{ job, photo }}
        onBack={() => go({ name: 'processing', job })}>
        <button type="button" className="btn btn-outline" onClick={() => go({ name: 'editor', job, photo })}><PenLine size={18} />{t('shell.steps.map')}</button>
      </TopBar>
      <Stepper job={job} on="preview" photos={photos.length} firstPhoto={photo} />
      <div className="content">
        <div className="wrap">
          {rd && !rd.available && rd.reason && <ReasonBanner r={{ reason: rd.reason }} />}
          {pv?.error && <ReasonBanner r={pv.error} />}
          <div className="stage">
            {(render.url ?? base.url) && <img src={render.url ?? base.url!} alt={t('shell.photo', { n: Math.max(n, 1) })} draggable={false} />}
            {!base.url && !base.failed && <span className="spin" style={{ color: '#fff' }} />}
            {render.url && <span className="chip chip-est tag" data-label="preview">{t('label.preview')}</span>}
          </div>
          <div className="card hstack">
            <div className="swatches" role="group" aria-label={t('shell.preview.colour')}>
              {SWATCHES.map((c) => (
                <button key={c} type="button" className="swatch" style={{ background: c }} aria-label={c} aria-pressed={color === c}
                  onClick={() => setColor(c)} />
              ))}
            </div>
            <span className="spacer" />
            {running && <span className="muted"><span className="spin" /> {t('shell.preview.running')}</span>}
            <button type="button" className="btn btn-primary btn-lg" disabled={running || (rd ? !rd.available : false)}
              onClick={() => void s.preview(photo, color)}><Palette size={20} />{t('shell.preview.make')}</button>
          </div>
        </div>
      </div>
    </>
  );
}
