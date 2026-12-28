// One photo's map in the existing editor (carpenter version, D-97), loaded from and saved to the cloud engine.
import { useEffect, useMemo, useState } from 'react';
import { useStore } from 'zustand';
import { useTranslation } from 'react-i18next';
import { Eye } from 'lucide-react';
import { saveFeedback } from '../../adapters/feedback';
import { go } from '../../adapters/nav';
import { createCloudEditorApi } from '../../core/cloudEditor';
import { featuresOf } from '../../core/edition';
import { createEditorStore, whenLanded } from '../../core/store';
import { editorNumbers } from '../../core/kitchen';
import { EditorScreen } from '../App';
import { client, shellStore } from './deps';
import { useEngineImage } from './parts';
import { SummaryBar } from './SummaryBar';
import { quoteStore } from '../quote/deps';

export default function EditorRoute({ job, photo }: { job: string; photo: string }) {
  const { t } = useTranslation();
  const img = useEngineImage(client.photoImagePath(photo));
  const [ready, setReady] = useState(false);
  const n = (shellStore.getState().project?.photos.findIndex((p) => p.photo_id === photo) ?? -1) + 1;

  const ed = useMemo(() => {
    const api = createCloudEditorApi({ client, photoUrl: () => img.url ?? '', feedback: saveFeedback });
    const store = createEditorStore(api, undefined, { preciseFor: featuresOf('carpenter').preciseFor });
    return { api, store };
    // one editor per photo and work image (the image URL is fixed once loaded)
  }, [photo, img.url]);

  useEffect(() => {
    if (!img.url) return;
    let alive = true;
    void (async () => {
      ed.api.photos.splice(0, ed.api.photos.length, photo);
      await ed.store.getState().loadKitchens();
      await ed.store.getState().open(photo, 'agent');
      if (alive) setReady(true);
    })();
    return () => { alive = false; };
  }, [ed, img.url, photo]);

  // T-122: the bottom bar counts the map as it is being edited: each change reaches the job's quote store (as the
  // quote's Openings / Drawing tabs do), so the number follows at once; the next open reads the saved maps again
  useEffect(() => ed.store.subscribe((st, prev) => {
    // T-155 r2: with the save's landing: the kitchen screen opened right after an edit keeps it until the engine has it
    if (st.map && st.map !== prev.map && quoteStore.getState().job === job) quoteStore.getState().setMap(photo, st.map, whenLanded(ed.store));
  }), [ed, job, photo]);

  // T-137: the fronts are named by the job kitchen's numbers – the same as the kitchen view, the quote and the PDF;
  // until the job's kitchen is read, the numbers a new kitchen of this photo gives (the editor's own fallback)
  const kitchen = useStore(quoteStore, (x) => (x.job === job && x.kitchen?.order.includes(photo) ? x.kitchen : null));
  const codes = useStore(quoteStore, (x) => (x.job === job ? x.maps.find((m) => m.photo === photo)?.codes : undefined));
  const map = useStore(ed.store, (x) => x.map);
  const numbers = useMemo(() => (kitchen ? editorNumbers(map, photo, kitchen, codes) : undefined), [kitchen, map, photo, codes]);

  const back = () => {
    // the map version changed: the processing screen reads it again on open
    go({ name: 'processing', job });
  };

  if (!img.url || !ready) {
    return (
      <div className="flex h-full items-center justify-center bg-[#262626] text-slate-200">
        {img.failed ? t('reason.ENGINE_DOWN') : <span>{t('shell.loading')}</span>}
      </div>
    );
  }
  return (
    <EditorScreen api={ed.api} store={ed.store} edition="carpenter" onBack={back} numbers={numbers}
      title={n > 0 ? t('shell.photo', { n }) : t('shell.steps.map')}
      extra={<button type="button" className="flex min-h-11 min-w-11 items-center justify-center gap-1.5 rounded-lg bg-blue-700 px-3 text-sm font-medium text-white"
        onClick={() => go({ name: 'preview', job, photo })}><Eye size={18} /><span>{t('shell.steps.preview')}</span></button>}
      footer={<SummaryBar job={job} dark load />} />
  );
}
