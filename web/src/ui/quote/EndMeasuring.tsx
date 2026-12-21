// "End measuring" (D-131, D-146, T-016c): the only way out of measurer mode while logged in. It always asks for the
// carpenter's code (mode "pin", also when the price screen only asks for a confirm); a plain confirm never ends it.
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { LockOpen } from 'lucide-react';
import Gate from './Gate';
import { endMeasurer } from './measurer';

export default function EndMeasuring({ onEnded }: { onEnded?: () => void }) {
  const { t } = useTranslation();
  const [ask, setAsk] = useState(false);
  return (
    <>
      <button type="button" className="btn btn-outline" aria-label={t('quote.measurer.end')} onClick={() => setAsk(true)}>
        <LockOpen size={20} /><span className="hide-phone">{t('quote.measurer.end')}</span></button>
      {ask && <Gate mode="pin" onCancel={() => setAsk(false)}
        onOpen={(how) => { if (how !== 'pin') return; setAsk(false); endMeasurer(); onEnded?.(); }} />}
    </>
  );
}
