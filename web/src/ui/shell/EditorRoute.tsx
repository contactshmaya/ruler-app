// One photo's map in the existing editor (carpenter version, D-97), loaded from and saved to the cloud engine.
import { useEffect, useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Eye } from 'lucide-react';
import { saveFeedback } from '../../adapters/feedback';
import { go } from '../../adapters/nav';
import { createCloudEditorApi } from '../../core/cloudEditor';
import { featuresOf } from '../../core/edition';
import { createEditorStore } from '../../core/store';
import { mmPerPx, photoSizes, type PhotoScale } from '../../core/quoteFlow';
import type { MapSpec } from '../../core/schema';
import { quoteBackend } from '../quote/deps';
import { EditorScreen } from '../App';
import { client, shellStore } from './deps';
import { useEngineImage } from './parts';

export default function EditorRoute({ job, photo }: { job: string; photo: string }) {
  const { t } = useTranslation();
  const img = useEngineImage(client.photoImagePath(photo));
  const [ready, setReady] = useState(false);
  // elevation (b): the photo's scale from the job's quote, when set (Openings mode shows sizes and cup positions)
  const [scale, setScale] = useState<PhotoScale | null>(null);
  useEffect(() => {
    let alive = true;
    void quoteBackend.loadJob(job).then((q) => { if (alive) setScale(q?.scales[photo] ?? null); }).catch(() => {});
    return () => { alive = false; };
  }, [job, photo]);
  const scaleFor = useMemo(() => (scale ? (m: MapSpec) => mmPerPx(m, scale) : undefined), [scale]);
  const sizesFor = useMemo(() => (scale ? (m: MapSpec) => photoSizes(photo, m, scale) : undefined), [scale, photo]);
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
    <EditorScreen api={ed.api} store={ed.store} edition="carpenter" onBack={back} scaleFor={scaleFor} sizesFor={sizesFor}
      title={n > 0 ? t('shell.photo', { n }) : t('shell.steps.map')}
      extra={<button type="button" className="flex min-h-11 items-center gap-1.5 rounded-lg bg-blue-700 px-3 text-sm font-medium text-white"
        onClick={() => go({ name: 'preview', job, photo })}><Eye size={18} />{t('shell.steps.preview')}</button>} />
  );
}
