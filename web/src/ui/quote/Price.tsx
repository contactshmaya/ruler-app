// The protected price screen (carpenter only, behind the gate): detailed calculation or one price (D-91), extras,
// discount, the job's own overrides and the ledger with warnings (D-114). Short neutral labels only (D-131, §11.3-7).
// The per-job switch to the simple quote lives here (§11.3-3); the customer never sees the word "calculated".
import { useMemo, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { AlertTriangle, ChevronLeft, CircleCheck, Plus, RotateCcw, Ruler, Trash2, PenLine } from 'lucide-react';
import { go } from '../../adapters/nav';
import { paintedNotPricedCount, sidePanelLine, WORKTOP_NAMES_MAX, worktopTrimmedFronts, type CoverQuote, type ExtraLine, type PricingSettings } from '../../core/pricing';
import {
  calcQuote, frontLabels, oneNumberCheck, quoteCountry, quoteCurrency, quoteUnits, suggestedDays, taxDisplay, tileCheck, type JobFront, type JobQuote, type PhotoMap, type QuoteSettings,
} from '../../core/quoteFlow';
import { ActionBar, beforeTaxText, countText, ErrorList, labelText, NumField, Seg, SetTaxRateNote, TaxNotIncludedRow, taxRowText, useFmt, useSizes } from './common';
import { lockPrice } from './lock';

type Mode = 'detailed' | 'oneNumber' | 'simple';

export default function Price({ job, s, q, fronts, covers = [], maps, trimmed = {}, update }:
  { job: string; s: QuoteSettings; q: JobQuote; fronts: JobFront[]; covers?: CoverQuote[]; maps: PhotoMap[];
    trimmed?: Readonly<Record<string, readonly string[] | null | undefined>>; update: (f: (q: JobQuote) => JobQuote) => Promise<void> }) {
  const { t, i18n } = useTranslation();
  const qc = quoteCountry(q);   // T-019: the quote's own locale
  const units = quoteUnits(q);  // T-020: sizes in inches and the area in sq ft on a US quote (rates stored per m²)
  const sz = useSizes(units);
  const inch = (mm: number) => `\u2066${sz.size(mm, i18n.language)}\u2069`;
  const f = useFmt(qc);
  const cur = quoteCurrency(q);   // T-018: the currency the quote was made in, not the account's current one
  const mode: Mode = q.calc.mode === 'oneNumber' ? 'oneNumber' : 'detailed';
  const ps: PricingSettings = { ...s, ...(q.calc.override ?? {}), areaUnit: s.areaUnit };   // T-020: the area in the quote's unit
  const detailed = useMemo(() => calcQuote(s, fronts, { ...q, calc: { ...q.calc, mode: 'detailed' } }, covers), [s, fronts, q, covers]);
  const r = useMemo(() => calcQuote(s, fronts, q, covers), [s, fronts, q, covers]);
  const one = mode === 'oneNumber' ? oneNumberCheck(r, detailed, ps.minProfit) : null;
  const ov = q.calc.override ?? {};
  const setCalc = (c: Partial<JobQuote['calc']>) => void update((x) => ({ ...x, calc: { ...x.calc, ...c } }));
  const setOv = (o: Partial<PricingSettings>) => setCalc({ override: { ...ov, ...o } });
  const extras = q.calc.extras ?? [];
  const setExtras = (xs: ExtraLine[]) => setCalc({ extras: xs });
  const side = sidePanelLine(ps, q.calc);   // T-130: side panels not in the pictures (count × price per side panel)

  const quoted = fronts.filter((x) => x.cls === 'quoted');
  const notPriced = paintedNotPricedCount(fronts);
  const trimmedFs = worktopTrimmedFronts(fronts, trimmed);   // T-145
  const trimmedN = trimmedFs.length;
  // r2: 1-3 fronts are named as the map shows them (kitchen number, else the id), isolated so a Hebrew line keeps their order
  const trimmedText = trimmedN > WORKTOP_NAMES_MAX ? t('quote.worktopTrimmed', { n: trimmedN, count: trimmedN })
    : t('quote.worktopTrimmedNamed', { n: trimmedN, count: trimmedN,
      names: `\u2066${trimmedFs.map((x) => labelText(t, x.label, x.id)).join(', ')}\u2069`, interpolation: { escapeValue: false } });
  const n = (k: string) => quoted.filter((x) => x.kind === k).length;
  const others = quoted.length - n('door') - n('drawer') - n('plinth');   // T-137 c: plinths are named in the line above
  const material = ps.materials.find((m) => m.id === ps.activeMaterial);
  const unit = t(`quote.unit.${ps.areaUnit}`);
  const tax = ps.tax.label;
  const td = taxDisplay(ps.tax, qc);   // T-019: "Subtotal" (US) and the soft set-your-rate note, one place in core

  function switchMode(m: Mode) {
    if (m === 'simple') { void update((x) => ({ ...x, kind: 'simple' })); return; }
    setCalc({ mode: m });
  }

  const ledger = r.ok ? r.internal : null;
  const cust = r.ok ? r.customer : null;
  return (
    <>
      <div className="private-band no-select">
        <b>{t('quote.price.band')}</b>
        <span className="spacer" />
        <Seg dark label={t('quote.price.form')} value={mode} onChange={switchMode}
          options={[{ id: 'detailed', label: t('quote.price.detailed') }, { id: 'oneNumber', label: t('quote.price.one') },
            { id: 'simple', label: t('quote.price.simple') }]} />
      </div>
      <div className="content">
        <div className="qgrid">
          <div className="vstack" style={{ gap: 'var(--s-4)' }}>
            {!r.ok && <ErrorList codes={r.errors} />}
            {mode === 'oneNumber' && (
              <section className="card vstack">
                <h2>{t('quote.price.oneTitle')}</h2>
                <span className="muted">{t('quote.price.yourPrice')}</span>
                <div className="hstack">
                  <span className="bigin"><span className="u">{f.sign(cur)}</span>
                    <BigNum value={q.calc.oneNumber ?? null} label={t('quote.price.yourPrice')} onChange={(v) => setCalc({ oneNumber: v ?? undefined })} /></span>
                  <span className="chip">{td.subtotal ? t('quote.price.subtotal') : t('quote.price.beforeTax', { tax })}</span>
                  <SetTaxRateNote d={td} tax={tax} />
                </div>
              </section>
            )}
            {mode === 'oneNumber' && one && (
              <section className="card vstack">
                <h2>{t('quote.price.checkTitle')}</h2>
                <div className="chk">
                  <span className="muted">{t('quote.price.baseBuffer')}</span><span className="num">{f.whole(one.cost, cur)}</span>
                  <span className="muted">{t('quote.price.extrasAsIs')}</span><span className="num">{f.whole(one.extras, cur)}</span>
                  <span className="muted">{t('quote.price.profitFrom')}</span><span className="num">{f.whole(one.profit, cur)}</span>
                  <span className="muted">{t('quote.price.floor')}</span><span className="num">{f.whole(one.floor, cur)}</span>
                  {one.detailedBeforeTax !== null && <><span className="muted">{t('quote.price.detailedRow')}</span><span className="num">{f.whole(one.detailedBeforeTax, cur)}</span></>}
                </div>
                {one.state === 'ok' && <div className="banner banner-ok"><CircleCheck size={20} /><div className="banner-text"><b>{t('quote.price.ok')}</b></div></div>}
                {one.state === 'belowFloor' && <div className="banner banner-warn" role="status"><AlertTriangle size={20} /><div className="banner-text">
                  <b>{t('quote.price.belowFloor')}</b> {t('quote.price.belowFloorText', { p: f.whole(one.profit, cur), f: f.whole(one.floor, cur) })}</div></div>}
                {one.state === 'belowCost' && <div className="banner banner-err" role="status"><AlertTriangle size={20} /><div className="banner-text">
                  <b>{t('quote.price.belowCost')}</b> {t('quote.price.belowCostText', { n: f.whole(q.calc.oneNumber ?? 0, cur), c: f.whole(one.costAndExtras, cur) })}</div></div>}
              </section>
            )}

            <section className="card vstack">
              <div className="hstack"><h2>{t('quote.price.areaMat')}</h2><span className="spacer" /><span className="chip chip-est">{t('quote.estPhotos')}</span></div>
              <div className="hstack" role="radiogroup" aria-label={t('quote.price.material')}>
                {s.materials.filter((m) => m.name.trim()).map((m) => (
                  <button key={m.id} type="button" role="radio" aria-checked={m.id === ps.activeMaterial}
                    className={`chip chip-tap${m.id === ps.activeMaterial ? ' on' : ''}`} onClick={() => setOv({ activeMaterial: m.id })}>
                    {m.name} · <span className="num">{f.rate(m.ratePerArea, ps.areaUnit, cur)}</span></button>
                ))}
              </div>
              {/* T-131 part 1 (CTO 12-27): a reminder for the carpenter only - not a price line, not in the total, not on the
                  customer's estimate (until part 2 links fronts across photos) */}
              {notPriced > 0 && (
                <div className="banner banner-info" role="note" data-painted-not-priced={notPriced}><AlertTriangle size={20} />
                  <div className="banner-text">{t('quote.paintedNotPriced', { n: notPriced, count: notPriced })}</div></div>
              )}
              {/* T-145: the same kind of reminder, carpenter only, when the newest preview trimmed priced fronts under the
                  worktop (their top line on the map, and so the quoted size, is still too high); not on the customer's copy */}
              {trimmedN > 0 && (
                <div className="banner banner-info" role="note" data-worktop-trimmed={trimmedN}><AlertTriangle size={20} />
                  <div className="banner-text">{trimmedText}</div></div>
              )}
              <div className="list" data-quote-list="">
                <div className="li static"><span className="kind k-door">{t('quote.kindShort.door')}</span>
                  <div className="vstack" style={{ gap: 0 }}><span className="t">{countText(t, 'quote.price.inQuote', quoted.length, n('plinth'))}</span>
                    <span className="s">{t('quote.price.detail', { doors: n('door'), drawers: n('drawer'), other: others })}</span></div>
                  <span className="spacer" />{/* T-044: «≈ n unit» runs in the page direction (as Scale / Measure), so ≈ comes first in Hebrew too */}
                  {ledger && <span className="estv wh" dir={i18n.dir()} data-price-area="">≈ {f.area(ledger.area)} {unit}</span>}</div>
                <div className="li static"><span className="kind k-other">{t('quote.kindShort.other')}</span>
                  <span className="t">{t('quote.price.notReplaced', { n: fronts.filter((x) => x.cls === 'notReplaced').length })}</span></div>
                {maps.map((pm) => {
                  const sc = q.scales[pm.photo];
                  const lab = sc ? labelText(t, frontLabels(pm.map, pm.codes, pm.gids).get(sc.frontId), sc.frontId) : '';
                  const tc = sc ? tileCheck(pm.map, sc) : null;
                  return (
                    <button key={pm.photo} type="button" className="li" onClick={() => go({ name: 'quote', job, step: 'scale' })}>
                      <Ruler size={20} />
                      <div className="vstack" style={{ gap: 0 }}>
                        {/* r3 (owner-eye): "W1 = 23 5/8″" is one left-to-right run, the same way round as IL's "W1 = 600 מ״מ" */}
                        <span className="t">{sc ? (units === 'in' ? t('quote.price.scaleRowIn', { eq: `\u2066${lab} = ${sz.size(sc.widthMm, i18n.language)}\u2069` })
                          : t('quote.price.scaleRow', { label: lab, mm: f.mm(sc.widthMm) })) : t('quote.price.noScale')}</span>
                        {tc && <span className="s">{units === 'in' ? t('quote.price.tilesRowIn', { size: inch(tc.byTile) }) : t('quote.price.tilesRow', { mm: f.mm(tc.byTile) })}</span>}
                      </div>
                      <span className="spacer" />
                      {tc && !tc.agree && <span className="chip chip-warn">{t('quote.price.check')}</span>}
                      <ChevronLeft size={18} className="ltr-flip" />
                    </button>
                  );
                })}
              </div>
            </section>

            <section className="card vstack">
              <div className="hstack"><h2>{t('quote.price.thisJob')}</h2><span className="spacer" />
                <button type="button" className="btn btn-outline" disabled={!Object.keys(ov).length} onClick={() => setCalc({ override: {} })}>
                  <RotateCcw size={18} />{t('quote.price.reset')}</button></div>
              <div className="ov">
                {ps.install.mode === 'daily' && (
                  <Ov label={t('quote.price.installDays')} changed={ov.install !== undefined}
                    help={t('quote.price.suggested', { n: suggestedDays({ ...ps, install: { ...ps.install, days: undefined } }, quoted.length) ?? 0 })}>
                    <NumField label={t('quote.price.installDays')} unit={t('quote.price.days')} width={56} step="int"
                      value={ps.install.days ?? null} onChange={(v) => setOv({ install: { ...ps.install, days: v ?? undefined } as PricingSettings['install'] })} />
                  </Ov>
                )}
                <Ov label={t('quote.settings.delivery')} changed={ov.delivery !== undefined}>
                  {ps.delivery.mode === 'flat'
                    ? <NumField label={t('quote.settings.delivery')} unit={f.sign(cur)} width={72} value={ps.delivery.amount} onChange={(v) => setOv({ delivery: { mode: 'flat', amount: v ?? 0 } })} />
                    : <NumField label={t('quote.settings.delivery')} unit="%" width={56} value={ps.delivery.pct} onChange={(v) => setOv({ delivery: { mode: 'percentOfMaterial', pct: v ?? 0 } })} />}
                </Ov>
                <Ov label={t('quote.settings.buffer')} changed={ov.bufferPct !== undefined}>
                  <NumField label={t('quote.settings.buffer')} unit="%" width={56} value={ps.bufferPct} onChange={(v) => setOv({ bufferPct: v ?? 0 })} /></Ov>
                <Ov label={t('quote.settings.profit')} changed={ov.profitPct !== undefined}>
                  <NumField label={t('quote.settings.profit')} unit="%" width={56} value={ps.profitPct} onChange={(v) => setOv({ profitPct: v ?? 0 })} /></Ov>
                <Ov label={t('quote.price.floor')} changed={ov.minProfit !== undefined}>
                  <NumField label={t('quote.price.floor')} unit={f.sign(cur)} width={72} value={ps.minProfit} onChange={(v) => setOv({ minProfit: v ?? 0 })} /></Ov>
                <Ov label={t('quote.price.allowance')} changed={ov.allowancePct !== undefined}>
                  <NumField label={t('quote.price.allowance')} unit="%" width={56} value={ps.allowancePct} onChange={(v) => setOv({ allowancePct: v ?? 0 })} /></Ov>
              </div>
            </section>

            {/* T-130: a ready line for the side panels the straight-on photos do not show (price from the settings,
                changeable for this job); it reaches the quote only when the count is above 0 */}
            <section className="card vstack" data-side-panels="">
              <h2>{t('quote.price.side.title')}</h2>
              <p className="muted side-hint" style={{ margin: 0 }}>{t('quote.price.side.hint')}</p>
              <div className="ov">
                <Ov label={t('quote.price.side.count')} changed={false}>
                  <NumField label={t('quote.price.side.count')} width={56} step="int" value={side.count}
                    onChange={(v) => setCalc({ sidePanels: v ?? 0 })} /></Ov>
                <Ov label={t('quote.price.side.each')} changed={ov.sidePanelPrice !== undefined}>
                  <NumField label={t('quote.price.side.each')} unit={f.sign(cur)} width={80} value={ps.sidePanelPrice ?? null}
                    onChange={(v) => setOv({ sidePanelPrice: v })} /></Ov>
                {side.count > 0 && <div className="field"><span>{t('quote.price.amount')}</span>
                  <span className="num side-amount" data-side-amount="">{f.money(side.amount, cur)}</span></div>}
              </div>
            </section>

            {/* T-149 (D-295): wall-cabinet underside covers – a panel by area (width × the measured depth, in the
                material line); no depth = no price (CTO call 1: never a block); lighting / cornice = an amount as typed */}
            {ledger && ledger.undersides.covers.length > 0 && (
              <section className="card vstack" data-underside-covers="">
                <h2>{t('underside.cover')}</h2>
                {ledger.undersides.covers.map((c) => (
                  <div key={c.key} className="field" data-underside-line={c.key}>
                    <span>{t('underside.quote.line', { id: c.label ?? '' })}</span>
                    {c.amount !== null
                      ? <span className="num">{f.area(c.area)} {unit} · {f.money(c.amount, cur)}</span>
                      : <span className="muted" data-underside-noprice="">{t('underside.quote.noPrice')}</span>}
                  </div>
                ))}
                {ledger.undersides.extras.map((x) => (
                  <div key={`x:${x.key}`} className="field" data-underside-extra={x.key}>
                    <span>{t('underside.quote.extra', { id: x.label ?? '' })}</span>
                    <NumField label={t('underside.quote.extraAmount')} unit={f.sign(cur)} width={80} value={x.amount}
                      onChange={(v) => { const m = { ...(q.calc.undersideExtra ?? {}) }; if (v == null) delete m[x.key]; else m[x.key] = v; setCalc({ undersideExtra: m }); }} />
                    {x.amount === null && <span className="muted">{t('underside.quote.extraNoPrice')}</span>}
                  </div>
                ))}
                {ledger.undersides.noDepth > 0 && <div className="banner banner-warn" role="status" data-underside-warn=""><AlertTriangle size={20} />
                  <div className="banner-text">{t('underside.quote.sendWarn', { count: ledger.undersides.noDepth })}</div></div>}
              </section>
            )}

            <section className="card vstack">
              <h2>{t('quote.price.extras')}</h2>
              {extras.map((x, i) => (
                <div key={i} className="xrow">
                  <input className="input" aria-label={t('quote.price.desc')} value={x.label}
                    onChange={(e) => setExtras(extras.map((y, j) => (j === i ? { ...y, label: e.target.value } : y)))} />
                  <NumField label={t('quote.price.amount')} unit={f.sign(cur)} width={80} value={x.amount}
                    onChange={(v) => setExtras(extras.map((y, j) => (j === i ? { ...y, amount: v ?? 0 } : y)))} />
                  <button type="button" className="btn btn-outline" aria-label={t('quote.price.removeLine')}
                    onClick={() => setExtras(extras.filter((_, j) => j !== i))}><Trash2 size={18} /></button>
                </div>
              ))}
              <div className="hstack"><button type="button" className="btn" onClick={() => setExtras([...extras, { label: '', amount: 0 }])}>
                <Plus size={18} />{t('quote.price.addExtra')}</button></div>
            </section>

            {mode === 'detailed' && (
              <section className="card vstack">
                <h2>{t('quote.price.discountPay')}</h2>
                <div className="hstack">
                  <Seg label={t('quote.price.discount')} value={q.calc.discount?.kind ?? 'amount'}
                    onChange={(k) => setCalc({ discount: { kind: k, value: q.calc.discount?.value ?? 0 } })}
                    options={[{ id: 'amount', label: f.sign(cur) }, { id: 'percent', label: '%' }]} />
                  <NumField label={t('quote.price.discount')} unit={q.calc.discount?.kind === 'percent' ? '%' : f.sign(cur)} width={72}
                    value={q.calc.discount?.value ?? null} onChange={(v) => setCalc({ discount: v ? { kind: q.calc.discount?.kind ?? 'amount', value: v } : null })} />
                  <span className="muted">{t('quote.price.onPackage')}</span>
                </div>
                <div className="hstack">{ps.payments.map((m, i) => <span key={i} className="chip">{m.label} <span className="num">{m.pct}%</span></span>)}</div>
              </section>
            )}
          </div>

          <aside className="card vstack sticky" aria-label={mode === 'oneNumber' ? t('quote.price.inEstimate') : t('quote.price.calc')}>
            {mode === 'detailed' && ledger && cust && (
              <>
                <h2>{t('quote.price.calc')}</h2>
                <table className="ledger"><tbody>
                  <Row k={t('quote.price.l.material')} why={material ? t('quote.price.l.materialWhy', { area: f.area(ledger.area), unit, rate: f.rate(material.ratePerArea, ps.areaUnit, cur) }) : undefined} v={f.money(ledger.material.byArea)} />
                  {ledger.material.feeFronts > 0 && <Row k={t('quote.price.l.fee')} why={t('quote.price.l.feeWhy', { n: ledger.material.feeFronts, fee: f.whole(ps.perFrontFee ?? 0, cur) })} v={f.money(ledger.material.fees)} />}
                  <Row k={t('quote.price.l.hardware')} why={t('quote.price.l.hardwareWhy', { d: ledger.fronts.doors, h: f.whole(ps.hardware.hingesPerDoor ?? 0, cur), f: ledger.fronts.doors + ledger.fronts.drawers, p: f.whole(ps.hardware.handlePerFront ?? 0, cur) })} v={f.money(ledger.hardware)} />
                  <Row k={t('quote.price.l.delivery')} why={ps.delivery.mode === 'percentOfMaterial' ? t('quote.price.l.deliveryWhy', { pct: ps.delivery.pct }) : undefined} v={f.money(ledger.delivery)} />
                  <Row k={t('quote.price.l.install')} why={ledger.installDays !== null && ps.install.mode === 'daily' ? t('quote.price.l.installWhy', { d: ledger.installDays, rate: f.whole(ps.install.dayRate, cur) }) : undefined} v={f.money(ledger.install)} />
                  <Row cls="sub" k={t('quote.price.l.base')} v={f.money(ledger.base)} />
                  <Row k={t('quote.price.l.buffer', { pct: ps.bufferPct })} v={f.money(ledger.buffer)} />
                  <Row k={t('quote.price.l.profit')} why={(ledger.floorApplied ? t('quote.price.l.profitFloor', { pct: ps.profitPct, v: f.money(ledger.profitByPct) }) : t('quote.price.l.profitWhy', { pct: ps.profitPct, v: f.money(ledger.profitByPct) }))} v={f.money(ledger.profit - ledger.rounding)} />
                  <Row cls="pkg" k={t('quote.price.l.package')} why={ps.roundTo > 0 ? t('quote.price.l.packageWhy', { raw: f.money(ledger.package - ledger.rounding), unit: f.whole(ps.roundTo, cur) }) : undefined} v={f.money(ledger.package)} />
                  {ledger.discount > 0 && <Row k={q.calc.discount?.kind === 'percent' ? t('quote.price.l.discountPct', { pct: q.calc.discount.value }) : t('quote.price.l.discount')} v={f.money(-ledger.discount)} />}
                  {ledger.sidePanels.count > 0 && <Row k={t('quote.price.side.title')} why={t('quote.price.side.why', { n: ledger.sidePanels.count, each: f.money(ledger.sidePanels.each, cur) })} v={f.money(ledger.sidePanels.amount)} />}
                  {ledger.undersides.extraAmount > 0 && <Row k={t('underside.extra')} v={f.money(ledger.undersides.extraAmount)} />}
                  {extras.length > 0 && <Row k={t('quote.price.l.extras', { n: extras.length })} v={f.money(ledger.extras)} />}
                  <Row cls="sub" k={beforeTaxText(t, td, tax)} v={f.money(cust.beforeTax)} />
                  {cust.tax.mode !== 'none' && <Row k={taxRowText(t, cust.tax, tax)} v={f.money(cust.tax.amount)} />}
                  <Row cls="sub" k={t('quote.price.l.total')} v={f.money(cust.total, cur)} />
                </tbody></table>
                <SetTaxRateNote d={td} tax={tax} />
                {ledger.warnings.includes('belowMinProfit') && <div className="banner banner-warn" role="status"><AlertTriangle size={20} /><div className="banner-text">
                  <b>{t('quote.price.belowFloor')}</b> {t('quote.price.belowFloorText', { p: f.whole(ledger.profitAfterDiscount, cur), f: f.whole(ps.minProfit, cur) })}</div></div>}
                {ledger.warnings.includes('belowCost') && <div className="banner banner-err" role="status"><AlertTriangle size={20} /><div className="banner-text"><b>{t('quote.price.belowCost')}</b></div></div>}
                {ledger.warnings.includes('discountOverPackage') && <div className="banner banner-warn" role="status"><AlertTriangle size={20} /><div className="banner-text"><b>{t('quote.price.overPackage')}</b></div></div>}
              </>
            )}
            {mode === 'oneNumber' && cust && (
              <>
                <h2>{t('quote.price.inEstimate')}</h2>
                <table className="ledger"><tbody>
                  <Row k={t('quote.estimate.oneLine')} v={f.money(cust.beforeTax)} />
                  {/* T-019 r6 (Vera #2): the preview shows exactly the customer's rows (core taxDisplay, as the estimate) */}
                  {taxDisplay(cust.tax, qc).customerSubtotal && <Row cls="sub" k={beforeTaxText(t, taxDisplay(cust.tax, qc), tax)} v={f.money(cust.beforeTax)} />}
                  {taxDisplay(cust.tax, qc).customerRow && <Row k={taxRowText(t, cust.tax, tax)} v={f.money(cust.tax.amount)} />}
                  <Row cls="sub" k={t('quote.simple.total')} v={f.money(cust.total, cur)} />
                  <TaxNotIncludedRow d={taxDisplay(cust.tax, qc)} tax={tax} />
                  {cust.payments.map((p, i) => <Row key={i} k={`${p.label} ${p.pct}%`} v={f.money(p.amount)} />)}
                </tbody></table>
              </>
            )}
          </aside>
        </div>
      </div>
      <ActionBar>
        <button type="button" aria-label={t('quote.flow.scale')} className="btn btn-outline btn-lg" onClick={() => go({ name: 'quote', job, step: 'scale' })}>
          <Ruler size={20} /><span className="hide-phone">{t('quote.flow.scale')}</span></button>
        <span className="spacer" />
        {/* T-149 CTO call 1: covers with no depth never block; the send step itself says how many are not in the price */}
        {ledger && ledger.undersides.noDepth > 0 && <span className="muted" role="status" data-underside-send-warn="">
          <AlertTriangle size={18} /> {t('underside.quote.sendWarn', { count: ledger.undersides.noDepth })}</span>}
        <button type="button" className="btn btn-primary btn-lg" disabled={!r.ok}
          onClick={() => { lockPrice(); go({ name: 'quote', job, step: 'estimate' }); }}><PenLine size={20} />{t('quote.price.showCustomer')}</button>
      </ActionBar>
    </>
  );
}

function Ov({ label, changed, help, children }: { label: string; changed: boolean; help?: string; children: ReactNode }) {
  const { t } = useTranslation();
  return (
    <div className="field">
      <span>{label}{changed && <span className="changed"> · {t('quote.price.changed')}</span>}</span>
      {children}
      {help && <span className="help">{help}</span>}
    </div>
  );
}

export function Row({ k, v, why, cls }: { k: string; v: string; why?: string; cls?: string }) {
  return <tr className={cls}><td>{k}{why && <span className="why">{why}</span>}</td><td className="v"><span className="num">{v}</span></td></tr>;
}

function BigNum({ value, onChange, label }: { value: number | null; onChange: (v: number | null) => void; label: string }) {
  return (
    <input aria-label={label} inputMode="decimal" value={value ?? ''}
      onChange={(e) => { const v = e.target.value.replace(/[^\d.]/g, ''); onChange(v === '' ? null : Number(v)); }} />
  );
}
