// The simple quote (D-132): the carpenter types every line and amount; no cost, buffer, profit, floor, suggestion or
// warning, so nothing on it is internal and it needs no gate. The map's counts are shown as information (§11.3-4).
// The switch to the calculated quote is behind the gate (icon only, §11.3-3).
import { useMemo, useState } from 'react';
import { useStore } from 'zustand';
import { useTranslation } from 'react-i18next';
import { ArrowLeft, Plus, SlidersHorizontal, PenLine, Trash2 } from 'lucide-react';
import { go } from '../../adapters/nav';
import type { TaxMode } from '../../core/pricing';
import { TAX_FIELD } from '../../core/quoteStore';
import { quoteSkips } from '../../core/kitchen';
import { quoteStore } from './deps';
import {
  exclusionsOf, mapCounts, quoteCountry, quoteCurrency, quotedArea, simpleQuote, taxDisplay, type JobFront, type JobQuote, type PhotoMap, type QuoteSettings,
} from '../../core/quoteFlow';
import { ActionBar, beforeTaxText, countText, ErrorList, NumField, Seg, SetTaxRateNote, taxRowText, useFmt, TaxRateField } from './common';
import Gate from './Gate';
import { unlockPrice } from './lock';
import { Row } from './Price';

export default function Simple({ job, s, q, fronts, maps, previewPhoto, update }:
  { job: string; s: QuoteSettings; q: JobQuote; fronts: JobFront[]; maps: PhotoMap[]; previewPhoto: string | null;
    update: (f: (q: JobQuote) => JobQuote) => Promise<void> }) {
  const { t } = useTranslation();
  const qc = quoteCountry(q);   // T-019: the quote's own locale
  const f = useFmt(qc);
  const cur = quoteCurrency(q);   // T-018: the currency the quote was made in, not the account's current one
  const [gate, setGate] = useState(false);
  const sq = q.simple;
  const tax = sq.tax ?? s.tax;
  const r = useMemo(() => simpleQuote(s, sq), [s, sq]);
  const kitchen = useStore(quoteStore, (x) => x.kitchen);   // T-042: each kitchen front counted once
  const counts = useMemo(() => mapCounts(maps, quoteSkips(kitchen, maps)), [maps, kitchen]);
  const area = fronts.length ? quotedArea(fronts, s) : null;
  const setSimple = (p: Partial<JobQuote['simple']>) => void update((x) => ({ ...x, simple: { ...x.simple, ...p } }));
  const lines = sq.lines.length ? sq.lines : [{ label: '', amount: 0 }];
  const setLines = (ls: typeof lines) => setSimple({ lines: ls });
  const ex = exclusionsOf(s, q);
  const [newEx, setNewEx] = useState('');

  return (
    <>
      <div className="content">
        <div className="qgrid">
          <div className="vstack" style={{ gap: 'var(--s-4)' }}>
            <section className="card vstack" aria-labelledby="sq-lines">
              <h2 id="sq-lines">{t('quote.simple.lines')}</h2>
              {lines.map((l, i) => (
                <div key={i} className="xrow">
                  {/* a textarea so a long line wraps on the phone; one line of text (Enter does not break it) */}
                  <textarea className="input line-text" rows={1} aria-label={t('quote.simple.lineDesc', { n: i + 1 })} value={l.label}
                    onKeyDown={(e) => { if (e.key === 'Enter') e.preventDefault(); }}
                    onChange={(e) => setLines(lines.map((y, j) => (j === i ? { ...y, label: e.target.value.replace(/\s*\n\s*/g, ' ') } : y)))} />
                  <NumField label={t('quote.simple.lineAmount', { n: i + 1 })} unit={f.sign(cur)} width={96} value={l.amount || null}
                    onChange={(v) => setLines(lines.map((y, j) => (j === i ? { ...y, amount: v ?? 0 } : y)))} />
                  <button type="button" className="btn btn-outline" aria-label={t('quote.price.removeLine')} disabled={lines.length < 2}
                    onClick={() => setLines(lines.filter((_, j) => j !== i))}><Trash2 size={18} /></button>
                </div>
              ))}
              <div className="hstack"><button type="button" className="btn" onClick={() => setLines([...lines, { label: '', amount: 0 }])}>
                <Plus size={18} />{t('quote.simple.addLine')}</button></div>
              <div className="hstack" data-quote-list=""><span className="chip chip-est">{area !== null
                ? countText(t, 'quote.simple.fromMapArea', counts.quoted, counts.plinths, { area: f.area(area), unit: t(`quote.unit.${s.areaUnit}`) })
                : countText(t, 'quote.simple.fromMap', counts.quoted, counts.plinths)}</span></div>
            </section>

            <section className="card vstack">
              <h2>{t('quote.simple.discTax', { tax: tax.label })}</h2>
              <div className="hstack">
                <span className="t lbl">{t('quote.price.discount')}</span>
                <Seg label={t('quote.price.discount')} value={sq.discount?.kind ?? 'amount'}
                  onChange={(k) => setSimple({ discount: { kind: k, value: sq.discount?.value ?? 0 } })}
                  options={[{ id: 'amount', label: f.sign(cur) }, { id: 'percent', label: '%' }]} />
                <NumField label={t('quote.price.discount')} unit={sq.discount?.kind === 'percent' ? '%' : f.sign(cur)} width={72}
                  value={sq.discount?.value || null} onChange={(v) => setSimple({ discount: v ? { kind: sq.discount?.kind ?? 'amount', value: v } : null })} />
              </div>
              <div className="hstack">
                <span className="t lbl">{tax.label}</span>
                <Seg<TaxMode> label={tax.label} value={tax.mode} onChange={(m) => setSimple({ tax: { ...tax, mode: m } })}
                  options={[{ id: 'add', label: t('quote.simple.taxAdd') }, { id: 'included', label: t('quote.simple.taxIncluded') }, { id: 'none', label: t('quote.simple.taxNone') }]} />
                <TaxRateField field={TAX_FIELD.job} label={t('quote.simple.taxRate', { tax: tax.label })} value={tax.ratePct}
                  onChange={(v) => setSimple({ tax: { ...tax, ratePct: v } })} />
              </div>
              <div className="hstack">
                <span className="t lbl">{t('quote.simple.payments')}</span>
                {s.payments.map((m, i) => <span key={i} className="chip">{m.label} <span className="num">{m.pct}%</span></span>)}
              </div>
            </section>

            <section className="card vstack">
              <h2>{t('quote.simple.notIncluded')}</h2>
              <Exclusions all={[...new Set([...s.exclusions, ...ex])]} on={ex} onChange={(xs) => void update((x) => ({ ...x, exclusions: xs }))} />
              <div className="hstack">
                <input className="input" aria-label={t('quote.simple.notIncluded')} value={newEx} onChange={(e) => setNewEx(e.target.value)} />
                <button type="button" className="btn" disabled={!newEx.trim()}
                  onClick={() => { void update((x) => ({ ...x, exclusions: [...exclusionsOf(s, x), newEx.trim()] })); setNewEx(''); }}>
                  <Plus size={18} />{t('quote.simple.add')}</button>
              </div>
            </section>
          </div>

          <aside className="card vstack sticky" aria-label={t('quote.simple.summary')}>
            <h2>{t('quote.simple.summary')}</h2>
            {!r.ok ? <ErrorList codes={r.errors} /> : (
              <>
                <table className="ledger"><tbody>
                  <Row k={t('quote.simple.linesRow', { n: r.view.lines.filter((l) => l.kind === 'extra').length })} v={f.money(r.view.linesTotal)} />
                  <Row k={t('quote.price.discount')} v={r.view.discount ? f.money(-r.view.discount) : '—'} />
                  <Row cls="sub" k={beforeTaxText(t, taxDisplay(tax, qc), tax.label)} v={f.money(r.view.beforeTax)} />
                  {tax.mode !== 'none' && <Row k={taxRowText(t, tax, tax.label)} v={f.money(r.view.tax.amount)} />}
                  <Row cls="total-row" k={t('quote.simple.total')} v={f.money(r.view.total, cur)} />
                </tbody></table>
                <SetTaxRateNote d={taxDisplay(tax, qc)} tax={tax.label} />
                <table className="ledger"><tbody>
                  {r.view.payments.map((p, i) => <Row key={i} k={`${p.label} · ${p.pct}%`} v={f.money(p.amount)} />)}
                </tbody></table>
              </>
            )}
          </aside>
        </div>
      </div>
      <ActionBar>
        <button type="button" aria-label={t('quote.simple.back')} className="btn btn-outline btn-lg" disabled={!previewPhoto}
          onClick={() => previewPhoto && go({ name: 'preview', job, photo: previewPhoto })}>
          <ArrowLeft size={20} className="rtl-flip" /><span className="hide-phone">{t('quote.simple.back')}</span></button>
        <button type="button" className="btn btn-outline btn-lg" aria-label={t('quote.simple.more')} onClick={() => setGate(true)}>
          <SlidersHorizontal size={20} /></button>
        <span className="spacer" />
        <button type="button" className="btn btn-primary btn-lg" disabled={!r.ok || !(r.view.beforeTax > 0)}
          onClick={() => go({ name: 'quote', job, step: 'estimate' })}><PenLine size={20} />{t('quote.simple.toSign')}</button>
      </ActionBar>
      {gate && <Gate mode={s.gate} onCancel={() => setGate(false)} onOpen={(how) => {
        setGate(false); unlockPrice(how);
        void update((x) => ({ ...x, kind: 'calculated' }));
        go({ name: 'quote', job, step: Object.keys(q.scales).length ? 'price' : 'scale' });
      }} />}
    </>
  );
}

export function Exclusions({ all, on, onChange, readOnly }: { all: string[]; on: string[]; onChange?: (xs: string[]) => void; readOnly?: boolean }) {
  return (
    // T-116 r2 (owner's eye 3): read-only (the customer's page) prints as a dashed list, not ticked boxes (quote.css)
    <div className={readOnly ? 'vstack excl-ro' : 'vstack'} style={{ gap: 0 }}>
      {all.map((x) => (
        <label key={x} className="check">
          <input type="checkbox" checked={on.includes(x)} disabled={readOnly}
            onChange={(e) => onChange?.(e.target.checked ? [...on, x] : on.filter((y) => y !== x))} />
          <span>{x}</span>
        </label>
      ))}
    </div>
  );
}
