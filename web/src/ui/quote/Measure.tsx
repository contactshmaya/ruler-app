// The measurer's sheet (after the customer signed): real sizes in mm per part, copy to same-size parts, notes, and the
// comparison with the signed estimate. Measurements only (D-146): sizes and the area change in %, for the simple and the
// calculated quote alike; no money, no OK / check chip. The carpenter decides any price difference by hand.
import { useEffect, useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { AlertTriangle, ArrowLeft, Check, CircleCheck, Copy, PenLine } from 'lucide-react';
import { go } from '../../adapters/nav';
import type { Units } from '../../core/numbers';
import {
  copyToIdentical, identicalGroups, isMeasured, kindOf, openingCounts, sheetFronts, variance, type JobFront, type JobQuote, type Measure as M,
  type PhotoMap, type QuoteSettings,
  quoteCountry, quoteUnits, ORDER_MM, outOfOrderRange, sideOutOfRange, signedDay, signMethod,
} from '../../core/quoteFlow';
import { ActionBar, FrontName, InchField, labelText, NumField, OpeningsWarn, quoteWord, useFmt, useSizes, withHead } from './common';

export default function Measure({ job, s, q, fronts, maps, photoNo, update, measurer = false }:
  { job: string; s: QuoteSettings; q: JobQuote; fronts: JobFront[]; maps: PhotoMap[]; photoNo: ReadonlyMap<string, number>; update: (f: (q: JobQuote) => JobQuote) => Promise<void>;
    measurer?: boolean }) {
  const { t, i18n } = useTranslation();
  const f = useFmt(quoteCountry(q));   // T-019: signed / measured dates in the quote's own locale
  const units = quoteUnits(q);         // T-020: sizes in the quote's own units (inches on a US quote)
  const { sizeText, head, size, word } = useSizes(units);
  const [toast, setToast] = useState<{ text: string; before: Record<string, M> } | null>(null);
  useEffect(() => { if (!toast) return; const id = setTimeout(() => setToast(null), 6000); return () => clearTimeout(id); }, [toast]);
  const list = sheetFronts(fronts);
  const groups = useMemo(() => identicalGroups(fronts), [fronts]);
  const v = useMemo(() => variance(s, fronts, q), [s, fronts, q]);
  const oc = useMemo(() => openingCounts(maps), [maps]);   // D-159: warn above "Finish measuring", never block (Q13)
  const byKey = new Map(list.map((x) => [x.key, x] as const));
  const qk = kindOf(s, q);   // wording only (D-154): the simple quote is «הצעת מחיר»; no money on this sheet (D-146)
  const lab = (x: JobFront | undefined) => (x ? labelText(t, x.label, x.id) : '');
  const setM = (key: string, p: Partial<M>) => void update((x) => {
    const cur = { ...x.measures[key], ...p };
    delete cur.from;   // typed by hand: no longer a copy
    return { ...x, measures: { ...x.measures, [key]: cur } };
  });

  function copy(key: string) {
    const before = q.measures;
    const r = copyToIdentical(before, fronts, key);
    if (!r.copied.length) return;
    void update((x) => ({ ...x, measures: r.measures }));
    setToast({ text: t('quote.measure.copiedToast', { from: lab(byKey.get(key)), to: r.copied.map((k) => lab(byKey.get(k))).join(', ') }), before });
  }

  if (!q.signed) {
    return (
      <div className="content"><div className="wrap">
        <div className="banner banner-info"><div className="banner-text vstack">
          <b>{t(quoteWord('quote.measure.notSigned', qk))}</b>
          {/* measurer mode: no way to the customer's estimate (money, D-146) */}
          {!measurer && <div><button type="button" className="btn btn-primary" onClick={() => go({ name: 'quote', job, step: 'estimate' })}><PenLine size={18} />{t(quoteWord('quote.measure.toEstimate', qk))}</button></div>}
        </div></div>
      </div></div>
    );
  }
  const unit = t(`quote.unit.${s.areaUnit}`);
  const bad = outOfOrderRange(q);
  return (
    <>
      <div className="content">
        <div className="banner banner-ok" style={{ marginBlockEnd: 'var(--s-4)' }}><CircleCheck size={20} />
          <div className="banner-text"><b>{t(quoteWord('quote.measure.signed', qk), { at: signMethod(q.signed) === 'paper' ? f.day(signedDay(q.signed)) : f.date(q.signed.at) })}</b>
            {q.measuredAt && <span> · {t('quote.measure.finished', { at: f.date(q.measuredAt) })}</span>}</div></div>
        {/* T-020 r3 (Vera 8): a typed size the order sheet cannot take is named here, in the quote's units; the sheet is
            not asked for until it is fixed (core orderSheetAsk) */}
        {bad.length > 0 && (
          <div className="banner banner-warn" role="alert" data-error="ORDER_SIZE_RANGE" style={{ marginBlockEnd: 'var(--s-4)' }}><AlertTriangle size={20} />
            <div className="banner-text vstack" style={{ gap: 2 }}>{bad.map((k) => (
              <span key={k} data-front={k}>{withLtr(t('quote.measure.orderRange', { label: SLOT_L, range: SLOT_R }),
                { [SLOT_L]: lab(byKey.get(k)) || k.split('/')[1]!, [SLOT_R]: `${size(ORDER_MM.min, i18n.language)} \u2013 ${size(ORDER_MM.max, i18n.language)}` }, word)}</span>
            ))}</div></div>
        )}
        <div className="qgrid">
          <section className="card tw">
            <table className="table mtable" data-quote-list="">
              <thead><tr><th>{t('quote.measure.part')}</th><th>{t('quote.measure.fromPhoto')} <span className="chip chip-est sm">{t('quote.estSize')}</span></th>
                <th>{withHead(t('quote.measure.realW'), head, t)}</th><th>{withHead(t('quote.measure.realH'), head, t)}</th><th>{t('quote.measure.note')}</th></tr></thead>
              <tbody>
                {maps.map((pm) => {
                  const rows = list.filter((x) => x.photo === pm.photo);
                  if (!rows.length) return null;
                  return [
                    <tr key={pm.photo} className="grp"><td colSpan={5}>{t('quote.measure.group', { photo: t('shell.photo', { n: photoNo.get(pm.photo) ?? 0 }), n: rows.length })}</td></tr>,
                    ...rows.map((x) => {
                      const m = q.measures[x.key];
                      const g = groups.find((gg) => gg.includes(x.key));
                      const lead = g && g[0] === x.key;
                      const l = lab(x);
                      return (
                        <tr key={x.key}>
                          <td><span className="hstack"><span className={`kind k-${x.label?.kind ?? 'other'}`}>{t(`quote.kindShort.${x.label?.kind ?? 'other'}`)}</span><FrontName l={x.label} fallback={x.id} />
                            {lead && <span className="same">{t('quote.measure.same', { list: g.map((k) => lab(byKey.get(k))).join(', ') })}</span>}</span></td>
                          <td data-h={t('quote.measure.fromPhoto')}><span className="estv wh" dir={i18n.dir()}>{sizeText(x.snapWidthMm, x.snapHeightMm, i18n.language, true)}</span></td>
                          <td data-h={withHead(t('quote.measure.realW'), head, t)}><MmInput units={units} label={t('quote.measure.widthOf', { label: l })} value={m?.w} copied={!!m?.from} out={sideOutOfRange(m?.w)} onChange={(w) => setM(x.key, { w })} /></td>
                          <td data-h={withHead(t('quote.measure.realH'), head, t)}><MmInput units={units} label={t('quote.measure.heightOf', { label: l })} value={m?.h} copied={!!m?.from} out={sideOutOfRange(m?.h)} onChange={(h) => setM(x.key, { h })} /></td>
                          {/* r5 (Vera 5): an out-of-range row says so first – also the first row of a copy group (no "Copy" of a
                              size the order sheet cannot take) */}
                          <td>{bad.includes(x.key) ? <span className="chip chip-err" data-error="ORDER_SIZE_RANGE">{t('quote.measure.outOfRange')}</span>
                            : lead ? <button type="button" className="btn copy-btn" disabled={!isMeasured(m)} onClick={() => copy(x.key)}><Copy size={18} />{t('quote.measure.copy')}</button>
                            : m?.from ? <span className="rem">{t('quote.measure.copiedFrom', { label: lab(byKey.get(`${x.photo}/${m.from}`)) })}</span>
                            : !isMeasured(m) ? <span className="chip chip-warn">{t('quote.measure.missing')}</span> : null}</td>
                        </tr>
                      );
                    }),
                  ];
                })}
              </tbody>
            </table>
            <div className="vstack" style={{ padding: 'var(--s-4)' }}>
              <label className="field"><span>{t('quote.measure.siteNotes')}</span>
                <input className="input" value={q.siteNote ?? ''} onChange={(e) => void update((x) => ({ ...x, siteNote: e.target.value }))} /></label>
            </div>
          </section>

          <aside className="card vstack sticky" aria-label={t(quoteWord('quote.measure.vsEst', qk))}>
            <div className="hstack"><h2>{t(quoteWord('quote.measure.vsEst', qk))}</h2><span className="spacer" />{v && <span className="chip num">{v.measured}/{v.total}</span>}</div>
            {v && (
              <div className="var">
                <span className="h">{t('quote.measure.row')}</span><span className="h">{t(quoteWord('quote.measure.estNow', qk))}</span><span className="h">{t('quote.measure.change')}</span>
                {v.rows.map((r) => (
                  <Frag key={r.id} a={`${t('quote.measure.area')} (${unit})`} b={`${f.area(r.est)} → ${f.area(r.now)}`} c={f.pct(r.pct)} />
                ))}
              </div>
            )}
          </aside>
        </div>
      </div>
      {toast && <div className="toast hstack" role="status">{toast.text}<span className="spacer" />
        <button type="button" className="btn" onClick={() => { const b = toast.before; void update((x) => ({ ...x, measures: b })); setToast(null); }}>{t('quote.measure.undo')}</button></div>}
      <ActionBar>
        {!measurer && <button type="button" aria-label={t(quoteWord('quote.measure.backEst', qk))} className="btn btn-outline btn-lg" onClick={() => go({ name: 'quote', job, step: 'estimate' })}>
          <ArrowLeft size={20} className="rtl-flip" /><span className="hide-phone">{t(quoteWord('quote.measure.backEst', qk))}</span></button>}
        <OpeningsWarn toCheck={oc.toCheck} noHandle={oc.noHandle} />
        <span className="spacer" />
        <button type="button" className="btn btn-primary btn-lg" onClick={() => void update((x) => ({ ...x, measuredAt: new Date().toISOString() }))}>
          <Check size={20} />{t('quote.measure.finish')}</button>
      </ActionBar>
    </>
  );
}

function Frag({ a, b, c }: { a: string; b: string; c: string }) {
  return <><span>{a}</span><span className="num">{b}</span><b className="num">{c}</b></>;
}

// T-020 r4 (owner-eye R3-1): the range message with its sizes in a left-to-right run (<bdi dir="ltr">), so the
// inch marks stay on the right of their numbers in Hebrew; the label too; a mm word stays outside, in the line's direction.
// r6 (owner-eye #3): the whole range "min – max" is one LTR run, as the table writes sizes – a size run on its own
// touched the Hebrew word before it (ל־), so its inch mark read as if it came first
const SLOT_L = '\u0001L', SLOT_R = '\u0001R';
function withLtr(text: string, slots: Record<string, string>, word: string) {
  return text.split(/(\u0001[LR])/).map((x, i) => (x in slots
    ? <span key={i}><bdi dir="ltr">{slots[x]}</bdi>{x !== SLOT_L && word ? ` ${word}` : ''}</span> : x));
}

function MmInput({ label, value, copied, onChange, units, out = false }:
  { label: string; value: number | undefined; copied: boolean; onChange: (v: number | undefined) => void; units: Units; out?: boolean }) {
  // T-020 r4 (owner-eye R3-2): a size the order sheet cannot take has the error look (red), never the green "filled"
  const cls = out ? 'mm bad' : value ? (copied ? 'mm copied' : 'mm filled') : 'mm';
  return (
    <span className={cls}>
      {units === 'in' ? <InchField label={label} value={value ?? null} onChange={(v) => onChange(v ?? undefined)} /> : <NumField label={label} step="int" width={84} value={value ?? null} onChange={(v) => onChange(v ?? undefined)} />}
    </span>
  );
}
