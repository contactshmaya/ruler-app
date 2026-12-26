// T-122 (D-276 b, KTU lessons § Adopt 3): the carpenter's slim bottom bar on the map, preview and quote screens:
// how many fronts the quote uses (the quote's own "{{n}} fronts in the quote" text) and one tap to the list.
// Not on a sideways phone (pland): the picture gets that room, and the quote keeps its two slim bars there (T-048 r3).
// The number comes from the job's quote store (the same maps and kitchen the quote screens read; core summaryCount).
import { useEffect } from 'react';
import { useTranslation } from 'react-i18next';
import { useStore } from 'zustand';
import { ChevronRight, ListChecks } from 'lucide-react';
import { go, showQuoteList } from '../../adapters/nav';
import type { QuoteStep } from '../../core/quoteFlow';
import { summaryCount } from '../../core/summary';
import { quoteStore } from '../quote/deps';
import { defaultTexts } from '../quote/common';

/** `load`: this screen opens the job's quote itself (map, preview); the quote screens already did. `listStep`: the quote
 * step that holds the list (the measurer's is "measure"); `here`: that step is on screen, so a tap scrolls to it. */
/** `dark`: the map editor's bar; not on a phone there (the editor keeps its photo-first share of the screen, T-048). */
export function SummaryBar({ job, dark = false, load = false, listStep = 'price', here = false }:
  { job: string; dark?: boolean; load?: boolean; listStep?: QuoteStep; here?: boolean }) {
  const { t } = useTranslation();
  const mine = useStore(quoteStore, (x) => x.job === job && !!x.quote);
  const maps = useStore(quoteStore, (x) => x.maps);
  const kitchen = useStore(quoteStore, (x) => x.kitchen);
  useEffect(() => { if (load) void quoteStore.getState().openJob(job, defaultTexts(t)); }, [job, load]);   // eslint-disable-line react-hooks/exhaustive-deps
  const n = mine ? summaryCount(maps, kitchen) : null;
  const open = () => { if (!(here && showQuoteList())) go({ name: 'quote', job, step: listStep }); };
  return (
    <nav aria-label={t('shell.summary.label')} data-summary-bar="" data-count={n ?? undefined}
      className={`sumbar no-print no-select shrink-0 border-t pland:hidden ${dark ? 'phone:hidden border-slate-700 bg-slate-800 text-slate-100' : 'border-[#CFCBC2] bg-white text-[#1B1A18]'}`}
      style={{ paddingBottom: 'env(safe-area-inset-bottom)' }}>
      <button type="button" onClick={open} data-testid="summary-open"
        className="flex min-h-11 w-full items-center gap-2 px-4 text-start text-sm">
        <ListChecks size={18} aria-hidden="true" className="shrink-0" />
        <span className="min-w-0 truncate font-semibold" data-testid="summary-count">{n !== null ? t('quote.price.inQuote', { n }) : t('shell.loading')}</span>
        <span className={`ms-auto shrink-0 font-medium ${dark ? 'text-sky-300' : 'text-[#1F4FBF]'}`}>{t('shell.summary.list')}</span>
        <ChevronRight size={18} aria-hidden="true" className={`rtl-flip shrink-0 ${dark ? 'text-sky-300' : 'text-[#1F4FBF]'}`} />
      </button>
    </nav>
  );
}
