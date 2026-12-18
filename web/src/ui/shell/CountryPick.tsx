// T-018: the account's country, asked once when the account has none (first sign-in). The browser's languages give the
// default (core/locale.ts guessCountry); one tap on Continue confirms it. Dates, new quotes and the PDF
// paper follow the country; the app language stays separate. No prices or amounts here (D-146: a measurer may see it).
import { useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Check } from 'lucide-react';
import { deviceLocales } from '../../adapters/locale';
import { formatDay } from '../../core/dates';
import { COUNTRIES, guessCountry, localeFor, type Country } from '../../core/locale';
import { shellStore } from './deps';
import { ReasonBanner, TopBar } from './parts';

/** The country list with an example date and paper per country (shared with the settings screen). */
export function CountryChoice({ value, onChange, disabled }: { value: Country; onChange: (c: Country) => void; disabled?: boolean }) {
  const { t } = useTranslation();
  const today = useMemo(() => new Date(), []);
  return (
    <div className="list country-list" role="radiogroup" aria-label={t('shell.country.label')}>
      {COUNTRIES.map((c) => (
        <button key={c} type="button" role="radio" aria-checked={c === value} className={`li${c === value ? ' on' : ''}`}
          disabled={disabled} onClick={() => onChange(c)} data-country={c}>
          <span className="vstack" style={{ gap: 2, minWidth: 0 }}>
            <span className="t">{t(`shell.country.names.${c}`)}</span>
            <span className="s"><bdi>{t('shell.country.example', { d: formatDay(today, c), paper: t(`shell.country.paper.${localeFor(c).paper}`) })}</bdi></span>
          </span>
          <span className="spacer" />
          {c === value && <Check size={22} aria-hidden />}
        </button>
      ))}
    </div>
  );
}

export default function CountryPick() {
  const { t } = useTranslation();
  const [c, setC] = useState<Country>(() => guessCountry(deviceLocales()));
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  async function confirm() {
    setBusy(true); setErr(null);
    const reason = await shellStore.getState().setCountry(c);
    setBusy(false);
    if (reason) setErr(reason);
  }
  return (
    <>
      <TopBar title={t('app.name')} screen="country" />
      <div className="content">
        <div className="card vstack login country-pick">
          <h2>{t('shell.country.title')}</h2>
          <p className="muted">{t('shell.country.sub')}</p>
          <CountryChoice value={c} onChange={setC} disabled={busy} />
          {err && <ReasonBanner r={{ reason: err, resetsAt: null }} />}
          <button type="button" className="btn btn-primary btn-lg" disabled={busy} onClick={() => void confirm()}>
            {busy ? t('shell.country.saving') : t('shell.country.confirm')}</button>
        </div>
      </div>
    </>
  );
}
