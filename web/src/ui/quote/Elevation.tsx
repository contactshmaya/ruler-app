// The numbered drawing without measurements (D-91; mm only after the final signed quote, D-113 – not on this screen).
// Boxes from the engine ($0), filled with the legend colours: doors light blue, drawers white, plinth green, side panel
// pink (§11.3-1; the editor keeps its own colours). The legend shows exactly these fills. No explanation text (D-131).
// The engine's appliance-space guesses (holes) are not drawn: on the synthetic kitchen the gap under the wall row came
// back as an oven; the 1-tap appliance picker (D-90) will mark them.
import { useEffect, useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { ArrowLeft, FileText } from 'lucide-react';
import { downloadPost } from '../../adapters/download';
import { go } from '../../adapters/nav';
import { EngineError, type Elevation as Elev } from '../../core/cloud';
import { rowGuess, type RowType } from '../../core/openings';
import { elevationDrawing, type Fill, type PhotoMap, type QuoteKind } from '../../core/quoteFlow';
import { whenSaved } from '../../core/store';
import { client, shellStore } from '../shell/deps';
import type { Country } from '../../core/locale';
import { ReasonBanner } from '../shell/parts';
import { ActionBar, CodesKey, quoteWord, RowGuessBar, SvgFrontName } from './common';
import { quoteEditors, quoteStore } from './deps';

const FILLS: Fill[] = ['door', 'drawer', 'plinth', 'panel', 'glass', 'other'];

/** `country`: the job quote's own locale (T-019): the PDF's date and paper keep it after the account's country changes. */
export default function Elevation({ job, maps, photoNo, kind = 'calculated', measurer = false, country }:
  { job: string; maps: PhotoMap[]; photoNo: ReadonlyMap<string, number>; kind?: QuoteKind; measurer?: boolean; country?: Country }) {
  const { t, i18n } = useTranslation();
  const [photo, setPhoto] = useState<string | null>(maps[0]?.photo ?? null);
  const [data, setData] = useState<Record<string, Elev | { reason: string }>>({});
  const [pdfErr, setPdfErr] = useState<string | null>(null);
  const [pdfBusy, setPdfBusy] = useState(false);   // P1b (Vera): one PDF at a time, the button waits
  const pm = maps.find((m) => m.photo === photo) ?? maps[0] ?? null;
  const n = pm ? photoNo.get(pm.photo) ?? 0 : 0;   // T-044: the job's photo-list number, as the engine's PDF
  useEffect(() => {
    if (!pm || data[pm.photo]) return;
    client.elevation(pm.photo)
      .then((e) => setData((d) => ({ ...d, [pm.photo]: e })))
      .catch((e) => setData((d) => ({ ...d, [pm.photo]: { reason: e instanceof EngineError ? e.reason : 'SERVER_ERROR' } })));
  }, [pm, data]);
  const el = pm ? data[pm.photo] : undefined;
  const guess = useMemo(() => (pm ? rowGuess(pm.map) : null), [pm]);
  const [rowErr, setRowErr] = useState<string | null>(null);

  // T-009d r2 (Vera): the photo's shared editor store, refreshed from the engine first – never an old copy of the map
  async function setRow(r: RowType) {
    if (!pm) return;
    const photo = pm.photo;
    setRowErr(null);
    const st = await quoteEditors.open(photo);
    if (!st.getState().map) { setRowErr(st.getState().message?.code === 'error.engineDown' ? 'ENGINE_DOWN' : 'SERVER_ERROR'); return; }
    st.getState().setRowType(r);
    quoteStore.getState().setMap(photo, st.getState().map!);     // the other tabs and the codes here follow at once
    if (!(await whenSaved(st))) { setRowErr('SERVER_ERROR'); return; }
    setData((d) => { const x = { ...d }; delete x[photo]; return x; });   // the engine's drawing again, with the new codes
  }

  async function pdf() {
    if (!pm) return;
    setPdfErr(null);
    // T-042 P1b: the engine numbers the PDF from the saved kitchen – a kitchen change still on this device goes first
    // (a failed save does not stop the PDF; the kitchen screen shows its reason)
    // (Vera, P1b): and a save already on its way is waited for, so a second tap never prints the old numbers
    setPdfBusy(true);
    try {
      const ks = quoteStore.getState();
      if (ks.kitchen && ks.kitchenDirty && ks.kitchenVersion > 0) await ks.saveKitchen(ks.kitchen);
      await quoteStore.getState().whenKitchenSaved();
      await downloadPdf();
    } finally { setPdfBusy(false); }
  }

  async function downloadPdf() {
    if (!pm) return;
    const lang = i18n.language === 'en' ? 'en' : 'he';
    // T-018 / T-019: the PDF's date and paper follow the quote's own country, else the account's (the engine falls
    // back to the stored one)
    const { path, body } = client.elevationPdf(pm.photo, lang, country ?? shellStore.getState().country);
    try { await downloadPost(path, await client.authHeaders(), body, `drawing-${n}.pdf`); }
    catch (e) { setPdfErr(e instanceof Error ? e.message : 'SERVER_ERROR'); }
  }

  return (
    <>
      <div className="content">
        {maps.length > 1 && (
          <div className="hstack tabs" role="tablist">
            {maps.map((m) => (
              <button key={m.photo} type="button" role="tab" aria-selected={m.photo === pm?.photo}
                className={`chip chip-tap${m.photo === pm?.photo ? ' on' : ''}`} onClick={() => setPhoto(m.photo)}>{t('shell.photo', { n: photoNo.get(m.photo) ?? 0 })}</button>
            ))}
          </div>
        )}
        {pdfErr && <ReasonBanner r={{ reason: pdfErr }} />}
        {rowErr && <ReasonBanner r={{ reason: rowErr }} />}
        <RowGuessBar guess={guess} onSet={(r) => void setRow(r)} />
        {!pm ? null : !el ? <span className="spin" /> : 'reason' in el ? <ReasonBanner r={el} /> : (
          el.walls.map((w, wi) => {
            const d = elevationDrawing(w, pm.map, pm.gids);
            const fs = d ? Math.max(d.view[2], d.view[3]) / 26 : 0;
            return (
              <div key={wi} className="qgrid el">
                <section className="sheet-paper" aria-label={t('quote.elevation.drawing')}>
                  <h2>{t('quote.elevation.title', { photo: t('shell.photo', { n }) })}{el.walls.length > 1 ? ` · ${t('quote.elevation.wall', { n: wi + 1 })}` : ''}</h2>
                  {!w.drawn || !d ? <span className="chip chip-warn">{t('quote.elevation.notDrawn')}</span> : (
                    <svg viewBox={d.view.join(' ')} className="elev" role="img" aria-label={t('quote.elevation.drawing')}>
                      <defs>
                        <pattern id={`wm${wi}`} width={d.view[2] / 2.2} height={d.view[3] / 3} patternUnits="userSpaceOnUse" patternTransform="rotate(-18)">
                          <text x={d.view[2] / 4.4} y={d.view[3] / 6} fontSize={fs * 0.7} textAnchor="middle" className="wm">{t('quote.elevation.watermark')}</text>
                        </pattern>
                      </defs>
                      {d.counters.map((c, ci) => <rect key={`c${ci}`} x={c.x} y={c.y} width={c.w} height={c.h} className="counter" />)}
                      {d.rects.map((r) => <rect key={r.id} x={r.x} y={r.y} width={r.w} height={r.h} className={`sw-${r.fill}`} vectorEffect="non-scaling-stroke" />)}
                      <rect x={d.view[0]} y={d.view[1]} width={d.view[2]} height={d.view[3]} fill={`url(#wm${wi})`} />
                      {d.rects.map((r) => {
                        if (!r.label) return null;
                        const size = Math.min(fs, r.h * 0.6, r.w * 0.5);
                        // a label on a thin strip (side panel) is too small to read on a phone: there it is left to the legend
                        return <text key={`t${r.id}`} x={r.x + r.w / 2} y={r.y + r.h / 2 + size / 3} fontSize={size}
                          direction={r.label.gid !== undefined ? 'ltr' : undefined}
                          className={size < fs * 0.5 ? 'lbl lbl-thin' : 'lbl'}><SvgFrontName l={r.label} /></text>;
                      })}
                    </svg>
                  )}
                </section>
                {d && (
                  <aside className="card vstack">
                    <h3>{t('quote.elevation.legend')}</h3>
                    <div className="cnt">
                      {FILLS.filter((k) => d.counts[k]).map((k) => [
                        <span key={`s${k}`} className={`sw sw-${k}`}>{t(`quote.kindShort.${k}`)}</span>,
                        <span key={`n${k}`}>{t(`quote.fill.${k}`)}</span>,
                        <span key={`c${k}`} className="num">{d.counts[k]}</span>,
                      ])}
                      {d.counters.length > 0 && <><span className="sw sw-counter" aria-hidden="true" /><span>{t('quote.fill.counter')}</span><span /></>}
                    </div>
                    <CodesKey codes={d.rects.flatMap((r) => (r.label ? [r.label.code] : []))} />
                  </aside>
                )}
              </div>
            );
          })
        )}
      </div>
      <ActionBar>
        {/* measurer mode: no way to the customer's estimate (money, D-146) */}
        {!measurer && <button type="button" aria-label={t(quoteWord('quote.elevation.back', kind))} className="btn btn-outline btn-lg" onClick={() => go({ name: 'quote', job, step: 'estimate' })}>
          <ArrowLeft size={20} className="rtl-flip" /><span className="hide-phone">{t(quoteWord('quote.elevation.back', kind))}</span></button>}
        <span className="spacer" />
        <button type="button" className="btn btn-primary btn-lg" disabled={!el || 'reason' in el || pdfBusy} aria-busy={pdfBusy || undefined} onClick={() => void pdf()}><FileText size={20} />{t('quote.elevation.pdf')}</button>
      </ActionBar>
    </>
  );
}
