// Job list (newest first) and the new-job form.
import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useStore } from 'zustand';
import { ChevronRight, Coins, LogOut, Plus } from 'lucide-react';
import { go } from '../../adapters/nav';
import { formatDay } from '../../core/dates';
import type { Country } from '../../core/locale';
import { jobLabel, jobsOpenFirst, photoCount } from '../../core/shell';
import { useCountry } from '../quote/common';
import { canGoBack, canSkip, currentStep, edit, isLast, next, prev, progress, shown, skip, startFlow } from '../../core/stepFlow';
import { DOOR_MODELS, JOB_COLOURS, JOB_STEPS, jobSetupStart, type DoorModel } from '../../core/setupSteps';
import { DoorIcon } from '../DoorIcon';
import { ChoiceGrid, StepWizard } from './StepWizard';
import { quoteBackend, signOutAndForget } from '../quote/deps';
import EndMeasuring from '../quote/EndMeasuring';
import { useMeasurerLock } from '../quote/measurer';
import { shellStore } from './deps';
import { ReasonBanner, TopBar } from './parts';

// T-018: the job date in the account country's format, the one every screen and the PDF use (core/dates.ts):
// US 12/16/2026, IL 16.12.2026 – whatever the app language
const date = (iso: string, country: Country) => formatDay(new Date(iso), country);

export function Jobs({ onSignOut }: { onSignOut: () => void }) {
  const { t } = useTranslation();
  const country = useCountry();
  const s = useStore(shellStore);
  const measuring = useMeasurerLock();
  useEffect(() => { void shellStore.getState().loadProjects(); }, []);

  return (
    <>
      <TopBar title={t('shell.jobs.title')} screen="jobs">
        <button type="button" className="btn btn-primary" onClick={() => go({ name: 'newJob' })}><Plus size={20} />{t('shell.jobs.new')}</button>
        {/* measurer mode (device lock, D-131 / D-146): no pricing settings; only the carpenter's code ends it */}
        {measuring ? <EndMeasuring />
          : <button type="button" aria-label={t('quote.settings.open')} className="btn btn-outline" onClick={() => go({ name: 'quoteSettings' })}><Coins size={20} /><span className="hide-phone">{t('quote.settings.open')}</span></button>}
        {/* measurer mode: no logout (it would wipe the carpenter's saved quotes); back after the code only */}
        {!measuring && <button type="button" className="btn btn-outline" onClick={() => void signOutAndForget().then((out) => out && onSignOut())} aria-label={t('shell.signOut')}>
          <LogOut size={20} className="rtl-flip" /><span className="hide-phone">{t('shell.signOut')}</span></button>}
      </TopBar>
      <div className="content">
        <div className="wrap">
          {s.refusal?.at === 'jobs' && <ReasonBanner r={s.refusal} />}
          {s.projects === null && !s.refusal && <span className="muted"><span className="spin" /> {t('shell.loading')}</span>}
          {s.projects?.length === 0 && <div className="card muted">{t('shell.jobs.empty')}</div>}
          <div className="list">
            {/* T-025 owner-eye #5: open jobs first, archived (closed) after; each keeps its own order */}
            {s.projects && jobsOpenFirst(s.projects).map((p) => {
              const n = s.photoCounts[p.project_id];                 // unknown until its count is read
              const c = n === undefined ? null : photoCount(n);
              return (
                <button key={p.project_id} type="button" className="li"
                  onClick={() => go(c?.enough ? { name: 'processing', job: p.project_id } : { name: 'photos', job: p.project_id })}>
                  <span className="vstack" style={{ gap: 2, minWidth: 0 }}>
                    <span className="t"><JobName p={p} /></span>
                    <span className="s">{c && <>{t('shell.jobs.photos', { n: c.n })} · </>}{date(p.created_at, country)}</span>
                  </span>
                  <span className="spacer" />
                  {p.closed_at && <span className="chip" data-archived>{t('jobData.jobs.archived')}</span>}
                  {c && <span className={`chip ${c.enough ? 'chip-info' : 'chip-warn'}`}>
                    {c.enough ? t('shell.jobs.ready') : t('shell.jobs.needPhotos', { n: c.min - c.n })}
                  </span>}
                  <ChevronRight size={20} className="rtl-flip" aria-hidden />
                </button>
              );
            })}
          </div>
        </div>
      </div>
    </>
  );
}

/** The job's name, or its per-account job number when it has none (D-156, CTO 12-17). */
export function JobName({ p }: { p: { title: string; job_number: number } }) {
  const { t } = useTranslation();
  const l = jobLabel(p);
  return 'name' in l ? <bdi>{l.name}</bdi> : <>{t('shell.jobs.untitled', { n: l.number })}</>;
}

export function NewJob() {
  const { t } = useTranslation();
  const s = useStore(shellStore);
  // T-123 (D-276): one question per step – the job's name, its door style, its colour – each may be skipped (no name =
  // the job number; no style or colour = none chosen, the preview starts with its default colour)
  const [flow, setFlow] = useState(() => startFlow(JOB_STEPS, jobSetupStart()));
  const step = currentStep(flow).id;
  const title = shown(flow, 'name');

  // the photo-use tick is asked for on the photo-upload screen, per job (D-156)
  async function create(f: typeof flow) {
    const title = f.values.name;
    const p = await shellStore.getState().createProject(title);
    if (!p) { setFlow({ ...f, done: false }); return; }   // refused: the last step stays, with the reason
    const look = { model: f.values.model, colour: f.values.colour };
    if (look.model || look.colour) await quoteBackend.saveJobLook?.(p.project_id, look).catch(() => { /* the job is made; no look kept */ });
    go({ name: 'photos', job: p.project_id });
  }
  const moved = (f: typeof flow) => { setFlow(f); if (f.done) void create(f); };
  const { n, of } = progress(flow);

  return (
    <>
      <TopBar title={t('shell.newJob.title')} screen="new-job" onBack={() => go({ name: 'jobs' })} />
      <div className="content">
        <div className="wrap wizard-wrap">
          <StepWizard id={step} n={n} of={of} busy={s.busy}
            title={t(step === 'name' ? 'setup.job.nameQ' : step === 'model' ? 'setup.job.modelQ' : 'setup.job.colourQ')}
            canBack={canGoBack(flow)} canSkip={canSkip(flow)} onBack={() => setFlow(prev(flow))}
            onSkip={() => moved(skip(flow))} onNext={() => moved(next(flow).flow)}
            nextLabel={isLast(flow) ? t('shell.newJob.create') : undefined}>
            {step === 'name' && (
              <label className="field"><span>{t('shell.newJob.name')}</span>
                <input className="input" value={title} maxLength={120} onChange={(e) => setFlow(edit(flow, 'name', e.target.value))} autoFocus /></label>
            )}
            {step === 'model' && (
              <ChoiceGrid<DoorModel> testId="job-model" label={t('setup.job.modelQ')} value={shown(flow, 'model')}
                onChange={(m) => setFlow(edit(flow, 'model', m))}
                options={DOOR_MODELS.map((m) => ({ id: m, label: t(`setup.model.${m}`), picture: <DoorIcon profile={m} size={1.8} /> }))} />
            )}
            {step === 'colour' && (
              <ChoiceGrid testId="job-colour" label={t('setup.job.colourQ')} value={shown(flow, 'colour')}
                onChange={(c) => setFlow(edit(flow, 'colour', c))}
                options={JOB_COLOURS.map(([c, name]) => ({ id: c, label: t(`swatch.${name}`), picture: <span className="swatch-fill" style={{ background: c }} /> }))} />
            )}
            {isLast(flow) && s.refusal?.at === 'project' && <ReasonBanner r={s.refusal} />}
          </StepWizard>
        </div>
      </div>
    </>
  );
}
