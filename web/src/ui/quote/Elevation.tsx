// The numbered drawing without measurements (D-91; mm only after the final signed quote, D-113 – not on this screen).
// Boxes from the engine ($0), filled with the legend colours: doors light blue, drawers white, plinth green, side panel
// pink (§11.3-1; the editor keeps its own colours). The legend shows exactly these fills. No explanation text (D-131).
// The engine's appliance-space guesses (holes) are not drawn: on the synthetic kitchen the gap under the wall row came
// back as an oven; the 1-tap appliance picker (D-90) will mark them.
import { useEffect, useMemo, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { ArrowLeft, FileText } from 'lucide-react';
import { downloadPost } from '../../adapters/download';
import { saveFeedback } from '../../adapters/feedback';
import { go } from '../../adapters/nav';
import { EngineError, type Elevation as Elev } from '../../core/cloud';
import { createCloudEditorApi } from '../../core/cloudEditor';
import { rowGuess, type RowType } from '../../core/openings';
import { elevationDrawing, type Fill, type PhotoMap, type QuoteKind } from '../../core/quoteFlow';
import { createEditorStore, whenSaved, type EditorStore } from '../../core/store';
import { client } from '../shell/deps';
import { ReasonBanner } from '../shell/parts';
import { ActionBar, CodesKey, labelText, quoteWord, RowGuessBar } from './common';
import { quoteStore } from './deps';

const FILLS: Fill[] = ['door', 'drawer', 'plinth', 'panel', 'glass', 'other'];

/** T-009d: a photo's editor store, opened on the first W / B tap (the row type is saved like any map edit, one undo
 * step); not an opening, so the openings gate stays shut here. */
async function openRowStore(photo: string): Promise<EditorStore> {
  const api = createCloudEditorApi({ client, photoUrl: () => '', feedback: saveFeedback });
  api.photos.push(photo);
  const st = createEditorStore(api);
  await st.getState().loadKitchens();
  await st.getState().open(photo, 'agent');
  return st;
}

export default function Elevation({ job, maps, kind = 'calculated', measurer = false }:
  { job: string; maps: PhotoMap[]; kind?: QuoteKind; measurer?: boolean }) {
  const { t, i18n } = useTranslation();
  const [photo, setPhoto] = useState<string | null>(maps[0]?.photo ?? null);
  const [data, setData] = useState<Record<string, Elev | { reason: string }>>({});
  const [pdfErr, setPdfErr] = useState<string | null>(null);
  const pm = maps.find((m) => m.photo === photo) ?? maps[0] ?? null;
  const n = pm ? maps.indexOf(pm) + 1 : 0;
  useEffect(() => {
    if (!pm || data[pm.photo]) return;
    client.elevation(pm.photo)
      .then((e) => setData((d) => ({ ...d, [pm.photo]: e })))
      .catch((e) => setData((d) => ({ ...d, [pm.photo]: { reason: e instanceof EngineError ? e.reason : 'SERVER_ERROR' } })));
  }, [pm, data]);
  const el = pm ? data[pm.photo] : undefined;
  const guess = useMemo(() => (pm ? rowGuess(pm.map) : null), [pm]);
  const stores = useRef(new Map<string, Promise<EditorStore>>());
  const [rowErr, setRowErr] = useState<string | null>(null);

  async function setRow(r: RowType) {
    if (!pm) return;
    const photo = pm.photo;
    setRowErr(null);
    let p = stores.current.get(photo);
    if (!p) { p = openRowStore(photo); stores.current.set(photo, p); }
    const st = await p;
    st.getState().setRowType(r);
    const map = st.getState().map;
    if (!map) { setRowErr(st.getState().message?.code === 'error.engineDown' ? 'ENGINE_DOWN' : 'SERVER_ERROR'); stores.current.delete(photo); return; }
    quoteStore.getState().setMap(photo, map);                     // the other tabs and the codes here follow at once
    if (!(await whenSaved(st))) { setRowErr('SERVER_ERROR'); return; }
    setData((d) => { const x = { ...d }; delete x[photo]; return x; });   // the engine's drawing again, with the new codes
  }

  async function pdf() {
    if (!pm) return;
    setPdfErr(null);
    const lang = i18n.language === 'en' ? 'en' : 'he';
    const { path, body } = client.elevationPdf(pm.photo, lang);
    try { await downloadPost(path, await client.authHeaders(), body, `drawing-${n}.pdf`); }
    catch (e) { setPdfErr(e instanceof Error ? e.message : 'SERVER_ERROR'); }
  }

  return (
    <>
      <div className="content">
        {maps.length > 1 && (
          <div className="hstack tabs" role="tablist">
            {maps.map((m, i) => (
              <button key={m.photo} type="button" role="tab" aria-selected={m.photo === pm?.photo}
                className={`chip chip-tap${m.photo === pm?.photo ? ' on' : ''}`} onClick={() => setPhoto(m.photo)}>{t('shell.photo', { n: i + 1 })}</button>
            ))}
          </div>
        )}
        {pdfErr && <ReasonBanner r={{ reason: pdfErr }} />}
        {rowErr && <ReasonBanner r={{ reason: rowErr }} />}
        <RowGuessBar guess={guess} onSet={(r) => void setRow(r)} />
        {!pm ? null : !el ? <span className="spin" /> : 'reason' in el ? <ReasonBanner r={el} /> : (
          el.walls.map((w, wi) => {
            const d = elevationDrawing(w, pm.map);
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
                      {d.counter && <rect x={d.counter.x} y={d.counter.y} width={d.counter.w} height={d.counter.h} className="counter" />}
                      {d.rects.map((r) => <rect key={r.id} x={r.x} y={r.y} width={r.w} height={r.h} className={`sw-${r.fill}`} vectorEffect="non-scaling-stroke" />)}
                      <rect x={d.view[0]} y={d.view[1]} width={d.view[2]} height={d.view[3]} fill={`url(#wm${wi})`} />
                      {d.rects.map((r) => {
                        if (!r.label) return null;
                        const size = Math.min(fs, r.h * 0.6, r.w * 0.5);
                        // a label on a thin strip (side panel) is too small to read on a phone: there it is left to the legend
                        return <text key={`t${r.id}`} x={r.x + r.w / 2} y={r.y + r.h / 2 + size / 3} fontSize={size}
                          className={size < fs * 0.5 ? 'lbl lbl-thin' : 'lbl'}>{labelText(t, r.label)}</text>;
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
                      {d.counter && <><span className="sw sw-counter" aria-hidden="true" /><span>{t('quote.fill.counter')}</span><span /></>}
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
        {!measurer && <button type="button" className="btn btn-outline btn-lg" onClick={() => go({ name: 'quote', job, step: 'estimate' })}>
          <ArrowLeft size={20} className="rtl-flip" /><span className="hide-phone">{t(quoteWord('quote.elevation.back', kind))}</span></button>}
        <span className="spacer" />
        <button type="button" className="btn btn-primary btn-lg" disabled={!el || 'reason' in el} onClick={() => void pdf()}><FileText size={20} />{t('quote.elevation.pdf')}</button>
      </ActionBar>
    </>
  );
}
