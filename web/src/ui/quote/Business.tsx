// @NATIVE_MIGRATION photo: <input type="file"> + Blob.arrayBuffer to send the logo file as it is (the engine re-encodes it); native: expo-image-picker + expo-file-system.
// T-040 item 4: the carpenter's business details + logo (engine: /me/business, table business_profiles). The settings
// card edits them (each change is saved to the engine after a short pause); the estimate shows them in its header.
import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { ImagePlus, Trash2 } from 'lucide-react';
import { BUSINESS_FIELDS, businessPatch, emptyBusiness, logoFileProblem, logoUrl, type BusinessField } from '../../core/business';
import { BUSINESS_MAX, EngineError, type Business } from '../../core/cloud';
import { client } from '../shell/deps';
import { ReasonBanner, useEngineImage } from '../shell/parts';

const SAVE_AFTER_MS = 600;

/** The engine's business details, read once per mount (never kept across logins). null while loading. */
export function useBusiness(): { b: Business | null; failed: string | null; set: (b: Business) => void } {
  const [b, setB] = useState<Business | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  useEffect(() => {
    let alive = true;
    client.business().then((x) => { if (alive) setB(x); })
      .catch((e) => { if (alive) { setB(emptyBusiness()); setFailed(e instanceof EngineError ? e.reason : 'SERVER_ERROR'); } });
    return () => { alive = false; };
  }, []);
  return { b, failed, set: setB };
}

/** The stored logo as an <img> (owner-only path: fetched with the login header). */
export function BusinessLogo({ b, className }: { b: Business | null; className?: string }) {
  const { t } = useTranslation();
  const img = useEngineImage(logoUrl(client.logoPath(), b));
  return img.url ? <img className={className} src={img.url} alt={t('quote.settings.logoAlt')} draggable={false} data-logo="shown" /> : null;
}

const LABEL: Record<BusinessField, string> = {
  name: 'quote.settings.business', phone: 'quote.settings.bizPhone', email: 'quote.settings.bizEmail',
  address: 'quote.settings.bizAddress', tax_id: 'quote.settings.bizTaxId',
};
const INPUT: Record<BusinessField, { type: string; autoComplete: string; dir?: 'ltr' }> = {
  name: { type: 'text', autoComplete: 'organization' }, phone: { type: 'tel', autoComplete: 'tel', dir: 'ltr' },
  email: { type: 'email', autoComplete: 'email', dir: 'ltr' }, address: { type: 'text', autoComplete: 'street-address' },
  tax_id: { type: 'text', autoComplete: 'off', dir: 'ltr' },
};

/** Settings card. `deviceName`: the business name kept on this device by older versions (quote settings); it fills the
 * name field until the engine has one, and is saved there with the first change. */
export function BusinessCard({ deviceName }: { deviceName: string }) {
  const { t } = useTranslation();
  const { b, failed, set } = useBusiness();
  const [edit, setEdit] = useState<Record<BusinessField, string> | null>(null);
  const [state, setState] = useState<'idle' | 'saving' | 'saved'>('idle');
  const [err, setErr] = useState<string | null>(null);
  const file = useRef<HTMLInputElement>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const pending = useRef<() => void>(() => {});

  useEffect(() => {
    if (b && !edit) setEdit({ name: b.name || deviceName, phone: b.phone, email: b.email, address: b.address, tax_id: b.tax_id });
  }, [b]);
  useEffect(() => () => { if (timer.current) { clearTimeout(timer.current); pending.current(); } }, []);   // leaving: save now
  if (!b || !edit) return <div className="list-card"><span className="muted">{t('shell.loading')}</span></div>;

  function change(k: BusinessField, v: string) {
    const next = { ...edit!, [k]: v };
    setEdit(next);
    if (timer.current) clearTimeout(timer.current);
    const run = () => {
      timer.current = null;
      const patch = businessPatch(b!, next);
      if (!Object.keys(patch).length) return;
      setState('saving'); setErr(null);
      client.updateBusiness(patch).then((x) => { set(x); setState('saved'); })
        .catch((e) => { setState('idle'); setErr(e instanceof EngineError ? e.reason : 'SERVER_ERROR'); });
    };
    pending.current = run;
    timer.current = setTimeout(run, SAVE_AFTER_MS);
  }

  async function pick(f: File | undefined) {
    if (!f) return;
    setErr(null);
    const bad = logoFileProblem(f.size, f.type);
    if (bad) { setErr(bad); return; }
    setState('saving');
    try {
      set(await client.uploadLogo(new Uint8Array(await f.arrayBuffer()), f.type || 'application/octet-stream'));
      setState('saved');
    } catch (e) { setState('idle'); setErr(e instanceof EngineError ? e.reason : 'SERVER_ERROR'); }
  }

  async function removeLogo() {
    setErr(null); setState('saving');
    try { set(await client.deleteLogo()); setState('saved'); }
    catch (e) { setState('idle'); setErr(e instanceof EngineError ? e.reason : 'SERVER_ERROR'); }
  }

  return (
    <div className="list-card biz" data-biz-state={state}>
      <div className="frow"><span className="t muted">{t('quote.settings.bizNote')}</span>
        <div className="ctl">
          {state === 'saving' && <span className="chip" data-biz-save="saving">{t('quote.settings.bizSaving')}</span>}
          {state === 'saved' && <span className="chip chip-ok" data-biz-save="saved">{t('quote.settings.bizSaved')}</span>}
        </div>
      </div>
      {(err ?? failed) && <ReasonBanner r={{ reason: (err ?? failed)! }} />}
      {BUSINESS_FIELDS.map((k) => (
        <div key={k} className="frow"><span className="t">{t(LABEL[k])}</span>
          <div className="ctl"><input className="input" aria-label={t(LABEL[k])} value={edit[k]} maxLength={BUSINESS_MAX[k]}
            type={INPUT[k].type} autoComplete={INPUT[k].autoComplete} dir={INPUT[k].dir} onChange={(e) => change(k, e.target.value)} /></div>
        </div>
      ))}
      <div className="frow" style={{ alignItems: 'start' }}><span className="t">{t('quote.settings.logo')}</span>
        <div className="ctl vstack" style={{ gap: 8 }}>
          <BusinessLogo b={b} className="biz-logo" />
          <div className="hstack">
            <button type="button" className="btn btn-outline" disabled={state === 'saving'} onClick={() => file.current?.click()}>
              <ImagePlus size={18} />{t(b.has_logo ? 'quote.settings.logoReplace' : 'quote.settings.logoAdd')}</button>
            {b.has_logo && <button type="button" className="btn btn-outline" disabled={state === 'saving'} onClick={() => void removeLogo()}>
              <Trash2 size={18} />{t('quote.settings.logoRemove')}</button>}
          </div>
          <span className="muted" style={{ fontSize: 'var(--fs-label)' }}>{t('quote.settings.logoNote')}</span>
          <input ref={file} type="file" accept="image/png,image/jpeg,image/heic,image/heif" hidden data-logo-input
            onChange={(e) => { void pick(e.target.files?.[0]); e.target.value = ''; }} />
        </div>
      </div>
    </div>
  );
}
