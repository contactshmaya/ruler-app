// T-123 (D-276 "Adopt 4"): the pricing defaults one question per step, with Previous / Skip / Next (core/stepFlow.ts,
// core/setupSteps.ts). Shown on the first visit to the settings (settings made by this build) and from the settings
// form's "Step by step" button. Next saves that step at once, by the full form's own rules; Skip leaves the value as it
// was. "All settings on one page" ends the steps and opens the full form, where every value can still be changed.
// Behind the code like the form (only reached from SettingsBody). Plain labels only (D-131).
import { useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { Calculator, Coins, FileText, Hammer, Package, Percent, Recycle, Ruler, Truck, Wallet } from 'lucide-react';
import { FRONTS_PER_DAY, areaUnitOf, taxDisplay, type QuoteKind, type QuoteSettings } from '../../core/quoteFlow';
import { localeFor } from '../../core/locale';
import { canGoBack, canSkip, currentStep, edit, isLast, next, prev, progress, shown, skip, startFlow, type Flow } from '../../core/stepFlow';
import { freeMaterialId, PRICE_STEPS, priceSetupPatch, priceSetupStart, type PriceSetupValues } from '../../core/setupSteps';
import type { PricingSettings } from '../../core/pricing';
import { ChoiceGrid, StepWizard, type GridOption } from '../shell/StepWizard';
import { NumField, RateField, SetTaxRateNote, TaxRateField, useCountry, useFmt } from './common';

type V = PriceSetupValues;
const pic = (icon: ReactNode) => <span className="choice-icon">{icon}</span>;

export default function SettingsSetup({ s, save, onDone }:
  { s: QuoteSettings; save: (p: Partial<QuoteSettings>) => void; onDone: () => void }) {
  const { t } = useTranslation();
  const f = useFmt();
  const country = useCountry();
  const [flow, setFlow] = useState<Flow<V>>(() => startFlow(PRICE_STEPS, priceSetupStart(s)));
  const step = currentStep(flow).id;
  const cur = f.sign(s.currency);
  const areaUnit = areaUnitOf(localeFor(country).units);
  const unit = t(`quote.unit.${areaUnit}`);
  const perUnit = t(`quote.settings.perUnit.${areaUnit}`);
  const { n, of } = progress(flow);

  // one save per move: the kept step and, after the last step, the end of the first-run steps together
  function moved(fl: Flow<V>, kept: ReturnType<typeof next<V>>['kept']) {
    setFlow(fl);
    const patch = kept ? priceSetupPatch(s, kept.id, kept.value as V[typeof kept.id], freeMaterialId(s)) : {};
    if (fl.done) { save({ ...patch, setup: 'done' }); onDone(); }
    else if (kept) save(patch);
  }
  const set = <K extends keyof V>(id: K, v: V[K]) => setFlow(edit(flow, id, v));
  const choice = <T extends string>(value: T | null, options: GridOption<T>[], onChange: (v: T) => void) =>
    <ChoiceGrid<T> testId={`setup-${step}`} label={t(`quote.setup.q.${step}`)} value={value} options={options} onChange={onChange} />;

  let body: ReactNode = null;
  if (step === 'kind') {
    body = choice<QuoteKind>(shown(flow, 'kind'), [
      { id: 'simple', label: t('quote.settings.simple'), picture: pic(<FileText size={30} />) },
      { id: 'calculated', label: t('quote.settings.calculated'), picture: pic(<Calculator size={30} />) },
    ], (k) => set('kind', k));
  } else if (step === 'method') {
    const fee = shown(flow, 'method');
    body = <>
      {choice<'area' | 'fee'>(fee === null ? 'area' : 'fee', [
        { id: 'area', label: t('quote.settings.areaOnly'), picture: pic(<Ruler size={30} />) },
        { id: 'fee', label: t('quote.settings.areaFee'), picture: pic(<Coins size={30} />) },
      ], (m) => set('method', m === 'area' ? null : fee ?? 0))}
      {fee !== null && <label className="field"><span>{t('quote.settings.perFront')}</span>
        <NumField label={t('quote.settings.perFront')} unit={t('quote.settings.perFrontUnit', { cur })} width={96}
          value={fee} onChange={(v) => set('method', v ?? 0)} /></label>}
    </>;
  } else if (step === 'material') {
    const m = shown(flow, 'material');
    body = <div className="vstack">
      <label className="field"><span>{t('quote.setup.materialName')}</span>
        <input className="input" aria-label={t('quote.settings.materialName', { n: 1 })} value={m.name}
          onChange={(e) => set('material', { ...m, name: e.target.value })} /></label>
      <label className="field"><span>{t('quote.setup.rate', { unit: perUnit })}</span>
        <RateField label={t('quote.settings.rate', { unit: perUnit, n: 1 })} unitText={t('quote.settings.rateUnit', { cur, unit })} width={96}
          field="setup.rate" unit={areaUnit} value={m.ratePerArea} onChange={(v) => set('material', { ...m, ratePerArea: v })} /></label>
    </div>;
  } else if (step === 'handles' || step === 'hinges') {
    const v = shown(flow, step);
    const h = step === 'handles';
    body = <>
      {choice<'reuse' | 'new'>(v === null ? 'reuse' : 'new', [
        { id: 'reuse', label: t(h ? 'quote.settings.reuseHandles' : 'quote.settings.reuseHinges'), picture: pic(<Recycle size={30} />) },
        { id: 'new', label: t(h ? 'quote.settings.handleBudget' : 'quote.settings.newHinges'), picture: pic(<Package size={30} />) },
      ], (c) => set(step, c === 'reuse' ? null : v ?? 0))}
      {v !== null && <label className="field"><span>{t(h ? 'quote.settings.handles' : 'quote.settings.hinges')}</span>
        <NumField label={t(h ? 'quote.settings.handles' : 'quote.settings.hinges')} width={96}
          unit={t(h ? 'quote.settings.perFrontUnit' : 'quote.settings.perDoor', { cur })} value={v} onChange={(x) => set(step, x ?? 0)} /></label>}
    </>;
  } else if (step === 'delivery') {
    const d = shown(flow, 'delivery');
    body = <>
      {choice<PricingSettings['delivery']['mode']>(d.mode, [
        { id: 'flat', label: t('quote.settings.flat'), picture: pic(<Truck size={30} />) },
        { id: 'percentOfMaterial', label: t('quote.settings.pctMaterial'), picture: pic(<Percent size={30} />) },
      ], (m) => { if (m !== d.mode) set('delivery', m === 'flat' ? { mode: 'flat', amount: 0 } : { mode: 'percentOfMaterial', pct: 0 }); })}
      <label className="field"><span>{t('quote.settings.delivery')}</span>
        {d.mode === 'flat'
          ? <NumField label={t('quote.settings.delivery')} unit={cur} width={96} value={d.amount} onChange={(v) => set('delivery', { mode: 'flat', amount: v ?? 0 })} />
          : <NumField label={t('quote.settings.delivery')} unit="%" width={72} value={d.pct} onChange={(v) => set('delivery', { mode: 'percentOfMaterial', pct: v ?? 0 })} />}</label>
    </>;
  } else if (step === 'install') {
    const i = shown(flow, 'install');
    body = <>
      {choice<PricingSettings['install']['mode']>(i.mode, [
        { id: 'daily', label: t('quote.settings.daily'), picture: pic(<Hammer size={30} />) },
        { id: 'perFront', label: t('quote.settings.perFrontInstall'), picture: pic(<Wallet size={30} />) },
      ], (m) => { if (m !== i.mode) set('install', m === 'daily' ? { mode: 'daily', dayRate: 0, frontsPerDay: FRONTS_PER_DAY } : { mode: 'perFront', rate: 0 }); })}
      {i.mode === 'daily' ? <>
        <label className="field"><span>{t('quote.settings.install')}</span>
          <NumField label={t('quote.settings.install')} unit={t('quote.settings.perDay', { cur })} width={96} value={i.dayRate}
            onChange={(v) => set('install', { ...i, dayRate: v ?? 0 })} /></label>
        <label className="field"><span>{t('quote.settings.frontsPerDay')}</span>
          <NumField label={t('quote.settings.frontsPerDay')} width={72} step="int" value={i.frontsPerDay}
            onChange={(v) => set('install', { ...i, frontsPerDay: v ?? 0 })} /></label>
      </> : <label className="field"><span>{t('quote.settings.install')}</span>
        <NumField label={t('quote.settings.install')} unit={t('quote.settings.perFrontUnit', { cur })} width={96} value={i.rate}
          onChange={(v) => set('install', { mode: 'perFront', rate: v ?? 0 })} /></label>}
    </>;
  } else if (step === 'sidePanel') {
    // T-130: the price of one side panel the photos miss (blank = not set; used by the price step's side panels line)
    body = <label className="field"><span>{t('quote.settings.sidePanel')}</span>
      <NumField label={t('quote.settings.sidePanel')} unit={t('quote.settings.perSidePanel', { cur })} width={96}
        value={shown(flow, 'sidePanel')} onChange={(v) => set('sidePanel', v)} /></label>;
  } else if (step === 'profit') {
    body = <label className="field"><span>{t('quote.settings.profit')}</span>
      <NumField label={t('quote.settings.profit')} unit="%" width={72} value={shown(flow, 'profit')} onChange={(v) => set('profit', v ?? 0)} /></label>;
  } else {
    const r = shown(flow, 'tax');
    body = <div className="vstack">
      <label className="field"><span>{s.tax.label}</span>
        <TaxRateField field="setup.tax" label={t('quote.settings.taxRate')} value={r} onChange={(v) => set('tax', v)} /></label>
      <SetTaxRateNote d={taxDisplay({ ...s.tax, ratePct: r }, country)} tax={s.tax.label} />
    </div>;
  }

  return (
    <div className="wrap wizard-wrap">
      <StepWizard id={step} n={n} of={of} title={t(`quote.setup.q.${step}`)}
        canBack={canGoBack(flow)} canSkip={canSkip(flow)} onBack={() => setFlow(prev(flow))}
        onSkip={() => moved(skip(flow), null)} onNext={() => { const r = next(flow); moved(r.flow, r.kept); }}
        nextLabel={isLast(flow) ? t('setup.finish') : undefined}
        footNote={<button type="button" className="btn wz-all" onClick={() => { save({ setup: 'done' }); onDone(); }}>{t('quote.setup.all')}</button>}>
        {body}
      </StepWizard>
    </div>
  );
}
