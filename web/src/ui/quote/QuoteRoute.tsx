// Step 4 of a job, "quote": scale → price (behind the gate, or the simple quote) → the customer's estimate → measuring,
// plus the numbered drawing. The customer's estimate has no step bar and no flow bar (§11.3-6).
import { useEffect, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { Link2, Settings as Gear } from 'lucide-react';
import { go } from '../../adapters/nav';
import { defaultPhoto } from '../../core/photoPick';
import { openingCounts, quoteChrome, quoteCountry, withQuoteUnits, type QuoteStep } from '../../core/quoteFlow';
import { ReasonBanner, Stepper, TopBar } from '../shell/parts';
import { SummaryBar } from '../shell/SummaryBar';
import { summaryOnStep } from '../../core/summary';
import { JobSaveBanner, QuoteFlow, quoteWord, retryJobSave, useJobQuote } from './common';
import Elevation from './Elevation';
import Estimate from './Estimate';
import Gate from './Gate';
import { lockPrice, unlockPrice, usePriceLock } from './lock';
import Measure from './Measure';
import Openings from './Openings';
import EndMeasuring from './EndMeasuring';
import { useMeasurer } from './measurer';
import Price from './Price';
import Scale from './Scale';
import Simple from './Simple';
import './quote.css';

export default function QuoteRoute({ job, step: asked }: { job: string; step: QuoteStep }) {
  const { t } = useTranslation();
  const jq = useJobQuote(job);
  const unlocked = usePriceLock();
  // T-041 (D-210): back-links and the preview link open the first mapped photo, not photo 1
  const openPhoto = defaultPhoto(jq.photos.map((x) => x.photo_id), (id) => jq.maps.some((m) => m.photo === id));
  // measurer mode (D-131, D-146): from the measuring step on, a device lock: no price tab, no pricing gear, no price
  // step and no customer estimate on any screen, until the carpenter's code ends it (EndMeasuring) or the login ends
  const measurer = useMeasurer(asked);
  const chrome = quoteChrome(jq.kind, measurer, asked, jq.q ? !!jq.q.signed : null);   // D-159 gate in core
  const step = chrome.show;
  useEffect(() => { if (step !== asked) go({ name: 'quote', job, step }); }, [step, asked, job]);
  const customer = step === 'estimate';
  useEffect(() => { if (step !== 'price') lockPrice(); }, [step]);
  // the calculated quote starts with the scale (D-111)
  useEffect(() => {
    if (!jq.loading && step === 'price' && jq.kind === 'calculated' && jq.q && jq.maps.length && !Object.keys(jq.q.scales).length) {
      go({ name: 'quote', job, step: 'scale' });
    }
  }, [jq.loading, step, jq.kind, jq.q, jq.maps.length, job]);
  const leave = () => (openPhoto ? go({ name: 'preview', job, photo: openPhoto }) : go({ name: 'jobs' }));

  let body: ReactNode = <div className="content"><span className="spin" /></div>;
  if (jq.error) body = <div className="content"><div className="wrap"><ReasonBanner r={{ reason: jq.error }} /></div></div>;
  else if (!jq.loading && jq.s && jq.q && jq.fronts) {
    // T-020: every job screen shows the area in the quote's own unit (m² / sq ft); rates stay per m²
    const p = { job, s: withQuoteUnits(jq.s, jq.q), q: jq.q, maps: jq.maps, photoNo: jq.photoNo, fronts: jq.fronts.fronts, covers: jq.fronts.covers, update: jq.update };
    if (step === 'scale') body = <Scale {...p} measurer={measurer} />;
    else if (step === 'price') {
      body = jq.kind === 'simple' ? <Simple {...p} previewPhoto={openPhoto} />
        : unlocked ? <Price {...p} trimmed={Object.fromEntries(jq.photos.map((x) => [x.photo_id, x.latest_render?.worktop_trimmed]))} />
        : <><div className="content"><div className="ghost blurred" aria-hidden="true"><div className="card" /><div className="card" /></div></div>
          <Gate mode={jq.s.gate} onOpen={unlockPrice} onCancel={leave} /></>;
    } else if (step === 'estimate') body = <Estimate {...p} title={jq.title} kind={jq.kind} photos={jq.photos.map((x) => x.photo_id)}
      latest={Object.fromEntries(jq.photos.map((x) => [x.photo_id, x.latest_render]))} />;
    else if (step === 'measure') body = <Measure {...p} measurer={measurer} />;
    else if (step === 'openings') body = <Openings job={job} q={jq.q} maps={jq.maps} photoNo={jq.photoNo} kind={jq.kind} measurer={measurer} update={jq.update} />;
    else body = <Elevation job={job} maps={jq.maps} photoNo={jq.photoNo} kind={jq.kind} measurer={measurer} country={quoteCountry(jq.q)} />;
  }

  return (
    <div className="quote-screen">
      <TopBar title={customer ? t(quoteWord('quote.flow.estimate', jq.kind)) : t('shell.steps.quote')} screen={`quote-${step}`} context={{ job }}
        onBack={customer ? undefined : leave}>
        {!customer && measurer && <EndMeasuring onEnded={() => { unlockPrice('pin'); go({ name: 'quote', job, step: 'price' }); }} />}
        {!customer && chrome.gear && <button type="button" className="btn btn-outline" aria-label={t('quote.settings.title')} onClick={() => go({ name: 'quoteSettings' })}><Gear size={20} /></button>}
      </TopBar>
      {!customer && <Stepper job={job} on="quote" photos={jq.photos.length} openPhoto={openPhoto ?? undefined} quoteStep={chrome.quoteStep} />}
      {!customer && jq.q && jq.s && <QuoteFlow job={job} kind={jq.kind} on={step} locked={chrome.locked} measurer={measurer}
        badge={{ openings: openingCounts(jq.maps).toCheck }} />}
      {!customer && !jq.error && jq.codesError && (
        <div className="wrap codes-err"><ReasonBanner r={{ reason: jq.codesError }}><span>{t('quote.codesLocal')}</span></ReasonBanner></div>)}
      {!jq.error && <JobSaveBanner save={jq.jobSave} onRetry={retryJobSave(jq.update)} />}
      {/* T-042 P1 (D-212 answer 4): links not checked yet only warn; each linked front is counted once */}
      {!customer && !jq.error && jq.kitchenUnchecked > 0 && (
        <div className="wrap no-print"><div className="banner banner-warn" role="status" data-kitchen-unchecked={jq.kitchenUnchecked}>
          <Link2 size={20} /><div className="banner-text">{t('shell.kitchen.quoteWarn', { n: jq.kitchenUnchecked })}</div>
          <button type="button" className="btn btn-outline" onClick={() => go({ name: 'kitchen', job })}>{t('shell.kitchen.quoteCheck')}</button>
        </div></div>)}
      {!customer && !jq.error && jq.kitchenError && (
        <div className="wrap no-print"><ReasonBanner r={{ reason: jq.kitchenError }} /></div>)}
      {body}
      {/* T-122: the quote's count and the list, on every carpenter step (not the customer's estimate) */}
      {!customer && summaryOnStep(step) && <SummaryBar job={job} listStep={chrome.quoteStep} here={step === chrome.quoteStep} />}
    </div>
  );
}
