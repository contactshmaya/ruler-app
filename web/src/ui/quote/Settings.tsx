// The carpenter's pricing defaults (D-89): set once, copied into each job and changeable there. Plain labels only,
// no field explanations or decision numbers (D-131; help drafts in the design report §11.2). Saved at once.
// Behind the code (always the code, also when the price screen only asks for a confirm): it shows the margins.
// Changing the gate or the code asks for the current code again.
import { useEffect, useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { useStore } from 'zustand';
import { Check, ListOrdered, Plus, X } from 'lucide-react';
import { go } from '../../adapters/nav';
import { MAX_MATERIALS, type PricingSettings, type TaxMode } from '../../core/pricing';
import { areaUnitOf, FRONTS_PER_DAY, MAX_PAYMENTS, MIN_PAYMENTS, paymentsTotal, saveChip, taxDisplay, type GateMode, type QuoteKind, type QuoteSettings } from '../../core/quoteFlow';
import { COUNTRIES, localeFor, type Country } from '../../core/locale';
import { TAX_FIELD } from '../../core/quoteStore';
import { shellStore } from '../shell/deps';
import { ReasonBanner, TopBar } from '../shell/parts';
import { CurText, defaultTexts, NumField, RateField, Seg, SetTaxRateNote, useCountry, useFmt, useLocalSettings, usePhone, TaxRateField } from './common';
import { quoteBackend, quoteStore } from './deps';
import { BusinessCard } from './Business';
import DeleteAccount from './DeleteAccount';
import SettingsSetup from './SettingsSetup';
import { setupPending } from '../../core/setupSteps';
import Gate from './Gate';
import { lockPrice, unlockPrice, usePriceLock } from './lock';
import './quote.css';

export default function Settings() {
  const { t } = useTranslation();
  const open = usePriceLock();
  useEffect(() => () => lockPrice(), []);   // leaving settings shuts the protected screens
  if (open !== 'pin') {
    return <><div className="content"><div className="ghost blurred" aria-hidden="true"><div className="card" /><div className="card" /></div></div>
      <Gate mode="pin" onOpen={unlockPrice} onCancel={() => go({ name: 'jobs' })} /></>;
  }
  return <SettingsBody />;
}

function SettingsBody() {
  const { t } = useTranslation();
  const phone = usePhone();
  const f = useFmt();
  const s = useLocalSettings(useStore(quoteStore, (x) => x.settings));   // untouched default texts in this language
  const [more, setMore] = useState(false);
  const [newPin, setNewPin] = useState(false);
  const [gateTo, setGateTo] = useState<GateMode | null>(null);   // a gate change waiting for the current code
  const country = useCountry();
  const chip = useStore(quoteStore, (x) => saveChip(x.saveState, x.invalidFields));
  const [countryErr, setCountryErr] = useState<string | null>(null);
  useEffect(() => { void quoteStore.getState().loadSettings(defaultTexts(t)); }, []);   // the texts only seed new settings
  // T-123 (D-276): new settings open as one question per step; the form's "Step by step" button opens them again
  const [steps, setSteps] = useState<boolean | null>(null);
  useEffect(() => { if (s && steps === null) setSteps(setupPending(s)); }, [s, steps]);
  if (!s || steps === null) return <div className="content muted">{t('shell.loading')}</div>;
  // a failed save shows on the chip (store saveState), so the error is not thrown on further here
  const save = (p: Partial<QuoteSettings>) => void quoteStore.getState().saveSettings({ ...s, ...p }).catch(() => {});
  const cur = f.sign(s.currency);
  // T-020 (D-161): rates are shown per the account country's area unit (m² / sq ft) and stored per m²
  const areaUnit = areaUnitOf(localeFor(country).units);
  const unit = t(`quote.unit.${areaUnit}`);
  // T-020 r2 (owner-eye 4): the material titles name the unit in words ("per sq ft" / «לרגל רבוע»)
  const perUnit = t(`quote.settings.perUnit.${areaUnit}`);
  const free = Array.from({ length: MAX_MATERIALS * 2 }, (_, i) => `m${i + 1}`).filter((id) => !s.materials.some((m) => m.id === id));
  const slots = Array.from({ length: MAX_MATERIALS }, (_, i) => s.materials[i] ?? { id: free[i - s.materials.length]!, name: '', ratePerArea: 0 });
  const shown = more ? slots : slots.slice(0, Math.max(5, s.materials.length + 1));
  const cur0: QuoteSettings = s;
  function setMat(i: number, p: Partial<PricingSettings['materials'][number]>) {
    const ms = slots.map((m, j) => (j === i ? { ...m, ...p } : m));
    const keep = ms.filter((m) => m.name.trim() || m.ratePerArea);
    const active = keep.some((m) => m.id === cur0.activeMaterial) ? cur0.activeMaterial : keep[0]?.id ?? '';
    save({ materials: keep, activeMaterial: active });
  }
  const total = paymentsTotal(s.payments);
  // T-018: the account's country. Only NEW quotes take its currency; quotes already made keep theirs, and no number
  // the carpenter typed changes (the rates are kept as they are, only their currency label follows).
  async function changeCountry(c: Country) {
    if (c === country) return;
    setCountryErr(null);
    const reason = await shellStore.getState().setCountry(c);
    if (reason) { setCountryErr(reason); return; }
    save({ currency: localeFor(c).currency });
  }

  return (
    <div className="quote-screen">
      <TopBar title={phone ? t('quote.settings.titleShort') : t('quote.settings.title')} screen="quote-settings" onBack={() => go({ name: 'jobs' })}>
        {/* T-019 r4: the real save state from the store (core saveChip), never a fixed "Saved" */}
        {chip === 'saved' && <span className="chip chip-ok hide-phone" data-save="saved"><Check size={16} />{t('quote.settings.saved')}</span>}
        {chip === 'saving' && <span className="chip hide-phone" data-save="saving">{t('quote.settings.saveState.saving')}</span>}
        {chip === 'invalid' && <span className="chip chip-warn" role="status" data-save="invalid">{t('quote.settings.saveState.invalid')}</span>}
        {chip === 'failed' && <span className="chip chip-err" role="alert" data-save="failed">{t('quote.settings.saveState.failed')}</span>}
        {!steps && <button type="button" className="btn btn-outline" data-setup-open="" aria-label={t('quote.setup.open')} onClick={() => setSteps(true)}>
          <ListOrdered size={20} /><span className="hide-phone">{t('quote.setup.open')}</span></button>}
      </TopBar>
      {steps ? <div className="content"><SettingsSetup s={s} save={save} onDone={() => setSteps(false)} /></div> : <>
      <div className="content">
        <div className="set">
          <div className="list-card">
            <Frow label={t('quote.settings.country')}>
              <div className="vstack" style={{ gap: 6 }}>
                <Seg<Country> label={t('quote.settings.country')} value={country} onChange={(c) => void changeCountry(c)}
                  options={COUNTRIES.map((c) => ({ id: c, label: t(`shell.country.names.${c}`) }))} />
                <span className="muted" style={{ fontSize: 'var(--fs-label)' }}><CurText text={t('quote.settings.countryNote', { cur: `${t(`quote.settings.currencyName.${s.currency}`)} (${cur})`, units: t(`quote.settings.countryUnits.${localeFor(country).units}`) })} /></span>
              </div>
            </Frow>
            {countryErr && <ReasonBanner r={{ reason: countryErr }} />}
            <Frow label={t('quote.settings.type')}>
              <Seg<QuoteKind> label={t('quote.settings.type')} value={s.defaultKind} onChange={(k) => save({ defaultKind: k })}
                options={[{ id: 'simple', label: t('quote.settings.simple') }, { id: 'calculated', label: t('quote.settings.calculated') }]} />
            </Frow>
          </div>

          {/* T-040 item 4: business details + logo, kept on the engine (the name moved here from the device settings) */}
          <h3 className="section-h">{t('quote.settings.bizTitle')}</h3>
          <BusinessCard deviceName={s.business} />

          <h3 className="section-h">{t('quote.settings.materials', { unit: perUnit })}</h3>
          <div className="list-card">
            <Frow label={t('quote.settings.method')}>
              <Seg label={t('quote.settings.method')} value={s.perFrontFee === null ? 'area' : 'fee'}
                onChange={(m) => save({ perFrontFee: m === 'area' ? null : s.perFrontFee ?? 0 })}
                options={[{ id: 'area', label: t('quote.settings.areaOnly') }, { id: 'fee', label: t('quote.settings.areaFee') }]} />
            </Frow>
            {s.perFrontFee !== null && (
              <Frow label={t('quote.settings.perFront')}>
                <NumField label={t('quote.settings.perFront')} unit={t('quote.settings.perFrontUnit', { cur })} width={64}
                  value={s.perFrontFee} onChange={(v) => save({ perFrontFee: v ?? 0 })} />
              </Frow>
            )}
            <div className="mats">
              {shown.map((m, i) => (
                <div key={m.id} className={`mat${m.name || m.ratePerArea ? '' : ' empty'}`}>
                  <span className="no num">{i + 1}</span>
                  <input className="input" aria-label={t('quote.settings.materialName', { n: i + 1 })} value={m.name} onChange={(e) => setMat(i, { name: e.target.value })} />
                  {/* T-020: per m² (IL), or per sq ft with cents (US); stored per m², unrounded */}
                  <RateField label={t('quote.settings.rate', { unit: perUnit, n: i + 1 })} unitText={t('quote.settings.rateUnit', { cur, unit })} width={72} field={`settings.rate.${m.id}`}
                    unit={areaUnit} value={m.ratePerArea} onChange={(v) => setMat(i, { ratePerArea: v })} />
                </div>
              ))}
              {!more && shown.length < MAX_MATERIALS && (
                <div className="mat empty"><span className="no num">{shown.length + 1}–{MAX_MATERIALS}</span>
                  <span className="muted">{t('quote.settings.moreSlots', { n: MAX_MATERIALS - shown.length })}</span>
                  <button type="button" className="btn btn-outline" onClick={() => setMore(true)}>{t('quote.settings.show')}</button></div>
              )}
            </div>
          </div>

          <h3 className="section-h">{t('quote.settings.logistics')}</h3>
          <div className="list-card">
            <Frow label={t('quote.settings.delivery')}>
              <Seg label={t('quote.settings.delivery')} value={s.delivery.mode}
                onChange={(m) => save({ delivery: m === 'flat' ? { mode: 'flat', amount: 0 } : { mode: 'percentOfMaterial', pct: 0 } })}
                options={[{ id: 'flat', label: t('quote.settings.flat') }, { id: 'percentOfMaterial', label: t('quote.settings.pctMaterial') }]} />
              {s.delivery.mode === 'flat'
                ? <NumField label={t('quote.settings.delivery')} unit={cur} width={72} value={s.delivery.amount} onChange={(v) => save({ delivery: { mode: 'flat', amount: v ?? 0 } })} />
                : <NumField label={t('quote.settings.delivery')} unit="%" width={56} value={s.delivery.pct} onChange={(v) => save({ delivery: { mode: 'percentOfMaterial', pct: v ?? 0 } })} />}
            </Frow>
            <Frow label={t('quote.settings.install')}>
              <Seg label={t('quote.settings.install')} value={s.install.mode}
                onChange={(m) => save({ install: m === 'daily' ? { mode: 'daily', dayRate: 0, frontsPerDay: FRONTS_PER_DAY } : { mode: 'perFront', rate: 0 } })}
                options={[{ id: 'daily', label: t('quote.settings.daily') }, { id: 'perFront', label: t('quote.settings.perFrontInstall') }]} />
              {s.install.mode === 'daily'
                ? <NumField label={t('quote.settings.install')} unit={t('quote.settings.perDay', { cur })} width={72} value={s.install.dayRate}
                  onChange={(v) => save({ install: { ...(s.install as Extract<PricingSettings['install'], { mode: 'daily' }>), dayRate: v ?? 0 } })} />
                : <NumField label={t('quote.settings.install')} unit={t('quote.settings.perFrontUnit', { cur })} width={72} value={s.install.rate}
                  onChange={(v) => save({ install: { mode: 'perFront', rate: v ?? 0 } })} />}
            </Frow>
            {s.install.mode === 'daily' && (
              <Frow label={t('quote.settings.frontsPerDay')}>
                <NumField label={t('quote.settings.frontsPerDay')} width={56} step="int" value={s.install.frontsPerDay}
                  onChange={(v) => save({ install: { ...(s.install as Extract<PricingSettings['install'], { mode: 'daily' }>), frontsPerDay: v ?? 0 } })} />
              </Frow>
            )}
            <Frow label={t('quote.settings.hinges')}>
              <Seg label={t('quote.settings.hinges')} value={s.hardware.hingesPerDoor === null ? 'reuse' : 'new'}
                onChange={(m) => save({ hardware: { ...s.hardware, hingesPerDoor: m === 'reuse' ? null : 0 } })}
                options={[{ id: 'reuse', label: t('quote.settings.reuseHinges') }, { id: 'new', label: t('quote.settings.newHinges') }]} />
              {s.hardware.hingesPerDoor !== null && <NumField label={t('quote.settings.hinges')} unit={t('quote.settings.perDoor', { cur })} width={56}
                value={s.hardware.hingesPerDoor} onChange={(v) => save({ hardware: { ...s.hardware, hingesPerDoor: v ?? 0 } })} />}
            </Frow>
            <Frow label={t('quote.settings.handles')}>
              <Seg label={t('quote.settings.handles')} value={s.hardware.handlePerFront === null ? 'reuse' : 'budget'}
                onChange={(m) => save({ hardware: { ...s.hardware, handlePerFront: m === 'reuse' ? null : 0 } })}
                options={[{ id: 'reuse', label: t('quote.settings.reuseHandles') }, { id: 'budget', label: t('quote.settings.handleBudget') }]} />
              {s.hardware.handlePerFront !== null && <NumField label={t('quote.settings.handles')} unit={t('quote.settings.perFrontUnit', { cur })} width={56}
                value={s.hardware.handlePerFront} onChange={(v) => save({ hardware: { ...s.hardware, handlePerFront: v ?? 0 } })} />}
            </Frow>
            {/* T-130: optional (blank = not set); used by the price step's "side panels not in the pictures" line */}
            <Frow label={t('quote.settings.sidePanel')}>
              <NumField label={t('quote.settings.sidePanel')} unit={t('quote.settings.perSidePanel', { cur })} width={72}
                value={s.sidePanelPrice ?? null} onChange={(v) => save({ sidePanelPrice: v })} />
            </Frow>
          </div>

          <h3 className="section-h">{t('quote.settings.margins')}</h3>
          <div className="list-card">
            <Frow label={t('quote.settings.buffer')}><NumField label={t('quote.settings.buffer')} unit="%" width={56} value={s.bufferPct} onChange={(v) => save({ bufferPct: v ?? 0 })} /></Frow>
            <Frow label={t('quote.settings.profit')}><NumField label={t('quote.settings.profit')} unit="%" width={56} value={s.profitPct} onChange={(v) => save({ profitPct: v ?? 0 })} /></Frow>
            <Frow label={t('quote.settings.floor')}><NumField label={t('quote.settings.floor')} unit={cur} width={80} value={s.minProfit} onChange={(v) => save({ minProfit: v ?? 0 })} /></Frow>
            <Frow label={t('quote.settings.allowance')}><NumField label={t('quote.settings.allowance')} unit="%" width={56} value={s.allowancePct} onChange={(v) => save({ allowancePct: v ?? 0 })} /></Frow>
            <Frow label={t('quote.settings.rounding')}><span className="chip"><CurText text={t('quote.settings.roundFixed', { n: f.whole(s.roundTo, s.currency) })} /></span></Frow>
          </div>

          <h3 className="section-h">{t(localeFor(country).tax.kind === 'sales' ? 'quote.settings.taxPaySales' : 'quote.settings.taxPay')}</h3>
          <div className="list-card">
            <Frow label={t('quote.settings.taxName')}>
              <input className="input narrow" aria-label={t('quote.settings.taxLabel')} value={s.tax.label} onChange={(e) => save({ tax: { ...s.tax, label: e.target.value } })} />
              <TaxRateField field={TAX_FIELD.settings} label={t('quote.settings.taxRate')} value={s.tax.ratePct} onChange={(v) => save({ tax: { ...s.tax, ratePct: v } })} />
              {/* T-019 r5: a blank box = not set; the same soft note as the quote screens (warns only) */}
              <SetTaxRateNote d={taxDisplay(s.tax, country)} tax={s.tax.label} />
            </Frow>
            <Frow label={t('quote.settings.taxMode')}>
              <Seg<TaxMode> label={t('quote.settings.taxMode')} value={s.tax.mode} onChange={(m) => save({ tax: { ...s.tax, mode: m } })}
                options={[{ id: 'add', label: t('quote.settings.taxAdd') }, { id: 'included', label: t('quote.settings.taxIncluded') }, { id: 'none', label: t('quote.settings.taxNone') }]} />
            </Frow>
            <Frow label={t('quote.settings.payments')} top>
              <div className="vstack" style={{ gap: 8, width: '100%' }}>
                {s.payments.map((m, i) => (
                  <div key={i} className="ms">
                    <input className="input" aria-label={t('quote.settings.paymentName', { n: i + 1 })} value={m.label}
                      onChange={(e) => save({ payments: s.payments.map((x, j) => (j === i ? { ...x, label: e.target.value } : x)) })} />
                    <NumField label={t('quote.settings.paymentPct', { n: i + 1 })} unit="%" width={48} value={m.pct}
                      onChange={(v) => save({ payments: s.payments.map((x, j) => (j === i ? { ...x, pct: v ?? 0 } : x)) })} />
                    <button type="button" className="btn btn-outline" aria-label={t('quote.settings.remove')} disabled={s.payments.length <= MIN_PAYMENTS}
                      onClick={() => save({ payments: s.payments.filter((_, j) => j !== i) })}><X size={18} /></button>
                  </div>
                ))}
                <div className="hstack">
                  <button type="button" className="btn" disabled={s.payments.length >= MAX_PAYMENTS}
                    onClick={() => save({ payments: [...s.payments, { label: '', pct: 0 }] })}><Plus size={18} />{t('quote.settings.addPayment')}</button>
                  <span className="spacer" />
                  <span className={`chip ${total === 100 ? 'chip-ok' : 'chip-warn'}`}>{t('quote.settings.total', { n: total })}</span>
                </div>
              </div>
            </Frow>
            <Frow label={t('quote.settings.exclusions')} top>
              <div className="vstack" style={{ gap: 8, width: '100%' }}>
                {s.exclusions.map((x, i) => (
                  <div key={i} className="ms ms2">
                    <input className="input" aria-label={t('quote.settings.exclusionName', { n: i + 1 })} value={x}
                      onChange={(e) => save({ exclusions: s.exclusions.map((y, j) => (j === i ? e.target.value : y)) })} />
                    <button type="button" className="btn btn-outline" aria-label={t('quote.settings.remove')}
                      onClick={() => save({ exclusions: s.exclusions.filter((_, j) => j !== i) })}><X size={18} /></button>
                  </div>
                ))}
                <div><button type="button" className="btn" onClick={() => save({ exclusions: [...s.exclusions, ''] })}><Plus size={18} />{t('quote.settings.add')}</button></div>
              </div>
            </Frow>
            <Frow label={t('quote.settings.gate')}>
              <Seg<GateMode> label={t('quote.settings.gate')} value={s.gate} onChange={(g) => { if (g !== s.gate) setGateTo(g); }}
                options={[{ id: 'pin', label: t('quote.settings.gatePin') }, { id: 'confirm', label: t('quote.settings.gateConfirm') }]} />
              {s.gate === 'pin' && <button type="button" className="btn btn-outline" onClick={() => setNewPin(true)}>{t('quote.settings.newPin')}</button>}
            </Frow>
          </div>

          {/* T-030 (app-CLAUDE §6): delete the account and all its data, two steps (this button, then the confirm) */}
          <h3 className="section-h">{t('account.title')}</h3>
          <div className="list-card"><DeleteAccount /></div>
        </div>
      </div></>}
      {newPin && <NewPin onDone={() => setNewPin(false)} />}
      {gateTo && <Gate mode="pin" onCancel={() => setGateTo(null)} onOpen={() => { save({ gate: gateTo }); setGateTo(null); }} />}
    </div>
  );
}

/** A new code: the old one first (if there is one), then the new one twice. */
function NewPin({ onDone }: { onDone: () => void }) {
  const [stage, setStage] = useState<'old' | 'new' | null>(null);
  // no code: nothing to change here (a first code is only set after the email login, CodeSetup)
  useEffect(() => { void quoteBackend.hasPin().then((h) => (h ? setStage('old') : onDone()), onDone); }, []);
  if (!stage) return null;
  // the old code stays until the new one is set twice: cancelling half-way keeps the old code
  if (stage === 'old') return <Gate mode="pin" onCancel={onDone} onOpen={() => setStage('new')} />;
  return <Gate key="new" mode="pin" fresh onCancel={onDone} onOpen={onDone} />;
}

function Frow({ label, top, children }: { label: string; top?: boolean; children: ReactNode }) {
  return (
    <div className="frow" style={top ? { alignItems: 'start' } : undefined}>
      <span className="t">{label}</span>
      <div className="ctl">{children}</div>
    </div>
  );
}
