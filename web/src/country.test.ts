// T-018 screens (source checks, as shell.test.ts / quote.test.ts do): the first-sign-in country pick, the settings row,
// money screens in the quote's own currency, dates by country, and no money on the country screen or in measurer mode.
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
    for (const bad of ['currency', 'sign(', 'money', 'USD', 'ILS']) expect(pick.includes(bad), bad).toBe(false);
  });

  it('settings change the country through the engine; new quotes take the currency', () => {
    const s = src('./ui/quote/Settings.tsx');
    expect(s).toMatch(/shellStore\.getState\(\)\.setCountry\(c\)/);
    expect(s).toMatch(/save\(\{ currency: localeFor\(c\)\.currency \}\)/);
    expect(s).toMatch(/t\('quote\.settings\.countryNote'/);
  });

  it('money screens show the quote\'s own currency, never the account\'s current one', () => {
    for (const f of ['./ui/quote/Estimate.tsx', './ui/quote/Price.tsx', './ui/quote/Simple.tsx']) {
      expect(src(f), f).toMatch(/const cur = quoteCurrency\(q\);/);
      expect(src(f), f).not.toMatch(/s\.currency/);
    }
  });

  it('dates follow the account country on every screen and in the PDF request', () => {
    const c = src('./ui/quote/common.tsx');
    expect(c).toMatch(/date: \(iso: string\) => formatDateTime\(iso, country\)/);
    expect(c).toMatch(/day: \(d: Date\) => formatDay\(d, country\)/);
    expect(src('./ui/shell/Jobs.tsx')).toMatch(/formatDay\(new Date\(iso\), country\)/);
    expect(src('./ui/quote/Elevation.tsx')).toMatch(/client\.elevationPdf\(pm\.photo, lang, shellStore\.getState\(\)\.country\)/);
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
