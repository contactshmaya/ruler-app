// The measurer's sheet (after the customer signed): real sizes in mm per part, copy to same-size parts, notes, and the
// comparison with the signed estimate. No difference rule on the screen (D-131): only the numbers and an OK / check chip.
// Simple quote (§11.3-5): sizes and the area change only; the carpenter decides any price difference by hand.
import { useEffect, useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { ArrowLeft, Check, CircleCheck, Copy, PenLine } from 'lucide-react';
import { go } from '../../adapters/nav';
import {
  copyToIdentical, identicalGroups, isMeasured, sheetFronts, variance, type JobFront, type JobQuote, type Measure as M,
  type PhotoMap, type QuoteSettings,
} from '../../core/quoteFlow';
import { ActionBar, labelText, NumField, useFmt } from './common';

export default function Measure({ job, s, q, fronts, maps, update }:
  { job: string; s: QuoteSettings; q: JobQuote; fronts: JobFront[]; maps: PhotoMap[]; update: (f: (q: JobQuote) => JobQuote) => Promise<void> }) {
  const { t } = useTranslation();
  const f = useFmt();
  const [toast, setToast] = useState<{ text: string; before: Record<string, M> } | null>(null);
  useEffect(() => { if (!toast) return; const id = setTimeout(() => setToast(null), 6000); return () => clearTimeout(id); }, [toast]);
  const list = sheetFronts(fronts);
  const groups = useMemo(() => identicalGroups(fronts), [fronts]);
  const v = useMemo(() => variance(s, fronts, q), [s, fronts, q]);
  const byKey = new Map(list.map((x) => [x.key, x] as const));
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
          <b>{t('quote.measure.notSigned')}</b>
          <div><button type="button" className="btn btn-primary" onClick={() => go({ name: 'quote', job, step: 'estimate' })}><PenLine size={18} />{t('quote.measure.toEstimate')}</button></div>
        </div></div>
      </div></div>
    );
  }
  const unit = t(`quote.unit.${s.areaUnit}`);
  return (
    <>
      <div className="content">
        <div className="banner banner-ok" style={{ marginBlockEnd: 'var(--s-4)' }}><CircleCheck size={20} />
          <div className="banner-text"><b>{t('quote.measure.signed', { at: f.date(q.signed.at) })}</b>
            {q.measuredAt && <span> · {t('quote.measure.finished', { at: f.date(q.measuredAt) })}</span>}</div></div>
        <div className="qgrid">
          <section className="card tw">
            <table className="table mtable">
              <thead><tr><th>{t('quote.measure.part')}</th><th>{t('quote.measure.fromPhoto')} <span className="chip chip-est sm">{t('quote.est')}</span></th>
                <th>{t('quote.measure.realW')}</th><th>{t('quote.measure.realH')}</th><th>{t('quote.measure.note')}</th></tr></thead>
              <tbody>
                {maps.map((pm, pi) => {
                  const rows = list.filter((x) => x.photo === pm.photo);
                  if (!rows.length) return null;
                  return [
                    <tr key={pm.photo} className="grp"><td colSpan={5}>{t('quote.measure.group', { photo: t('shell.photo', { n: pi + 1 }), n: rows.length })}</td></tr>,
                    ...rows.map((x) => {
                      const m = q.measures[x.key];
                      const g = groups.find((gg) => gg.includes(x.key));
                      const lead = g && g[0] === x.key;
                      const l = lab(x);
                      return (
                        <tr key={x.key}>
                          <td><span className="hstack"><span className={`kind k-${x.label?.kind ?? 'other'}`}>{t(`quote.kindShort.${x.label?.kind ?? 'other'}`)}</span>{l}
                            {lead && <span className="same">{t('quote.measure.same', { list: g.map((k) => lab(byKey.get(k))).join(', ') })}</span>}</span></td>
                          <td data-h={t('quote.measure.fromPhoto')}><span className="estv" dir="ltr">≈ {f.mm(x.widthMm)} × {f.mm(x.heightMm)}</span></td>
                          <td data-h={t('quote.measure.realW')}><MmInput label={t('quote.measure.widthOf', { label: l })} value={m?.w} copied={!!m?.from} onChange={(w) => setM(x.key, { w })} /></td>
                          <td data-h={t('quote.measure.realH')}><MmInput label={t('quote.measure.heightOf', { label: l })} value={m?.h} copied={!!m?.from} onChange={(h) => setM(x.key, { h })} /></td>
                          <td>{lead ? <button type="button" className="btn" disabled={!isMeasured(m)} onClick={() => copy(x.key)}><Copy size={18} />{t('quote.measure.copy')}</button>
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

          <aside className="card vstack sticky" aria-label={t('quote.measure.vsEst')}>
            <div className="hstack"><h2>{t('quote.measure.vsEst')}</h2><span className="spacer" />{v && <span className="chip num">{v.measured}/{v.total}</span>}</div>
            {v && (
              <div className="var">
                <span className="h">{t('quote.measure.row')}</span><span className="h">{t('quote.measure.estNow')}</span><span className="h">{t('quote.measure.change')}</span>
                {v.rows.map((r) => (
                  <Frag key={r.id} a={r.id === 'area' ? `${t('quote.measure.area')} (${unit})` : r.id === 'package' ? t('quote.measure.package') : t('quote.measure.beforeTax', { tax: s.tax.label })}
                    b={r.id === 'area' ? `${f.area(r.est)} → ${f.area(r.now)}` : `${f.whole(r.est)} → ${f.whole(r.now)}`} c={f.pct(r.pct)} />
                ))}
              </div>
            )}
            {v?.ok === true && <span className="chip chip-ok" style={{ alignSelf: 'flex-start' }}><CircleCheck size={16} />{t('quote.measure.ok')}</span>}
            {v?.ok === false && <span className="chip chip-warn" style={{ alignSelf: 'flex-start' }}>{t('quote.measure.check')}</span>}
          </aside>
        </div>
      </div>
      {toast && <div className="toast hstack" role="status">{toast.text}<span className="spacer" />
        <button type="button" className="btn" onClick={() => { const b = toast.before; void update((x) => ({ ...x, measures: b })); setToast(null); }}>{t('quote.measure.undo')}</button></div>}
      <ActionBar>
        <button type="button" className="btn btn-outline btn-lg" onClick={() => go({ name: 'quote', job, step: 'estimate' })}>
          <ArrowLeft size={20} className="rtl-flip" /><span className="hide-phone">{t('quote.measure.backEst')}</span></button>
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

function MmInput({ label, value, copied, onChange }: { label: string; value: number | undefined; copied: boolean; onChange: (v: number | undefined) => void }) {
  const cls = value ? (copied ? 'mm copied' : 'mm filled') : 'mm';
  return (
    <span className={cls}>
      <NumField label={label} step="int" width={84} value={value ?? null} onChange={(v) => onChange(v ?? undefined)} />
    </span>
  );
}
