// T-018: the account's country → locale (currency, dates, paper, units, default tax), dates per country (shared cases
// with the engine: schema/rules.cases.json "locale"), and a quote keeps the currency it was made in when the country
// changes. Fake engine client and in-memory backends; synthetic map only.
import { describe, expect, it } from 'vitest';
import cases from '../../../schema/rules.cases.json';
import { EngineError, type CloudClient, type Me, type Photo, type Project } from './cloud';
import { formatDateTime, formatDay } from './dates';
import { COUNTRIES, countryOfLang, DEFAULT_COUNTRY, guessCountry, isCountry, localeFor, type Country } from './locale';
import {
  emptySettings, HIDE_ZERO_TAX_FOR_CUSTOMER, LEGACY_CURRENCY, localizeSettings, openedQuote, quoteCountry, quoteCurrency,
  settingsForCountry, simpleQuote, taxDisplay, taxRateOf, taxRateOk,
  type DefaultTexts, type JobQuote, type QuoteSettings,
} from './quoteFlow';
import { createQuoteStore, type QuoteBackend } from './quoteStore';
import { createShellStore } from './shellStore';

const L = cases.locale;
const EN: DefaultTexts = { taxLabel: 'VAT', salesTaxLabel: 'Sales tax', payments: ['a', 'b', 'c'], exclusions: ['x'] };
const HE: DefaultTexts = { taxLabel: 'מע״מ', salesTaxLabel: 'מס מכירה', payments: ['א', 'ב', 'ג'], exclusions: ['ש'] };

describe('locale from the country (shared cases)', () => {
  it('derives currency, paper, units and the default tax', () => {
    expect(COUNTRIES).toEqual(['US', 'IL']);              // US first (D-157)
    expect(DEFAULT_COUNTRY).toBe('US');
    for (const c of L.derive) {
      expect(isCountry(c.country)).toBe(true);
      const l = localeFor(c.country as Country);
      expect([l.country, l.currency, l.paper, l.units, l.tax.kind, l.tax.ratePct])
        .toEqual([c.country, c.currency, c.paper, c.units, c.tax_kind, c.tax_rate_pct]);
    }
    expect(isCountry('GB')).toBe(false);
    expect(isCountry('toString')).toBe(false);
    expect(isCountry(null)).toBe(false);
  });

  it('dates follow the country, never the app language', () => {
    for (const c of L.dates) {
      const d = new Date(`${c.iso}T12:00:00Z`);
      expect(formatDay(d, c.country, 'UTC'), JSON.stringify(c)).toBe(c.day);
    }
    // a US account in Hebrew: US day and time; an Israeli one in English: Israeli
    expect(formatDateTime('2026-12-18T16:22:00Z', 'US', 'UTC')).toBe('12/18/2026, 4:22\u00a0PM');
    expect(formatDateTime('2026-12-18T16:22:00Z', 'IL', 'UTC')).toBe('18.12.2026, 16:22');
  });

  it('a language alone maps to its home country (no stored country)', () => {
    for (const c of L.lang_fallback) expect(countryOfLang(c.lang)).toBe(c.country);
    // the old language-keyed cases still hold through the same path
    for (const c of cases.dates) for (const lang of ['en', 'he'] as const) expect(formatDay(new Date(`${c.iso}T12:00:00Z`), lang, 'UTC')).toBe(c[lang]);
  });

  it('first sign-in default from the browser languages', () => {
    for (const c of L.guess) expect(guessCountry(c.browser), JSON.stringify(c.browser)).toBe(c.country);
  });
});

describe('quote settings per country', () => {
  it('new settings: IL in ILS with VAT 18 %, US in USD with sales tax (rate for the carpenter)', () => {
    const il = emptySettings(EN, 'IL'), us = emptySettings(EN, 'US');
    expect([il.currency, il.tax.label, il.tax.ratePct]).toEqual(['ILS', 'VAT', 18]);
    expect([us.currency, us.tax.label, us.tax.ratePct]).toEqual(['USD', 'Sales tax', 0]);
    expect(emptySettings(HE, 'US').tax.label).toBe('מס מכירה');                     // a US account in Hebrew
    expect(emptySettings({ ...EN, salesTaxLabel: undefined }, 'US').tax.label).toBe('VAT');
    expect(emptySettings(EN)).toEqual(il);                                          // no country: as before T-018
  });

  it('default tax labels change language but never VAT ↔ sales tax', () => {
    const all = [EN, HE];
    expect(localizeSettings(emptySettings(HE, 'US'), all, EN).tax.label).toBe('Sales tax');
    expect(localizeSettings(emptySettings(EN, 'IL'), all, HE).tax.label).toBe('מע״מ');
    expect(localizeSettings(emptySettings(EN, 'IL'), all, EN).tax.label).toBe('VAT');
  });

  it('a country change moves only the currency of new quotes; no number changes', () => {
    const s: QuoteSettings = { ...emptySettings(EN, 'IL'), minProfit: 500, materials: [{ id: 'm1', name: 'M', ratePerArea: 900 }] };
    const us = settingsForCountry(s, 'US');
    expect(us.currency).toBe('USD');
    expect({ ...us, currency: 'ILS' }).toEqual(s);
    expect(settingsForCountry(s, 'IL')).toBe(s);
  });

  it('a job quote keeps the currency it was made in', () => {
    expect(quoteCurrency(openedQuote(null, 'US'))).toBe('USD');                     // new: the account's now
    expect(quoteCountry(openedQuote(null, 'US'))).toBe('US');
    const old: JobQuote = { scales: {}, calc: {}, simple: { lines: [{ label: 'x', amount: 1000 }] }, measures: {} };
    expect(quoteCurrency(openedQuote(old, 'US'))).toBe(LEGACY_CURRENCY);            // made before T-018: ILS
    expect(quoteCountry(openedQuote(old, 'US'))).toBe('IL');                        // and Israeli dates, as today
    expect(openedQuote(old, 'US').simple).toEqual(old.simple);
    expect(quoteCurrency(openedQuote({ ...old, currency: 'USD' }, 'IL'))).toBe('USD');
    expect(quoteCountry(openedQuote({ ...old, currency: 'USD' }, 'IL'))).toBe('US');  // T-018 stamp: the country follows
    expect(quoteCountry(openedQuote({ ...old, currency: 'USD', country: 'US' }, 'IL'))).toBe('US');
    expect(quoteCurrency({ ...old })).toBe('ILS');
    expect(quoteCountry({ ...old })).toBe('IL');
  });
});

describe('tax display (T-019, tentative: one place in core)', () => {
  it('the customer never sees a 0 % tax row; the carpenter does, with a soft note for a US rate of 0', () => {
    expect(HIDE_ZERO_TAX_FOR_CUSTOMER).toBe(true);
    expect(taxDisplay({ mode: 'add', ratePct: 0 }, 'US')).toEqual({ customerRow: false, carpenterRow: true, subtotal: true, setRateNote: true });
    expect(taxDisplay({ mode: 'add', ratePct: 7.25 }, 'US')).toEqual({ customerRow: true, carpenterRow: true, subtotal: true, setRateNote: false });
    expect(taxDisplay({ mode: 'none', ratePct: 0 }, 'US')).toEqual({ customerRow: false, carpenterRow: false, subtotal: true, setRateNote: false });
    expect(taxDisplay({ mode: 'add', ratePct: 18 }, 'IL')).toEqual({ customerRow: true, carpenterRow: true, subtotal: false, setRateNote: false });
    expect(taxDisplay({ mode: 'included', ratePct: 0 }, 'IL')).toEqual({ customerRow: false, carpenterRow: true, subtotal: false, setRateNote: false });
  });
});

// ------------------------------------------------------------------ stores
const MAP = {
  lines: { T: [[0, 0], [1000, 0]], B: [[0, 400], [1000, 400]], L: [[0, 0], [0, 1000]], R: [[300, 0], [300, 1000]] },
  fronts: [{ id: 'D1', type: 'front', kind: 'door', sides: ['T', 'R', 'B', 'L'] }],
};
const photo = (id: string): Photo => ({ photo_id: id, project_id: 'j1', width: 1800, height: 1200, small_override: false, created_at: '' });

function quoteSetup() {
  const project = (id: string): Project => ({ project_id: id, job_number: 1, title: '', training_consent: false, created_at: '', photos: [photo(`${id}p`)] });
  const client = {
    project: async (id: string) => project(id),
    getMap: async (id: string) => ({ photo_id: id, version: 1, source: 'auto', saved_at: '', map: MAP }),
    elevation: async () => { throw new EngineError('ELEVATION_TOO_FEW', 422); },
  } as unknown as CloudClient;
  const data = new Map<string, unknown>();
  const backend: QuoteBackend = {
    loadSettings: async () => (data.get('s') as QuoteSettings) ?? null, saveSettings: async (s) => void data.set('s', s),
    loadJob: async (j) => (data.get(j) as JobQuote) ?? null, saveJob: async (j, q) => void data.set(j, q),
    hasPin: async () => false, setPin: async () => {}, checkPin: async () => ({ ok: true }), pinWait: async () => 0,
    clearPin: async () => {}, forgetJobs: async () => {},
  };
  const account: { country: Country | null } = { country: 'IL' };
  return { store: createQuoteStore({ client, backend, country: () => account.country }), data, account };
}

describe('quote store: the account country and existing quotes', () => {
  it('changing the country never changes an existing quote: its currency and money stay; only new quotes change', async () => {
    const { store, data, account } = quoteSetup();
    await store.getState().openJob('old', EN);
    expect(store.getState().settings!.currency).toBe('ILS');
    expect(store.getState().quote!.currency).toBe('ILS');
    await store.getState().update((q) => ({ ...q, simple: { lines: [{ label: 'Fronts', amount: 10000 }] } }));
    const before = structuredClone(data.get('old')) as JobQuote;
    const totalBefore = simpleQuote(store.getState().settings!, before.simple);

    account.country = 'US';                                                         // the carpenter moves the account
    await store.getState().openJob('old', EN);
    const q = store.getState().quote!;
    expect(quoteCurrency(q)).toBe('ILS');                                           // the old quote: still shekels
    expect(q.simple).toEqual(before.simple);                                        // same amounts
    expect(simpleQuote(store.getState().settings!, q.simple)).toEqual(totalBefore); // same totals (same tax settings)
    expect(store.getState().settings!.currency).toBe('USD');                        // settings: new quotes in dollars
    expect(store.getState().settings!.tax).toEqual(emptySettings(EN, 'IL').tax);    // the carpenter's tax kept

    expect(quoteCountry(q)).toBe('IL');                                             // and its Israeli dates
    expect(formatDay(new Date('2026-06-05T12:00:00Z'), quoteCountry(q), 'UTC')).toBe('5.6.2026');

    await store.getState().openJob('new', EN);
    expect(store.getState().quote!.currency).toBe('USD');                           // a new quote: dollars
    await store.getState().update((x) => x);
    expect((data.get('new') as JobQuote).currency).toBe('USD');                     // stamped when saved
    account.country = 'IL';
    await store.getState().openJob('new', EN);
    expect(store.getState().quote!.currency).toBe('USD');                           // and kept after another change
    // T-019: an old dollar quote keeps US dates after the account moves to Israel (owner-eye 11)
    expect(quoteCountry(store.getState().quote!)).toBe('US');
    expect(formatDay(new Date('2026-06-05T12:00:00Z'), quoteCountry(store.getState().quote!), 'UTC')).toBe('6/5/2026');
  });

  it('a quote saved before T-018 (no currency) opens in ILS, also on a US account', async () => {
    const { store, data, account } = quoteSetup();
    account.country = 'US';
    data.set('legacy', { scales: {}, calc: {}, simple: { lines: [{ label: 'x', amount: 5 }] }, measures: {} });
    await store.getState().openJob('legacy', EN);
    expect(store.getState().quote!.currency).toBe('ILS');
    expect(quoteCountry(store.getState().quote!)).toBe('IL');                      // unmarked: Israeli dates, as today
    expect(store.getState().quote!.simple.lines).toEqual([{ label: 'x', amount: 5 }]);
  });

  it('a new US account starts with US settings (USD, sales tax)', async () => {
    const { store, account } = quoteSetup();
    account.country = 'US';
    const s = await store.getState().loadSettings(EN);
    expect([s.currency, s.tax.label, s.tax.ratePct]).toEqual(['USD', 'Sales tax', 0]);
  });

  it('no country given: the pre-T-018 Israeli defaults', async () => {
    const { store, account } = quoteSetup();
    account.country = null;
    expect((await store.getState().loadSettings(EN)).currency).toBe('ILS');
  });
});

describe('shell store: the account country', () => {
  function shell(me: Partial<Me>, o: { failMe?: boolean; failPut?: boolean } = {}) {
    const puts: unknown[] = [];
    const client = {
      me: async () => {
        if (o.failMe) throw new EngineError('ENGINE_DOWN', 0);
        return { user_id: 'u', tz: 'UTC', lang: 'en', limits: { maps_left_today: 9, maps_per_day: 20, maps_reset_at: '2026-12-19T00:00:00Z' }, ...me };
      },
      updateMe: async (u: { country: Country }) => {
        if (o.failPut) throw new EngineError('ENGINE_DOWN', 0);
        puts.push(u);
        return { user_id: 'u', tz: 'UTC', lang: 'en', country: u.country, limits: { maps_left_today: 9, maps_per_day: 20, maps_reset_at: '' } };
      },
    } as unknown as CloudClient;
    const store = createShellStore({ client, kv: { get: () => null, set: () => {}, del: () => {} }, uuid: () => 'x', sleep: async () => {} });
    return { store, puts };
  }

  it('reads the country with the account; none yet = the first sign-in asks', async () => {
    const a = shell({ country: 'US' });
    expect(a.store.getState().account).toBe('idle');
    await a.store.getState().loadLimits();
    expect([a.store.getState().account, a.store.getState().country]).toEqual(['ready', 'US']);
    const b = shell({ country: null });
    await b.store.getState().loadLimits();
    expect([b.store.getState().account, b.store.getState().country]).toEqual(['ready', null]);
    const c = shell({ country: 'XX' as Country });                                 // unknown to this app version
    await c.store.getState().loadLimits();
    expect(c.store.getState().country).toBeNull();
    const d = shell({}, { failMe: true });
    await d.store.getState().loadLimits();
    expect([d.store.getState().account, d.store.getState().country]).toEqual(['failed', null]);
  });

  it('setCountry saves through the engine; a refusal keeps the old country and says why', async () => {
    const a = shell({ country: null });
    await a.store.getState().loadLimits();
    expect(await a.store.getState().setCountry('IL')).toBeNull();
    expect(a.puts).toEqual([{ country: 'IL' }]);
    expect(a.store.getState().country).toBe('IL');
    const b = shell({ country: 'US' }, { failPut: true });
    await b.store.getState().loadLimits();
    expect(await b.store.getState().setCountry('IL')).toBe('ENGINE_DOWN');
    expect(b.store.getState().country).toBe('US');
  });
});

describe('tax rate input (T-019 r3, Vera 4): negative is invalid and never saved; blank is 0', () => {
  it('reads the field: blank = 0, a number = that rate, negative or unreadable = the reason', () => {
    expect(taxRateOf('')).toEqual({ ok: true, ratePct: 0 });
    expect(taxRateOf('  ')).toEqual({ ok: true, ratePct: 0 });
    expect(taxRateOf('7.25')).toEqual({ ok: true, ratePct: 7.25 });
    expect(taxRateOf('0')).toEqual({ ok: true, ratePct: 0 });
    expect(taxRateOf('-1')).toEqual({ ok: false, error: 'TAX_RATE_NEGATIVE' });
    expect(taxRateOf('-0.5')).toEqual({ ok: false, error: 'TAX_RATE_NEGATIVE' });
    expect(taxRateOf('7-')).toEqual({ ok: false, error: 'TAX_RATE_INVALID' });
    expect([0, 7.25].map(taxRateOk)).toEqual([true, true]);
    expect([-1, Number.NaN, Infinity].map(taxRateOk)).toEqual([false, false, false]);
  });

  it('a blank rate (0) is hidden from the customer with the carpenter\'s note; a negative one is not quietly hidden', () => {
    const blank = taxRateOf('');
    expect(blank.ok && taxDisplay({ mode: 'add', ratePct: blank.ratePct }, 'US')).toEqual({ customerRow: false, carpenterRow: true, subtotal: true, setRateNote: true });
    expect(taxDisplay({ mode: 'add', ratePct: -1 }, 'US').customerRow).toBe(true);
    expect(taxDisplay({ mode: 'add', ratePct: -1 }, 'US').setRateNote).toBe(false);
  });

  it('the store never saves a negative rate: settings and the job\'s own (simple) tax stay as they were', async () => {
    const { store, data } = quoteSetup();
    await store.getState().openJob('j', EN);
    const s0 = structuredClone(store.getState().settings!);
    await store.getState().saveSettings({ ...s0, tax: { ...s0.tax, ratePct: -5 } });
    expect(store.getState().settings!.tax.ratePct).toBe(s0.tax.ratePct);
    expect((data.get('s') as QuoteSettings).tax.ratePct).toBe(s0.tax.ratePct);
    await store.getState().saveSettings({ ...s0, tax: { ...s0.tax, ratePct: 0 } });
    expect((data.get('s') as QuoteSettings).tax.ratePct).toBe(0);
    await store.getState().update((q) => ({ ...q, simple: { ...q.simple, tax: { label: 'VAT', ratePct: 17, mode: 'add' } } }));
    await store.getState().update((q) => ({ ...q, simple: { ...q.simple, tax: { label: 'VAT', ratePct: -2, mode: 'add' } } }));
    expect(store.getState().quote!.simple.tax!.ratePct).toBe(17);
    expect((data.get('j') as JobQuote).simple.tax!.ratePct).toBe(17);
  });
});
