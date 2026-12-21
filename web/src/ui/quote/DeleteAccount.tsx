// T-030 (app-CLAUDE §6 "Delete account and data in settings from day one", privacy B1): the settings button and its
// confirm. Two steps: the red outline button opens the confirm, which says what is deleted (server and this device)
// and that it can't be undone; the red button works only after the "I understand" tick. A refusal shows its exact
// reason and that nothing was deleted (core/account.ts). The logic and the wiring live in core/account.ts + deps.ts.
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Trash2 } from 'lucide-react';
import type { ReasonLike } from '../../core/shell';
import { shellStore } from '../shell/deps';
import { ReasonBanner } from '../shell/parts';
import { deleteAccountHere } from './deps';

export default function DeleteAccount() {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const [sure, setSure] = useState(false);
  const [busy, setBusy] = useState(false);
  const [refusal, setRefusal] = useState<ReasonLike | null>(null);

  function close() { setOpen(false); setSure(false); setRefusal(null); }
  async function run() {
    setBusy(true); setRefusal(null);
    const r = await deleteAccountHere();
    setBusy(false);
    // the login ended: the shell goes back to the login screen, which says what was deleted
    if (r.ok) shellStore.getState().setLoginNote({ info: r.deviceCleared ? 'deleted' : 'deletedDeviceLeft' });
    else setRefusal(r.refusal);
  }

  return (
    <>
      <div className="frow">
        <button type="button" className="btn btn-danger-outline" data-account="delete" onClick={() => setOpen(true)}>
          <Trash2 size={18} />{t('account.delete')}</button>
      </div>
      {open && (
        <div className="scrim" role="alertdialog" aria-modal="true" aria-labelledby="del-account-t" aria-describedby="del-account-d" data-confirm="account">
          <div className="dialog">
            <h2 id="del-account-t">{t('account.confirmTitle')}</h2>
            <div id="del-account-d" className="vstack" style={{ gap: 8 }}>
              <p style={{ margin: 0 }}>{t('account.confirmServer')}</p>
              <p style={{ margin: 0 }}>{t('account.confirmDevice')}</p>
              <p style={{ margin: 0 }}><strong>{t('account.confirmFinal')}</strong></p>
            </div>
            <label className="check"><input type="checkbox" checked={sure} disabled={busy} onChange={(e) => setSure(e.target.checked)} />
              {t('account.understand')}</label>
            {refusal && <ReasonBanner r={refusal}><span>{t('account.notDeleted')}</span></ReasonBanner>}
            <div className="hstack" style={{ justifyContent: 'flex-end', flexWrap: 'wrap' }}>
              <button type="button" className="btn btn-outline" autoFocus disabled={busy} onClick={close}>{t('jobData.cancel')}</button>
              <button type="button" className="btn btn-danger" data-account="confirm" disabled={!sure || busy} onClick={() => void run()}>
                {busy ? <><span className="spin" /> {t('jobData.deleting')}</> : t('account.yes')}</button>
            </div>
          </div>
        </div>
      )}
    </>
  );
}
