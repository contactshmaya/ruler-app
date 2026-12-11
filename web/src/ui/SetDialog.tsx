// D-84 (owner 2026-12-11): one editor, any folder. Browse the PC's folders (names and photo / map counts only, from
// the local engine server) and open one as the set. Drawing only; the folder list comes from core's Api.
import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { Api, FolderList } from '../core/api';

interface Props {
  api: Api;
  current: string | null;
  recent: string[];
  onOpen(path: string): Promise<boolean>;
  onClose(): void;
}

export default function SetDialog({ api, current, recent, onOpen, onClose }: Props) {
  const { t } = useTranslation();
  const [list, setList] = useState<FolderList | null>(null);
  const [error, setError] = useState(false);
  const [busy, setBusy] = useState(false);

  async function go(path: string) {
    setError(false);
    try {
      setList(await api.browse(path));
    } catch {
      setError(true);
    }
  }
  useEffect(() => { void go(current ?? ''); }, []);    // eslint-disable-line react-hooks/exhaustive-deps

  async function open(path: string) {
    setBusy(true);
    const ok = await onOpen(path);
    setBusy(false);
    if (ok) onClose();
  }

  const counts = (p: number, m: number) => t('set.counts', { photos: p, maps: m });
  const row = 'flex min-h-11 w-full items-center justify-between gap-2 rounded-lg px-2 text-start';
  return (
    <div className="absolute inset-0 z-20 flex items-center justify-center bg-black/60" onClick={onClose}>
      <div className="flex max-h-[90dvh] w-[40rem] max-w-[96vw] flex-col gap-2 rounded-xl bg-slate-800 p-4 text-sm"
        onClick={(e) => e.stopPropagation()}>
        <div className="text-base font-semibold">{t('set.title')}</div>
        <p className="text-xs text-slate-300">{t('set.hint')}</p>

        {recent.length > 0 && (
          <div className="flex flex-col gap-1">
            <div className="font-medium text-amber-300">{t('set.recent')}</div>
            {recent.map((r) => (
              <button key={r} type="button" disabled={busy} className={`${row} bg-slate-700`} onClick={() => void open(r)}>
                <span dir="ltr" className="truncate">{r}</span>
                {r === current && <span className="text-xs text-cyan-300">{t('set.isOpen')}</span>}
              </button>
            ))}
          </div>
        )}

        <div className="font-medium text-amber-300">{t('set.browse')}</div>
        <div className="flex items-center gap-2">
          <button type="button" className="min-h-11 rounded-lg bg-slate-700 px-3" disabled={!list || list.parent === null}
            onClick={() => list && list.parent !== null && void go(list.parent)}>{t('set.up')}</button>
          <span dir="ltr" className="flex-1 truncate text-slate-200">{list?.path || t('set.drives')}</span>
        </div>
        {error && <p className="text-red-300">{t('set.error')}</p>}
        <div className="flex min-h-40 flex-col gap-1 overflow-y-auto">
          {list?.dirs.length === 0 && <p className="text-slate-400">{t('set.noFolders')}</p>}
          {list?.dirs.map((d) => (
            <button key={d.path} type="button" className={`${row} hover:bg-slate-700`} onClick={() => void go(d.path)}>
              <span dir="ltr" className="truncate">📁 {d.name}</span>
              {(d.photos > 0 || d.maps > 0) && <span className="shrink-0 text-xs text-slate-300">{counts(d.photos, d.maps)}</span>}
            </button>
          ))}
        </div>
        <div className="flex items-center justify-end gap-2">
          {list?.path && <span className="me-auto text-xs text-slate-300">{counts(list.photos ?? 0, list.maps ?? 0)}</span>}
          <button type="button" className="min-h-11 rounded-lg bg-slate-700 px-3" onClick={onClose}>{t('help.close')}</button>
          <button type="button" className="min-h-11 rounded-lg bg-cyan-700 px-3 font-medium disabled:opacity-40"
            disabled={!list?.path || busy || !(list.photos || list.maps)} onClick={() => list && void open(list.path)}>
            {t('set.open')}
          </button>
        </div>
      </div>
    </div>
  );
}
