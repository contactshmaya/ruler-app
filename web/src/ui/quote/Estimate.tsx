// @NATIVE_MIGRATION photo: Pointer Events + getBoundingClientRect on the signature pad; native: react-native-gesture-handler Pan + react-native-svg.
// The customer's page (estimate or simple quote + signature). Customer-safe (D-131): one rolled-up package price, the
// extras, discount, tax, schedule, exclusions; no margins, floor, allowance, how-to text or flow bar (§11.3-6).
// The terms block is a placeholder with no text until the owner and the lawyer decide the wording (§11.3-2).
import { useMemo, useRef, useState, type PointerEvent } from 'react';
import { flushSync } from 'react-dom';
import { useTranslation } from 'react-i18next';
import { useStore } from 'zustand';
import { ArrowLeft, CircleCheck, Eraser, FileSignature, LayoutTemplate, PenLine, Printer, Ruler } from 'lucide-react';
import { printPage } from '../../adapters/download';
import { go } from '../../adapters/nav';
import type { Pt } from '../../core/schema';
import type { CustomerView } from '../../core/pricing';
import {
  calcQuote, canSign, signMissing, type SignStep, dayInputText, dayOf, parseDayInput, paperMissing, paperSnapshot, paymentsTaxNote, signedDay, signMethod, type PaperStep, exclusionsOf, quoteCountry, quoteCurrency, quotedArea, quoteUnits, signSnapshot, simpleQuote, strokesPath, taxDisplay,
  type JobFront, type JobQuote, type PhotoMap, type QuoteKind, type QuoteSettings,
} from '../../core/quoteFlow';
import { mappedPhotos } from '../../core/photoPick';
import { shownPreviewJob } from '../../core/previews';
import type { LatestRender } from '../../core/cloud';
import { businessHeader } from '../../core/business';
import { BusinessLogo, useBusiness } from './Business';
import { client, shellStore } from '../shell/deps';
import { useEngineImage } from '../shell/parts';
import { ActionBar, beforeTaxText, quoteWord, taxRowText, TaxNotIncludedRow, useFmt } from './common';
import { localeFor } from '../../core/locale';
import { Row } from './Price';
import { Exclusions } from './Simple';

export default function Estimate({ job, title, s, q, kind, fronts, maps, photos, latest = {}, update }:
  { job: string; title: string; s: QuoteSettings; q: JobQuote; kind: QuoteKind; fronts: JobFront[]; maps: PhotoMap[]; photos: string[];
    latest?: Record<string, LatestRender | null | undefined>; update: (f: (q: JobQuote) => JobQuote) => Promise<void> }) {
  const { t, i18n } = useTranslation();
  const qc = quoteCountry(q);   // T-019: the quote's own locale – its dates and its printed paper
  const f = useFmt(qc);
  const cur = quoteCurrency(q);   // T-018: the currency the quote was made in, not the account's current one
  const calc = useMemo(() => (kind === 'calculated' ? calcQuote(s, fronts, q) : null), [kind, s, fronts, q]);
  const simple = useMemo(() => (kind === 'simple' ? simpleQuote(s, q.simple) : null), [kind, s, q.simple]);
  const view: CustomerView | null = calc ? (calc.ok ? calc.customer : null) : simple?.ok ? simple.view : null;
  const area = fronts.length ? quotedArea(fronts, s) : null;
  const ex = exclusionsOf(s, q);
  const [name, setName] = useState('');
  const [strokes, setStrokes] = useState<Pt[][]>([]);
  const [agreed, setAgreed] = useState(false);
  // T-116 (D-268 point 4): printing to sign by hand, then marking the quote signed on paper
  const [paperPrint, setPaperPrint] = useState(false);   // the next print is the sign-by-hand page
  const [paperOpen, setPaperOpen] = useState(false);
  // T-116 r2 (owner's eye 5): the day typed in the quote's country order (26/12/2026 · 12/26/2026), kept as typed
  const [paperText, setPaperText] = useState(() => dayInputText(dayOf(new Date()), qc));
  const paperDay = parseDayInput(paperText, qc) ?? '';
  const signed = q.signed ?? null;
  const biz = useBusiness();
  const head = businessHeader(biz.b, s.business);
  const missing = signMissing(name, strokes, agreed);
  const paperNeed = paperMissing(name, paperDay, new Date());
  const tax = view?.tax.label ?? s.tax.label;
  const payNote = view ? paymentsTaxNote(view.tax, qc) : null;
  const material = s.materials.find((m) => m.id === (q.calc.override?.activeMaterial ?? s.activeMaterial));

  // T-041 (D-210): every mapped photo, in job order, each as it is today next to its latest preview
  const shown = mappedPhotos(photos, (id) => maps.some((m) => m.photo === id));

  function sign() {
    if (!view || !canSign(name, strokes, agreed)) return;
    // T-020 (CTO 12-18): the signed copy keeps the quote's units and the unit of its area
    const snap = signSnapshot(kind, view, calc, area, name, strokes, new Date(), quoteUnits(q));
    void update((x) => ({ ...x, signed: snap }));
  }
  /** T-116: the print sheet with the sign-by-hand block (name, signature line, date) instead of the screen pad. */
  function printToSign() {
    flushSync(() => setPaperPrint(true));
    printPage(() => setPaperPrint(false));   // T-116 r2 (Vera 7): the paper mode ends with this print
  }
  function printEstimate() {
    flushSync(() => setPaperPrint(false));
    printPage();
  }
  /** T-116: the customer signed the printed page by hand: the same signed copy as on the screen, marked "paper". */
  function markPaper() {
    if (!view) return;
    const snap = paperSnapshot(kind, view, calc, area, name, paperDay, new Date(), quoteUnits(q));
    if (snap) void update((x) => ({ ...x, signed: snap }));
  }

  const back = () => go({ name: 'quote', job, step: 'price' });
  return (
    <>
      {/* the printed estimate (its PDF) on the quote's own paper: Letter for a US quote, A4 for an Israeli one (T-019) */}
      {/* T-116 r2 (owner's eye 1): page numbers in the footer of every printed page ("Page 1 of 2") */}
      <style>{`@page { size: ${localeFor(qc).paper === 'letter' ? 'letter' : 'A4'}; margin: 14mm 12mm 16mm; ${pageFooter(t('quote.estimate.pageOf', { n: PAGE_N, total: PAGE_T }), i18n.dir())} }`}</style>
      <div className="content">
        <div className="qgrid doc">
          <div className="vstack" style={{ gap: 'var(--s-4)' }}>
            <section className="card vstack">
              <div className="doc-h">
                {/* T-040 item 4: the business's logo (none stored: nothing shown) */}
                <BusinessLogo b={biz.b} className="doc-logo" />
                <div className="vstack" style={{ gap: 2, minWidth: 0 }}>
                  <h2>{kind === 'simple' ? t('quote.estimate.titleSimple') : t('quote.estimate.titleCalc')}</h2>
                  {/* owner-eye 12-17 (B2): each piece is isolated (a Hebrew job name in an English line no longer flips
                      the order around the dot) and the date stays whole; the name is isolated inside "For:" too */}
                  <span className="muted doc-sub">{[head.name, title && t('quote.estimate.for', { name: `\u2068${title}\u2069` }), f.day(signed ? signedDay(signed) : new Date())]
                    .filter(Boolean).map((x, i, xs) => <span key={i}><bdi style={i === xs.length - 1 ? { whiteSpace: 'nowrap' } : undefined}>{x}</bdi>{i < xs.length - 1 ? ' · ' : ''}</span>)}</span>
                </div>
                <span className="spacer" />
                <span className="chip chip-est">{t(quoteWord('quote.est', kind))}</span>
              </div>
              {/* T-040 item 4: the business's contact lines and business / VAT number, each piece isolated (RTL + numbers) */}
              {(head.contact.length > 0 || head.address || head.taxId) && (
                <div className="muted doc-biz" data-doc-biz>
                  {[...head.contact, head.address, head.taxId && t('quote.estimate.taxIdLine', { n: head.taxId })].filter(Boolean)
                    .map((x, i, xs) => <span key={i}><bdi>{x}</bdi>{i < xs.length - 1 ? ' · ' : ''}</span>)}
                </div>
              )}
              {view && (
                <>
                  <table className="ledger big"><tbody>
                    {view.lines.map((l, i) => l.kind === 'package'
                      ? (view.mode === 'oneNumber'
                        ? <Row key={i} k={t('quote.estimate.oneLine')} v={f.money(l.amount, cur)} />
                        : <Row key={i} cls="strong" k={t('quote.estimate.packageLine')} v={f.money(l.amount, cur)}
                          why={t('quote.estimate.packageWhy', { n: fronts.filter((x) => x.cls === 'quoted').length, material: material?.name ?? '' })} />)
                      : l.kind === 'extra' ? <Row key={i} k={l.label} v={f.money(l.amount, cur)} />
                      : <Row key={i} k={kind === 'calculated' && q.calc.discount?.kind === 'percent' ? t('quote.estimate.discountPct', { pct: q.calc.discount.value }) : t('quote.estimate.discount')} v={f.money(l.amount, cur)} />)}
                    {/* no tax row at an explicit 0 % or a rate not set (T-019 r5), and then no Subtotal either: one total (r6 F2; core taxDisplay) */}
                    {taxDisplay(view.tax, qc).customerSubtotal && <Row cls="sub" k={beforeTaxText(t, taxDisplay(view.tax, qc), tax)} v={f.money(view.beforeTax, cur)} />}
                    {taxDisplay(view.tax, qc).customerRow && <Row k={taxRowText(t, view.tax, tax)} v={f.money(view.tax.amount, cur)} />}
                    <Row cls="total-row" k={t(quoteWord('quote.estimate.total', kind))} v={f.money(view.total, cur)} />
                    <TaxNotIncludedRow d={taxDisplay(view.tax, qc)} tax={tax} />
                  </tbody></table>
                  {/* T-116 r2 (owner's eye 4): the schedule says whether its amounts include the tax (core paymentsTaxNote) */}
                  <h3>{t('quote.estimate.payments')}{payNote && <span className="pay-note" data-pay-note={payNote.note}> {payNoteText(t, payNote, tax)}</span>}</h3>
                  <table className="ledger big"><tbody>
                    {view.payments.map((p, i) => <Row key={i} k={`${p.label} · ${p.pct}%`} v={f.money(p.amount, cur)} />)}
                  </tbody></table>
                </>
              )}
            </section>

            <section className="card vstack">
              <h3>{t(quoteWord('quote.estimate.notIncluded', kind))}</h3>
              <Exclusions all={ex} on={ex} readOnly />
              <div className="banner banner-info"><Ruler size={20} /><div className="banner-text"><b>{t('quote.estimate.finalAfter')}</b></div></div>
              <div className="terms" data-terms="pending" />
            </section>
          </div>

          <aside className="vstack" style={{ gap: 'var(--s-4)' }}>
            {shown.map((id) => <PhotoPair key={id} photo={id} n={photos.indexOf(id) + 1} named={shown.length > 1} latest={latest[id]} />)}
            <button type="button" className="card elev-link no-print" onClick={() => go({ name: 'quote', job, step: 'elevation' })}>
              <LayoutTemplate size={40} /><b>{t('quote.estimate.elevation')}</b>
            </button>

            <section className="card vstack" aria-labelledby="sg" data-paper-print={!signed && paperPrint ? '' : undefined}>
              <h3 id="sg">{t('quote.estimate.sign')}</h3>
              {signed ? (
                <>
                  <div className="banner banner-ok" data-signed-method={signMethod(signed)}><CircleCheck size={20} /><div className="banner-text vstack" style={{ gap: 0 }}>
                    <b>{signMethod(signed) === 'paper' ? t('quote.estimate.signedPaper', { at: f.day(signedDay(signed)) }) : t('quote.estimate.signed', { at: f.date(signed.at) })}</b>
                    <bdi className="signer">{signed.name}</bdi></div></div>
                  {signMethod(signed) === 'screen' && <svg className="sig-done" viewBox="0 0 340 160" aria-label={t('quote.estimate.sigArea')}><path d={strokesPath(signed.strokes, 340, 160)} /></svg>}
                </>
              ) : (
                <>
                  <label className="field"><span>{t('quote.estimate.fullName')}</span>
                    <input className="input" value={name} onChange={(e) => setName(e.target.value)} autoComplete="name" /></label>
                  <SignaturePad strokes={strokes} onChange={setStrokes} label={t('quote.estimate.sigArea')} hint={t('quote.estimate.sigHint')} />
                  <div className="hstack"><button type="button" className="btn btn-outline" disabled={!strokes.length} onClick={() => setStrokes([])}>
                    <Eraser size={18} />{t('quote.estimate.clear')}</button></div>
                  <label className="check"><input type="checkbox" checked={agreed} onChange={(e) => setAgreed(e.target.checked)} />
                    <span>{kind === 'simple' ? t('quote.estimate.agreeSimple') : t('quote.estimate.agree')}</span></label>
                  <button type="button" className="btn btn-primary btn-lg btn-block no-print" disabled={!view || !canSign(name, strokes, agreed)} onClick={sign}
                    aria-describedby="sign-missing">
                    <PenLine size={20} />{t('quote.estimate.signBtn')}</button>
                  {/* T-040 item 7: the button stays shut until all three are done – say which are still missing */}
                  <p id="sign-missing" className="muted no-print" role="status" data-sign-missing={missing.join(' ')}>
                    {!view ? t('quote.estimate.noPrice')
                      : missing.length ? `${t('quote.estimate.missingTitle')} ${missing.map((m) => t(MISSING_KEY[m])).join(' · ')}` : null}
                  </p>
                  {/* T-116 (D-268 point 4): or by hand on the printed page; the carpenter then marks it signed on paper */}
                  <div className="paper-sign vstack no-print" data-paper-sign="">
                    <h4>{t('quote.estimate.paperOr')}</h4>
                    <button type="button" className="btn btn-outline btn-lg btn-block" onClick={printToSign}>
                      <Printer size={20} />{t('quote.estimate.paperBtn')}</button>
                    <p className="muted">{t('quote.estimate.paperHint')}</p>
                    {!paperOpen ? (
                      <button type="button" className="btn btn-outline btn-lg btn-block" onClick={() => setPaperOpen(true)}>
                        <FileSignature size={20} />{t('quote.estimate.paperMark')}</button>
                    ) : (
                      <div className="vstack paper-form" data-paper-form="">
                        <label className="field"><span>{t('quote.estimate.paperDay')}</span>
                          <input className="input" inputMode="numeric" dir="ltr" autoComplete="off" data-paper-day="" value={paperText}
                            placeholder={dayInputText(dayOf(new Date()), qc)} onChange={(e) => setPaperText(e.target.value)} /></label>
                        <div className="hstack" style={{ flexWrap: 'wrap' }}>
                          <button type="button" className="btn btn-primary btn-lg" disabled={!view || paperNeed.length > 0} onClick={markPaper}
                            aria-describedby="paper-missing"><CircleCheck size={20} />{t('quote.estimate.paperSave')}</button>
                          <button type="button" className="btn btn-outline btn-lg" onClick={() => setPaperOpen(false)}>{t('quote.estimate.paperCancel')}</button>
                        </div>
                        <p id="paper-missing" className="muted" role="status" data-paper-missing={paperNeed.join(' ')}>
                          {!view ? t('quote.estimate.noPrice')
                            : paperNeed.length ? `${t('quote.estimate.paperMissingTitle')} ${paperNeed.map((m) => t(PAPER_KEY[m])).join(' · ')}` : null}
                        </p>
                      </div>
                    )}
                  </div>
                  {/* the printed sign-by-hand block: shown only on the "Print to sign by hand" page (quote.css @media print) */}
                  <div className="paper-print" data-paper-lines="" aria-hidden="true">
                    {/* T-116 r2 (owner's eye 1): a loose signature page still says which estimate and which price */}
                    {view && <p className="paper-ref" data-paper-ref=""><b>{t(quoteWord('quote.estimate.paperRef', kind),
                      { job: `\u2068${title}\u2069`, date: `\u2068${f.day(new Date())}\u2069`, total: `\u2068${f.money(view.total, cur)}\u2069` })}</b></p>}
                    <p>{kind === 'simple' ? t('quote.estimate.agreeSimple') : t('quote.estimate.agree')}</p>
                    <div className="paper-line"><span>{t('quote.estimate.paperName')}</span><bdi className="paper-fill">{name.trim()}</bdi></div>
                    <div className="paper-line paper-sig"><span>{t('quote.estimate.paperSignature')}</span><span className="paper-fill" /></div>
                    {/* T-116 r2 (Vera 6): the date line stays empty – the customer writes the day they sign */}
                    <div className="paper-line" data-paper-date=""><span>{t('quote.estimate.paperDate')}</span><span className="paper-fill" /></div>
                  </div>
                </>
              )}
            </section>
          </aside>
        </div>
      </div>
      <ActionBar>
        <button type="button" className="btn btn-outline btn-lg" aria-label={t('quote.estimate.back')} onClick={back}><ArrowLeft size={20} className="rtl-flip" /></button>
        <span className="spacer" />
        {signed && <button type="button" className="btn btn-outline btn-lg" onClick={() => go({ name: 'quote', job, step: 'measure' })}><Ruler size={20} />{t('quote.flow.measure')}</button>}
        <button type="button" className="btn btn-lg" onClick={printEstimate}><Printer size={20} />{t('quote.estimate.pdf')}</button>
      </ActionBar>
    </>
  );
}

/** One mapped photo on the customer's page: as it is today and its latest preview (T-041). A photo whose preview was
 * not made shows "no preview yet" (never the photo itself labelled as a preview). T-041b: the latest preview is this
 * session's one or the engine's (`latest`, after a reload or from another device), whichever is newer. */
function PhotoPair({ photo, n, named, latest }: { photo: string; n: number; named: boolean; latest: LatestRender | null | undefined }) {
  const { t } = useTranslation();
  const pv = useStore(shellStore, (x) => x.previews[photo]);
  const today = useEngineImage(client.photoImagePath(photo));
  const shownJob = shownPreviewJob(pv, latest);
  const render = useEngineImage(shownJob ? client.jobImagePath(shownJob) : null);
  return (
    // T-116 r2 (owner's eye 2): a photo with no preview yet is left off the printed page (an empty box looks unfinished)
    <section className={`card pics${shownJob ? '' : ' no-print'}`} data-photo={photo} aria-label={named ? t('shell.photo', { n }) : undefined}>
      {named && <h3 className="pics-h">{t('shell.photo', { n })}</h3>}
      <figure>{today.url ? <img src={today.url} alt={t('quote.estimate.today')} draggable={false} /> : <div className="ph-empty" />}
        <figcaption>{t('quote.estimate.today')}</figcaption></figure>
      <figure>{render.url ? <img src={render.url} alt={t('quote.estimate.previewPic')} draggable={false} data-render="done" />
        : <div className="ph-empty ph-none" data-render="none">{t('quote.estimate.noPreview')}</div>}
        <figcaption>{t('quote.estimate.previewPic')} <span className="chip chip-est sm">{t('quote.estimate.notExact')}</span></figcaption></figure>
    </section>
  );
}

/** T-040 item 7: the text of each step still missing before the customer can approve. */
const MISSING_KEY: Record<SignStep, string> = {
  name: 'quote.estimate.missingName', signature: 'quote.estimate.missingSignature', agree: 'quote.estimate.missingAgree',
};
/** T-116 r2 (owner's eye 4): "(including VAT)" / "(before tax)" after the payment schedule's heading. */
function payNoteText(t: (k: string, o?: Record<string, unknown>) => string, n: NonNullable<ReturnType<typeof paymentsTaxNote>>, tax: string): string {
  const key = `quote.estimate.payments${n.note === 'incl' ? 'Incl' : 'Before'}${n.kind === 'sales' ? 'Tax' : 'Vat'}`;
  return t(key, { tax });
}
/** T-116 r2 (owner's eye 1): the printed footer "Page 1 of 2" as a CSS page-margin box. The message's two numbers are
 * marked by these stand-ins and become the print counters; the words are quoted CSS strings. */
const PAGE_N = '\u0001n\u0001', PAGE_T = '\u0001t\u0001';
export function pageFooter(text: string, dir: string): string {
  const q = (s: string) => `"${s.replace(/\\/g, '\\\\').replace(/"/g, '\\"').replace(/[\r\n]/g, ' ')}"`;
  const parts = text.split(/(\u0001[nt]\u0001)/).filter((p) => p !== '')
    .map((p) => (p === PAGE_N ? 'counter(page)' : p === PAGE_T ? 'counter(pages)' : q(p)));
  return `@bottom-center { content: ${parts.join(' ')}; font-size: 9pt; color: #57534e; direction: ${dir === 'rtl' ? 'rtl' : 'ltr'}; }`;
}
/** T-116: the text of each thing still missing before "signed on paper" can be saved. */
const PAPER_KEY: Record<PaperStep, string> = { name: 'quote.estimate.missingName', date: 'quote.estimate.missingPaperDay' };

/** Finger / pen signature: strokes kept as 0..1 pad coordinates (drawn the same at any size). */
function SignaturePad({ strokes, onChange, label, hint }: { strokes: Pt[][]; onChange: (s: Pt[][]) => void; label: string; hint: string }) {
  const ref = useRef<SVGSVGElement>(null);
  const drawing = useRef(false);
  const at = (e: PointerEvent<SVGSVGElement>): Pt => {
    const r = e.currentTarget.getBoundingClientRect();
    return [Math.min(1, Math.max(0, (e.clientX - r.left) / r.width)), Math.min(1, Math.max(0, (e.clientY - r.top) / r.height))];
  };
  return (
    <div className="sigpad">
      <svg ref={ref} viewBox="0 0 340 180" preserveAspectRatio="none" role="img" aria-label={label}
        onPointerDown={(e) => { e.currentTarget.setPointerCapture(e.pointerId); drawing.current = true; onChange([...strokes, [at(e)]]); }}
        onPointerMove={(e) => { if (!drawing.current) return; const s = strokes.slice(); s[s.length - 1] = [...(s[s.length - 1] ?? []), at(e)]; onChange(s); }}
        onPointerUp={() => { drawing.current = false; }} onPointerCancel={() => { drawing.current = false; }}>
        <path d={strokesPath(strokes, 340, 180)} />
      </svg>
      <span className="line" /><span className="hint">{hint}</span>
    </div>
  );
}
