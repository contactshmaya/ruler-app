// D-131 / §11.3 guards on the quote screens' sources and texts (no DOM test runner in this repo).
import { describe, expect, it } from 'vitest';
import he from '../messages/he.json';
import en from '../messages/en.json';
import { gateView } from './core/quoteFlow';

const src = import.meta.glob(['./ui/quote/*.tsx'], { query: '?raw', import: 'default', eager: true }) as Record<string, string>;
const code = (f: string) => src[`./ui/quote/${f}`]!.replace(/\/\/.*$/gm, '');

describe('customer-safe quote screens (D-131)', () => {
  it('the customer estimate reads no margins, floor, allowance or internal breakdown, and has no flow bar', () => {
    const e = code('Estimate.tsx');
    for (const bad of ['.internal', 'buffer', 'profit', 'minProfit', 'allowance', 'warnings', 'quote.price.floor', 'QuoteFlow', 'Stepper', 'oneNumberCheck'])
      expect(e.includes(bad), bad).toBe(false);
    const r = code('QuoteRoute.tsx');
    expect(r).toMatch(/customer = step === 'estimate'/);
    expect(r).toMatch(/!customer && [^\n]*<QuoteFlow/);
    expect(r).toMatch(/!customer && <Stepper/);
  });

  it('the simple quote has no gate on it, no internal figures and no word for "calculated" (§11.3-3)', () => {
    const s = code('Simple.tsx');
    for (const bad of ['.internal', 'profit', 'minProfit', 'buffer', 'quote.settings.calculated', 'warnings']) expect(s.includes(bad), bad).toBe(false);
    expect(s).toMatch(/aria-label=\{t\('quote\.simple\.more'\)\}/);    // the way to the calculated quote: an icon, behind the gate
  });

  it('no decision numbers or how-to text in the quote strings; the terms block has no text yet', () => {
    for (const m of [he, en]) {
      const all = JSON.stringify((m as { quote: unknown }).quote);
      expect(all).not.toMatch(/D-\d/);
      expect(all).not.toMatch(/5 ?%/);
    }
    expect(code('Estimate.tsx')).toMatch(/<div className="terms" data-terms="pending" \/>/);
  });

  it('short internal labels for the floor and the allowance on the protected screen (§11.3-7)', () => {
    expect(he.quote.price.floor.length).toBeLessThanOrEqual(6);
    expect(he.quote.price.allowance.length).toBeLessThanOrEqual(6);
    expect(code('Price.tsx')).toMatch(/t\('quote\.price\.floor'\)/);
  });
});

describe('the protected screens need the code (Vera, T-016b)', () => {
  it('settings open only with the code (not a plain confirm), and leaving them shuts them', () => {
    const s = code('Settings.tsx');
    expect(s).toMatch(/if \(open !== 'pin'\) \{[\s\S]*?<Gate mode="pin" onOpen=\{unlockPrice\}/);
    expect(s).toMatch(/useEffect\(\(\) => \(\) => lockPrice\(\), \[\]\)/);
    // the body with the margins is a separate component, only reached past the gate
    expect(s.match(/<SettingsBody \/>/g)?.length).toBe(1);
  });

  it('changing the gate or the code asks for the current code; a half-done change keeps the old code', () => {
    const s = code('Settings.tsx');
    expect(s).not.toMatch(/save\(\{ gate: g \}\)/);
    expect(s).toMatch(/gateTo && <Gate mode="pin"/);
    expect(s).toMatch(/stage === 'old'\) return <Gate mode="pin"/);
    expect(s).not.toMatch(/clearPin/);
  });

  it('the price screen renders only once the gate is passed', () => {
    const r = code('QuoteRoute.tsx');
    expect(r).toMatch(/unlocked \? <Price/);
    expect(code('Gate.tsx')).toMatch(/if \(wait\) return;/);   // no tries while the pad is shut
  });

  it('every way to settings lands on the gated settings screen', () => {
    const all = import.meta.glob(['./ui/**/*.tsx'], { query: '?raw', import: 'default', eager: true }) as Record<string, string>;
    const shell = all['./ui/shell/Shell.tsx']!;
    expect(shell).toMatch(/route\.name === 'quoteSettings' \? <QuoteSettings \/>/);
    expect(shell).toMatch(/import QuoteSettings from '\.\.\/quote\/Settings'/);
    expect(code('Estimate.tsx')).not.toMatch(/quoteSettings/);
  });
});

describe('the first code is set by the carpenter after the email login only (CTO blocker, T-016b)', () => {
  it('core: no code = locked, for the code pad and the plain confirm; a code is only set in setting mode', () => {
    expect(gateView({ mode: 'pin', hasPin: false, setting: false })).toBe('locked');
    expect(gateView({ mode: 'confirm', hasPin: false, setting: false })).toBe('locked');
    expect(gateView({ mode: 'pin', hasPin: true, setting: false })).toBe('enter');
    expect(gateView({ mode: 'confirm', hasPin: true, setting: false })).toBe('confirm');
    expect(gateView({ mode: 'pin', hasPin: true, setting: true })).toBe('set');
  });

  it('the gate sets a code only in setting mode; a locked gate only offers the login', () => {
    const g = code('Gate.tsx');
    const full = g.slice(g.indexOf('async function full'), g.indexOf('function press'));
    expect(full.indexOf("if (view !== 'set') return;")).toBeGreaterThan(-1);
    expect(full.indexOf("if (view !== 'set') return;")).toBeLessThan(full.indexOf('quoteBackend.setPin('));
    expect(g).toMatch(/setting: !!fresh/);
    const locked = g.slice(g.indexOf("view === 'locked' ? ("), g.indexOf("view === 'confirm' ? ("));
    expect(locked).toMatch(/onClick=\{toLogin\}/);
    expect(locked).not.toMatch(/onOpen/);
  });

  it('fresh (set a code) is used only right after the login and after the old code in settings', () => {
    const all = import.meta.glob(['./ui/**/*.tsx'], { query: '?raw', import: 'default', eager: true }) as Record<string, string>;
    const users = Object.entries(all).filter(([, v]) => /<Gate[^>]*\bfresh\b/.test(v)).map(([k]) => k).sort();
    expect(users).toEqual(['./ui/quote/CodeSetup.tsx', './ui/quote/Settings.tsx']);
    const shell = all['./ui/shell/Shell.tsx']!;
    expect(shell).toMatch(/<Login onDone=\{\(s\) => \{ setSession\(s\); setJustIn\(true\); \}\} \/>/);
    expect(shell).toMatch(/justIn \? <CodeSetup/);
    const st = code('Settings.tsx');
    expect(st).toMatch(/h \? setStage\('old'\) : onDone\(\)/);
    expect(st).toMatch(/stage === 'old'\) return <Gate mode="pin" onCancel=\{onDone\} onOpen=\{\(\) => setStage\('new'\)\}/);
  });
});

describe('D-154: in Hebrew the simple quote is «הצעת מחיר», never «אומדן» or «הערכה»', () => {
  const q = (m: unknown) => (m as { quote: Record<string, Record<string, string>> }).quote;
  const SIMPLE: [string, string][] = [['flow', 'estimateSimple'], ['estimate', 'totalSimple'], ['estimate', 'notIncludedSimple'],
    ['measure', 'signedSimple'], ['measure', 'notSignedSimple'], ['measure', 'toEstimateSimple'], ['estimate', 'titleSimple'],
    ['measure', 'vsEstSimple'], ['measure', 'estNowSimple'], ['measure', 'backEstSimple'], ['elevation', 'backSimple'],
    ['estimate', 'agreeSimple']];
  it('every simple-quote word exists in both languages; the Hebrew ones say הצעה / הצעת מחיר', () => {
    for (const [a, b] of SIMPLE) {
      expect(q(en)[a]![b], `en ${a}.${b}`).toBeTruthy();
      expect(q(he)[a]![b], `he ${a}.${b}`).toMatch(/הצע/);
      expect(q(he)[a]![b]).not.toMatch(/אומדן|הערכ/);
    }
  });
  it('the screens pick the simple word by the quote kind', () => {
    expect(code('QuoteRoute.tsx')).toMatch(/t\(quoteWord\('quote\.flow\.estimate', jq\.kind\)\)/);
    const e = code('Estimate.tsx');
    expect(e).toMatch(/quoteWord\('quote\.estimate\.total', kind\)/);
    expect(e).toMatch(/quoteWord\('quote\.estimate\.notIncluded', kind\)/);
    const m = code('Measure.tsx');
    for (const k of ['signed', 'notSigned', 'toEstimate', 'vsEst', 'estNow', 'backEst']) expect(m).toContain(`quoteWord('quote.measure.${k}', qk)`);
    expect(code('common.tsx')).toMatch(/kind === 'simple' \? \(measurer \? 'quote\.flow\.estimateSimpleMeasure' : 'quote\.flow\.estimateSimple'\)/);
  });
  it('measurer mode: the simple quote tab carries no money word (D-146): «ההצעה ללקוח»', () => {
    expect(q(he).flow!.estimateSimpleMeasure).toBe('ההצעה ללקוח');
    expect(q(he).flow!.estimateSimpleMeasure).not.toMatch(/מחיר|\u20aa/);
    expect(q(en).flow!.estimateSimpleMeasure).toBeTruthy();
  });
});

describe('measurer mode hides the price screen on every quote screen (D-131, T-013d r2)', () => {
  const extra = import.meta.glob(['./ui/quote/measurer.ts', './ui/shell/parts.tsx', './ui/shell/Shell.tsx'],
    { query: '?raw', import: 'default', eager: true }) as Record<string, string>;
  it('the flow bar is built from flowSteps(kind, measurer); no hard-coded price tab', () => {
    const c = code('common.tsx');
    expect(c).toMatch(/const steps = flowSteps\(kind, measurer\);/);
    expect(c).not.toMatch(/quote\.flow\.price/);
  });

  it('the quote route keeps measurer mode on every step and takes tabs, gear, step bar and shown step from core', () => {
    const r = code('QuoteRoute.tsx');
    expect(r).toMatch(/const measurer = useMeasurer\(job, asked\);/);
    expect(r).toMatch(/const chrome = quoteChrome\(jq\.kind, measurer, asked\);/);
    expect(r).toMatch(/const step = chrome\.show;/);
    expect(r).toMatch(/!customer && chrome\.gear && <button[^\n]*quote\.settings\.title/);
    expect(r).toMatch(/quoteStep=\{chrome\.quoteStep\}/);
    expect(r).toMatch(/<QuoteFlow [^\n]*measurer=\{measurer\}/);
    expect(r).not.toMatch(/measurer = step === 'measure'/);   // no per-screen rule any more
    expect(extra['./ui/quote/measurer.ts']).toMatch(/measurerAfter\(current === job, step\)/);
    expect(extra['./ui/shell/parts.tsx']).toMatch(/go\(\{ name: 'quote', job, step: quoteStep \}\)/);
    expect(extra['./ui/shell/Shell.tsx']).toMatch(/if \(route\.name !== 'quote'\) clearMeasurer\(\);/);
  });
});

describe('owner-eye r2 fixes', () => {
  it('no «לוגו» placeholder on the customer document', () => {
    expect(code('Estimate.tsx')).not.toMatch(/quote\.estimate\.logo|className="logo"/);
    for (const m of [he, en]) expect((m as { quote: { estimate: Record<string, string> } }).quote.estimate.logo).toBeUndefined();
  });
  it('the currency sign in number fields and the rounding chip is drawn by CurText (readable size)', () => {
    expect(code('common.tsx')).toMatch(/<span className="u"><CurText text=\{unit\} \/><\/span>/);
    expect(code('Settings.tsx')).toMatch(/<CurText text=\{t\('quote\.settings\.roundFixed'/);
  });
});

describe('measurements only on the measurer sheet (D-146)', () => {
  it('the measurer view shows no money in either quote mode: no currency, price, tax or verdict', () => {
    const m = code('Measure.tsx');
    for (const bad of ['f.money', 'f.whole', 'f.sign', 'currency', 'calcQuote', 'simpleQuote', '.internal', '.customer', 'beforeTax',
      'package', 'tax', 'quote.measure.ok', 'quote.measure.check', 'kind ===', 'sg.kind', '\u20aa'])
      expect(m.includes(bad), bad).toBe(false);
  });

  it('no measure string mentions money', () => {
    for (const msg of [he, en]) {
      const all = JSON.stringify((msg as { quote: { measure: unknown } }).quote.measure);
      expect(all).not.toMatch(/\u20aa|\$|VAT|מע״מ|price|מחיר|package|חבילה/i);
    }
  });
});
