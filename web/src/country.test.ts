// T-018 screens (source checks, as shell.test.ts / quote.test.ts do): the first-sign-in country pick, the settings row,
// money screens in the quote's own currency, dates by country, and no money on the country screen or in measurer mode.
// @ts-expect-error -- no Node types in this web project; vitest runs in Node (CSS imports are empty there)
import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
import he from '../messages/he.json';
import en from '../messages/en.json';

const ui = import.meta.glob(['./ui/**/*.tsx', './ui/**/*.ts'], { query: '?raw', import: 'default', eager: true }) as Record<string, string>;
const src = (f: string) => ui[f]!;

describe('account country (T-018)', () => {
  it('the shell reads the account first and asks for a missing country once', () => {
    const shell = src('./ui/shell/Shell.tsx');
    expect(shell).toMatch(/account === 'idle' \? <div className="content muted">\{t\('shell\.loading'\)\}<\/div>/);
    expect(shell).toMatch(/account === 'ready' && !country \? <CountryPick \/>/);
    expect(shell.indexOf('<CountryPick />')).toBeLessThan(shell.indexOf('<CodeSetup'));
    expect(shell).toMatch(/country: null, account: 'idle'/);                     // logout: nothing of that login stays
  });

  it('the pick defaults from the browser and confirms with one tap; it shows no money (D-146)', () => {
    const pick = src('./ui/shell/CountryPick.tsx');
    expect(pick).toMatch(/useState<Country>\(\(\) => guessCountry\(deviceLocales\(\)\)\)/);
    expect(pick).toMatch(/onClick=\{\(\) => void confirm\(\)\}/);
    expect(pick).toMatch(/setCountry\(c\)/);
    expect(pick).not.toMatch(/shell\.country\.sub/);                          // T-019 owner-eye 1: question + choices only
    for (const m of [he, en]) expect('sub' in m.shell.country).toBe(false);
    for (const bad of ['currency', 'sign(', 'money', 'USD', 'ILS']) expect(pick.includes(bad), bad).toBe(false);
  });

  it('settings change the country through the engine; new quotes take the currency', () => {
    const s = src('./ui/quote/Settings.tsx');
    expect(s).toMatch(/shellStore\.getState\(\)\.setCountry\(c\)/);
    expect(s).toMatch(/save\(\{ currency: localeFor\(c\)\.currency \}\)/);
    expect(s).toMatch(/t\('quote\.settings\.countryNote'/);
    // T-019 owner-eye 3: the currency's name in the screen's language, no Latin code inside Hebrew
    expect(s).toMatch(/quote\.settings\.currencyName\.\$\{s\.currency\}/);
    expect(he.quote.settings.currencyName).toEqual({ USD: 'דולרים', ILS: 'שקלים' });
    // T-020 r2 (owner-eye 4): the line names the units too ({{units}}: «מ״מ ומ״ר» / «אינץ' ורגל²») – still no Latin
    expect(he.quote.settings.countryNote.replace('{{cur}}', '').replace('{{units}}', '')).not.toMatch(/[A-Za-z]/);
    expect(Object.values(he.quote.settings.countryUnits).join(' ')).not.toMatch(/[A-Za-z]/);
  });

  it('money screens show the quote\'s own currency, never the account\'s current one', () => {
    for (const f of ['./ui/quote/Estimate.tsx', './ui/quote/Price.tsx', './ui/quote/Simple.tsx']) {
      expect(src(f), f).toMatch(/const cur = quoteCurrency\(q\);/);
      expect(src(f), f).not.toMatch(/s\.currency/);
    }
  });

  it('dates follow the account country on every screen and in the PDF request', () => {
    const c = src('./ui/quote/common.tsx');
    expect(c).toMatch(/date: \(iso: string\) => `\\u2066\$\{formatDateTime\(iso, country\)\}\\u2069`/);   // T-019: LTR isolate in RTL
    expect(c).toMatch(/day: \(d: Date\) => formatDay\(d, country\)/);
    expect(src('./ui/shell/Jobs.tsx')).toMatch(/formatDay\(new Date\(iso\), country\)/);
    expect(src('./ui/quote/Elevation.tsx')).toMatch(/client\.elevationPdf\(pm\.photo, lang, country \?\? shellStore\.getState\(\)\.country\)/);
    expect(src('./ui/quote/QuoteRoute.tsx')).toMatch(/<Elevation [^>]*country=\{quoteCountry\(jq\.q\)\}/);
  });

  it('T-019 tax display: core decides; the customer estimate hides a 0 % or not-set row, carpenter screens show the note', () => {
    const est = src('./ui/quote/Estimate.tsx');
    expect(est).toMatch(/\{taxDisplay\(view\.tax, qc\)\.customerRow && <Row/);
    expect(est).toMatch(/beforeTaxText\(t, taxDisplay\(view\.tax, qc\), tax\)/);
    expect(est).not.toMatch(/SetTaxRateNote/);                                  // never on the customer's page
    expect(est).toMatch(/@page \{ size: \$\{localeFor\(qc\)\.paper === 'letter' \? 'letter' : 'A4'\}; margin: /);   // T-116 r2: then the margins and the page-number footer
    expect(est).toMatch(/customerRow && <Row k=\{taxRowText\(t, view\.tax, tax\)\}/);
    // T-019 r6: the Subtotal only beside a tax row (owner-eye F2), on the estimate and the Price screen's preview (Vera #2)
    expect(est).toMatch(/\{taxDisplay\(view\.tax, qc\)\.customerSubtotal && <Row cls="sub"/);
    const price = src('./ui/quote/Price.tsx');
    expect(price).toMatch(/\{taxDisplay\(cust\.tax, qc\)\.customerSubtotal && <Row cls="sub"/);
    expect(price).toMatch(/\{taxDisplay\(cust\.tax, qc\)\.customerRow && <Row k=\{taxRowText\(t, cust\.tax, tax\)\}/);
    // T-019 r10 (D-163): "Tax not included" right under the total on the estimate and in the preview
    expect(est).toMatch(/v=\{f\.money\(view\.total, cur\)\} \/>\s*<TaxNotIncludedRow d=\{taxDisplay\(view\.tax, qc\)\} tax=\{tax\} \/>/);
    expect(price).toMatch(/v=\{f\.money\(cust\.total, cur\)\} \/>\s*<TaxNotIncludedRow d=\{taxDisplay\(cust\.tax, qc\)\} tax=\{tax\} \/>/);
    expect(en.quote.estimate.taxNotIncluded).toBe('Tax not included');
    expect(he.quote.estimate.taxNotIncluded).toBe('לא כולל {{tax}}');   // r11: one pattern for both countries
    expect(he.quote.estimate.vatNotIncluded).toBe('לא כולל {{tax}}');
    expect(css('./ui/quote/quote.css')).toMatch(/@media screen \{ \.shell \.ledger \.tax-not-included td \{ font-size: 13px; \} \}/);
    // T-019 r6 (owner-eye F1): the settings tax heading names the account's kind of tax
    expect(src('./ui/quote/Settings.tsx')).toMatch(/t\(localeFor\(country\)\.tax\.kind === 'sales' \? 'quote\.settings\.taxPaySales' : 'quote\.settings\.taxPay'\)/);
    expect(he.quote.settings.taxPaySales).toContain('מס מכירה');
    expect(he.quote.settings.taxPaySales).not.toContain('מע״מ');
    expect(he.quote.settings.taxPay).toContain('מע״מ');
    expect(en.quote.settings.taxPaySales).toContain('Sales tax');
    expect(src('./ui/quote/Settings.tsx')).toMatch(/<SetTaxRateNote d=\{taxDisplay\(s\.tax, country\)\} tax=\{s\.tax\.label\} \/>/);
    for (const f of ['./ui/quote/Price.tsx', './ui/quote/Simple.tsx']) {
      expect(src(f), f).toMatch(/<SetTaxRateNote d=\{[^}]*\} tax=\{/);
      expect(src(f), f).toMatch(/<Row k=\{taxRowText\(t, /);              // T-019 r5: "Sales tax (not set)", never "null%"
      expect(src(f), f).not.toMatch(/t\('quote\.price\.l\.tax(Incl)?', \{/);
      expect(src(f), f).toMatch(/beforeTaxText\(t, /);
      expect(src(f), f).toMatch(/useFmt\(qc\)/);
    }
    expect(src('./ui/quote/Measure.tsx')).toMatch(/useFmt\(quoteCountry\(q\)\)/);
    for (const m of [he, en] as { quote: { price: { subtotal: string; setTaxRate: string; l: { subtotal: string } } } }[]) {
      expect(m.quote.price.l.subtotal.length * m.quote.price.subtotal.length * m.quote.price.setTaxRate.length).toBeGreaterThan(0);
    }
    expect(en.quote.price.l.subtotal).toBe('Subtotal');
    // T-019 r5 (CTO 12-18): the exact US wording; the Hebrew twin says «אחוז»; a VAT country's twin names its tax
    expect(en.quote.price.setTaxRate).toBe('Set your sales tax rate (0% if none)');
    expect(he.quote.price.setTaxRate).toContain('אחוז');
    expect(he.quote.price.setTaxRate).toContain('0%');
    for (const m of [he, en] as { quote: { price: { setVatRate: string; l: { taxNotSet: string } } } }[]) {
      expect(m.quote.price.setVatRate).toContain('{{tax}}');
      expect(m.quote.price.l.taxNotSet).toContain('{{tax}}');
    }
    const common = src('./ui/quote/common.tsx');
    expect(common).toMatch(/tax\.ratePct === null \? t\('quote\.price\.l\.taxNotSet'/);
    expect(common).toMatch(/d\.setRateNote === 'sales' \? t\('quote\.price\.setTaxRate'\) : t\('quote\.price\.setVatRate', \{ tax \}\)/);
  });

  it('measurer screens still show no currency', () => {
    for (const f of ['./ui/quote/Measure.tsx', './ui/quote/Openings.tsx', './ui/quote/OpeningsPanel.tsx']) {
      expect(/currency|quoteCurrency|\.sign\(/.test(src(f)), f).toBe(false);
    }
  });

  it('country names and texts in both languages; the US sales-tax default', () => {
    for (const m of [he, en] as { shell: { country: { names: Record<string, string>; title: string } }; quote: { defaults: { salesTax: string } } }[]) {
      expect(Object.keys(m.shell.country.names)).toEqual(['US', 'IL']);
      expect(m.shell.country.title.length).toBeGreaterThan(0);
      expect(m.quote.defaults.salesTax.length).toBeGreaterThan(0);
    }
  });
});

const css = (f: string): string => readFileSync(new URL(f, import.meta.url), 'utf8');

describe('printed quote and the tax-rate field (T-019 r3)', () => {
  it('print hides the app chrome whatever order the sheets load in, keeps cards whole and prints the signature box', () => {
    const q = css('./ui/quote/quote.css');
    const print = q.slice(q.indexOf('@media print'));
    for (const c of ['.topbar', '.actionbar', '.stepper', '.qflow', '.scrim', '.toast', '.no-print'])
      expect(print).toContain(`html body .shell ${c}`);
    expect(print).toMatch(/html body \.shell \.card,[^{]*\{ break-inside: avoid; page-break-inside: avoid; \}/);
    expect(print).toMatch(/html body \.shell \.sigpad \.hint \{ display: none; \}/);
    // T-108: printed figures in the font's normal digits (Inter's tabular digits reach the PDF as Private Use Area)
    expect(print).toMatch(/html body \.shell \.quote-screen \* \{ font-variant-numeric: normal; \}/);
    const est = src('./ui/quote/Estimate.tsx');
    expect(est).toMatch(/className="card elev-link no-print"/);                   // the screen-only link
    expect(est).toMatch(/btn-block no-print"[^>]*onClick=\{sign\}/);             // the sign button; the pad itself prints
    expect(est).toMatch(/<SignaturePad /);
    // the language button and Feedback live only in the top bar, which print hides
    const parts = src('./ui/shell/parts.tsx');
    expect(parts).toMatch(/<header className=\{`topbar /);
  });

  it('both tax-rate boxes go through the checked field; its messages exist in both languages', () => {
    for (const f of ['./ui/quote/Settings.tsx', './ui/quote/Simple.tsx']) {
      expect(src(f)).toMatch(/<TaxRateField /);
      expect(src(f)).not.toMatch(/<NumField label=\{t\('quote\.(settings|simple)\.taxRate'/);
    }
    const common = src('./ui/quote/common.tsx');
    expect(common).toMatch(/const r = taxRateOf\(v\);/);
    expect(common).toMatch(/if \(r\.ok\) onChange\(r\.ratePct\);/);           // a negative rate is never passed on
    expect(common).toMatch(/const shown = \(v: number \| null\) => \(v === null \? '' : String\(v\)\);/);   // r5: not set = a blank box
    expect(common).toMatch(/role="alert" data-error=\{err\}/);
    expect(common).toMatch(/<input aria-label=\{label\} inputMode="decimal" dir="ltr" value=\{text\}/);   // T-019 r8: "-3" reads right in Hebrew
    // T-019 r7: the error line never moves the boxes beside the rate (its own flex line under them)
    const shell = css('./ui/shell/shell.css');
    expect(shell).toMatch(/\.shell \.tax-rate \{ display: contents; \}/);
    expect(shell).toMatch(/\.shell \.tax-rate \.field-err \{ flex-basis: 100%; order: 99; \}/);
    // T-019 r7: the plainer Hebrew word for the rate («אחוז»), no «שיעור» left
    expect(JSON.stringify(he)).not.toContain('שיעור');
    expect([he.quote.settings.taxRate, he.quote.simple.taxRate, he.quote.settings.taxRateErr.TAX_RATE_NEGATIVE].every((x) => x.includes('אחוז'))).toBe(true);
    for (const m of [en, he]) {
      expect(m.quote.settings.taxRateErr.TAX_RATE_NEGATIVE).toBeTruthy();
      expect(m.quote.settings.taxRateErr.TAX_RATE_INVALID).toBeTruthy();
    }
  });
});

describe('settings save chip (T-019 r4)', () => {
  it('shows the store\'s real state, never a fixed "Saved"', () => {
    const set = src('./ui/quote/Settings.tsx');
    expect(set).toMatch(/const chip = useStore\(quoteStore, \(x\) => saveChip\(x\.saveState, x\.invalidFields\)\);/);
    expect(set).toMatch(/\{chip === 'saved' && <span className="chip chip-ok/);
    expect(set).not.toMatch(/^\s*<span className="chip chip-ok[^>]*><Check size=\{16\} \/>\{t\('quote\.settings\.saved'\)\}/m);
    for (const k of ['saving', 'invalid', 'failed']) expect(set).toContain(`t('quote.settings.saveState.${k}')`);
    expect(set).toMatch(/<TaxRateField field=\{TAX_FIELD\.settings\}/);
    expect(src('./ui/quote/Simple.tsx')).toMatch(/<TaxRateField field=\{TAX_FIELD\.job\}/);
    expect(src('./ui/quote/common.tsx')).toMatch(/setFieldInvalid\(field, !!err\)/);
  });
});
