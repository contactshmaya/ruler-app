// D-131 / §11.3 guards on the quote screens' sources and texts (no DOM test runner in this repo).
// @ts-expect-error -- no Node types in this web project; vitest runs in Node (CSS imports are empty there)
import { readFileSync } from 'node:fs';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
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
    expect(shell).toMatch(/route\.name === 'quoteSettings' \? \(measuring \? null : <QuoteSettings \/>\)/);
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
    expect(shell).toMatch(/<Login onDone=\{\(s\) => \{ clearMeasurerAtLogin\(\); setSession\(s\); setJustIn\(true\); \}\} \/>/);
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
    expect(code('common.tsx')).toMatch(/s !== 'estimate' \? `quote\.flow\.\$\{s\}` : quoteWord\('quote\.flow\.estimate', kind\)/);
  });
  it('measurer mode has no estimate tab, so its old tab word is gone', () => {
    expect(q(he).flow!.estimateSimpleMeasure).toBeUndefined();
    expect(q(en).flow!.estimateSimpleMeasure).toBeUndefined();
  });
});

describe('measurer mode: a device lock per login, no money anywhere (D-131, D-146, T-016c)', () => {
  const ui = import.meta.glob(['./ui/**/*.{ts,tsx}'], { query: '?raw', import: 'default', eager: true }) as Record<string, string>;
  const ucode = (f: string) => ui[`./ui/${f}`]!.replace(/\/\/.*$/gm, '').replace(/\{\/\*[\s\S]*?\*\/\}/g, '');
  it('the flow bar is built from flowSteps(kind, measurer); no hard-coded price tab', () => {
    const c = code('common.tsx');
    expect(c).toMatch(/const steps = flowSteps\(kind, measurer\);/);
    expect(c).not.toMatch(/quote\.flow\.price/);
  });

  it('the quote route takes the lock, tabs, gear, step bar and shown step from core', () => {
    const r = code('QuoteRoute.tsx');
    expect(r).toMatch(/const measurer = useMeasurer\(asked\);/);
    expect(r).toMatch(/const chrome = quoteChrome\(jq\.kind, measurer, asked, jq\.q \? !!jq\.q\.signed : null\);/);
    expect(r).toMatch(/locked=\{chrome\.locked\}/);                       // D-159: the gate is core's
    expect(r).toMatch(/const step = chrome\.show;/);
    expect(r).toMatch(/!customer && chrome\.gear && <button[^\n]*quote\.settings\.title/);
    expect(r).toMatch(/!customer && measurer && <EndMeasuring /);
    expect(r).toMatch(/quoteStep=\{chrome\.quoteStep\}/);
    expect(r).toMatch(/<QuoteFlow [^\n]*measurer=\{measurer\}/);
    expect(r).not.toMatch(/measurer = step === 'measure'/);
    const m = ucode('quote/measurer.ts');
    expect(m).toMatch(/const lock = measurerLock\(deviceKv\);/);          // localStorage through the storage adapter
    expect(m).toMatch(/return measurerAfter\(locked, step\);/);
    expect(m).not.toMatch(/sessionStorage/);
  });

  it('leaving to the job list (any route change) does not end it; the route change re-reads the device store', () => {
    const shell = ucode('shell/Shell.tsx');
    expect(shell).not.toMatch(/clearMeasurer\(\)/);
    expect(shell).toMatch(/useEffect\(\(\) => \{ syncMeasurer\(\); \}, \[route\]\);/);
    expect(shell).toMatch(/if \(measuring && route\.name === 'quoteSettings'\) go\(\{ name: 'jobs' \}\)/);
  });

  it('only the code ends it, and only logout or a new login clears it', () => {
    const callers = (re: RegExp) => Object.entries(ui)
      .filter(([k, v]) => !k.endsWith('/measurer.ts') && re.test(v.replace(/\/\/.*$/gm, ''))).map(([k]) => k).sort();
    expect(callers(/\bendMeasurer\(/)).toEqual(['./ui/quote/EndMeasuring.tsx']);
    expect(callers(/\bclearMeasurerAtLogin\(/)).toEqual(['./ui/quote/deps.ts', './ui/shell/Shell.tsx']);
    expect(callers(/\block\.end\(|\bmeasurerLock\(/)).toEqual([]);
    const e = ucode('quote/EndMeasuring.tsx');
    expect(e).toMatch(/<Gate mode="pin" [\s\S]*onOpen=\{\(how\) => \{ if \(how !== 'pin'\) return; setAsk\(false\); endMeasurer\(\);/);
    const d = ucode('quote/deps.ts');
    const so = d.slice(d.indexOf('export async function signOutAndForget'));
    expect(so.indexOf('clearMeasurerAtLogin()')).toBeGreaterThan(-1);
    expect(so.indexOf('clearMeasurerAtLogin()')).toBeLessThan(so.indexOf('auth.signOut()'));
  });

  it('no "Log out" and no "Forgot" while locked, on any screen; both come back once the code ended it', () => {
    // every screen that renders either button (by its text key) renders it only when not in measurer mode
    const uses = (key: string) => Object.entries(ui).filter(([, v]) => v.includes(`t('${key}')`)).map(([k]) => k).sort();
    expect(uses('shell.signOut')).toEqual(['./ui/shell/Jobs.tsx']);
    expect(uses('quote.gate.forgot')).toEqual(['./ui/quote/Gate.tsx']);
    const jobs = ucode('shell/Jobs.tsx');
    expect(jobs).toMatch(/const measuring = useMeasurerLock\(\);/);
    expect(jobs).toMatch(/\{!measuring && <button[^\n]*signOutAndForget\(\)[^\n]*\n[^\n]*t\('shell\.signOut'\)/);
    const g = ucode('quote/Gate.tsx');
    expect(g).toMatch(/const measuring = useMeasurerLock\(\);/);
    expect(g).toMatch(/\{view === 'enter' && !measuring && <button[^\n]*forgot\(\)[^\n]*t\('quote\.gate\.forgot'\)/);
    // and the actions themselves refuse while locked (a stale button or a script cannot wipe quotes or the code)
    expect(g.slice(g.indexOf('async function forgot'))).toMatch(/^async function forgot\(\) \{\s*if \(isMeasuring\(\)\) return;/);
    const d = ucode('quote/deps.ts');
    expect(d.slice(d.indexOf('export async function signOutAndForget'))).toMatch(/\{\s*if \(isMeasuring\(\)\) return false;/);
    // the buttons follow the lock state (useMeasurerLock re-renders), which only the code (endMeasurer) turns off
    expect(ucode('quote/EndMeasuring.tsx')).toMatch(/<Gate mode="pin"/);
  });

  it('no way to money in measurer mode: job list, step bar, settings route, scale, measuring sheet, drawing', () => {
    expect(ucode('shell/Jobs.tsx')).toMatch(/measuring \? <EndMeasuring \/>\s*: <button[^\n]*name: 'quoteSettings'/);
    expect(ucode('shell/parts.tsx')).toMatch(/const quoteStep: QuoteStep = useMeasurerLock\(\) \? 'measure' : wanted;/);
    expect(ucode('quote/Scale.tsx')).toMatch(/\{measurer\s*\? <button[^\n]*step: 'measure'[^\n]*\n\s*: <button[^\n]*\n[^\n]*step: 'price'/);
    const m = ucode('quote/Measure.tsx');
    expect(m.match(/step: 'estimate'/g)?.length).toBe(2);
    expect(m.match(/\{!measurer && <(div|button)[^\n]*(\n[^\n]*)?step: 'estimate'/g)?.length).toBe(2);
    expect(ucode('quote/Elevation.tsx')).toMatch(/\{!measurer && <button[^\n]*step: 'estimate'/);
    // D-159: the Openings tab (the measurer sets openings): its one estimate link is the carpenter's only
    const o = ucode('quote/Openings.tsx');
    expect(o.match(/step: '(price|estimate)'/g)?.length).toBe(1);
    expect(o).toMatch(/\{!measurer && <div><button[^\n]*step: 'estimate'/);
    // the map editor keeps Shape only: no Openings mode, panel or symbols there any more (D-159 §3)
    for (const f of ['App.tsx', 'EditorCanvas.tsx', 'draw.ts', 'shell/EditorRoute.tsx']) expect(ucode(f), f).not.toMatch(/[Oo]penings|openingSymbols/);
    // the screens that link into a money step: the ones above, plus Estimate / Price / Simple, which never render in it
    const toMoney = Object.entries(ui).filter(([, v]) => /step: '(price|estimate)'/.test(v)).map(([k]) => k).sort();
    expect(toMoney).toEqual(['./ui/quote/Elevation.tsx', './ui/quote/Estimate.tsx', './ui/quote/Measure.tsx', './ui/quote/Openings.tsx', './ui/quote/Price.tsx',
      './ui/quote/QuoteRoute.tsx', './ui/quote/Scale.tsx', './ui/quote/Simple.tsx']);
    // the quote route's only price link is after the code ended measuring
    expect(code('QuoteRoute.tsx').match(/step: 'price'/g)?.length).toBe(1);
    expect(code('QuoteRoute.tsx')).toMatch(/<EndMeasuring onEnded=\{\(\) => \{ unlockPrice\('pin'\); go\(\{ name: 'quote', job, step: 'price' \}\); \}\} \/>/);
  });

  it('no money word in any string a measurer can see (job list, shell, measuring, drawing, scale, code prompt)', () => {
    const MONEY = /מחיר|תמחור|סה״כ|מע״מ|עלות|תשלום|הנחה|\u20aa|\$|price|pricing|total|VAT|cost|payment|discount/i;
    // carpenter-only keys on those screens, each shown only outside measurer mode (guarded above)
    const carpenterOnly = new Set(['quote.settings.open', 'quote.scale.next', 'quote.elevation.back', 'quote.measure.toEstimate',
      'quote.measure.backEst', 'quote.settings.title']);
    const files = ['shell/Jobs.tsx', 'shell/parts.tsx', 'shell/Photos.tsx', 'shell/Preview.tsx', 'shell/Processing.tsx',
      'shell/Shell.tsx', 'quote/Measure.tsx', 'quote/Openings.tsx', 'quote/OpeningsPanel.tsx', 'quote/Elevation.tsx', 'quote/Scale.tsx', 'quote/Gate.tsx', 'quote/EndMeasuring.tsx'];
    const keys = new Set<string>(['shell.steps.quote', 'quote.flow.scale', 'quote.flow.measure', 'quote.flow.elevation', 'quote.flow.title',
      'quote.flow.openings']);
    for (const f of files) {
      const c = ucode(f);
      for (const m of c.matchAll(/\bt\(\s*'([a-zA-Z.]+)'/g)) keys.add(m[1]!);
      for (const m of c.matchAll(/quoteWord\('([a-zA-Z.]+)'/g)) { keys.add(m[1]!); keys.add(`${m[1]}Simple`); }
    }
    const get = (msg: unknown, k: string) => k.split('.').reduce<unknown>((o, p) => (o as Record<string, unknown> | undefined)?.[p], msg);
    let checked = 0;
    for (const k of keys) {
      if (carpenterOnly.has(k) || carpenterOnly.has(k.replace(/Simple$/, ''))) continue;
      for (const msg of [he, en]) {
        const v = get(msg, k);
        if (typeof v !== 'string') continue;
        checked++;
        expect(v.replace(/\{\{[^}]*\}\}/g, ''), `${k}: ${v}`).not.toMatch(MONEY);
      }
    }
    expect(checked).toBeGreaterThan(60);
  });
});

describe('measurer lock wiring on the device (localStorage via the storage adapter)', () => {
  const store = new Map<string, string>();
  const fakeLocal = {
    getItem: (k: string) => store.get(k) ?? null, setItem: (k: string, v: string) => void store.set(k, v),
    removeItem: (k: string) => void store.delete(k), key: (i: number) => [...store.keys()][i] ?? null,
    get length() { return store.size; },
  };
  const load = async () => { vi.resetModules(); return import('./ui/quote/measurer'); };
  beforeEach(() => { store.clear(); vi.stubGlobal('localStorage', fakeLocal); });
  afterEach(() => { vi.unstubAllGlobals(); });

  it('route changes and coming back keep it; a reload / new tab re-reads it; the code ends it; logout clears it', async () => {
    let m = await load();
    m.setMeasurerUser('u1');
    expect(m.isMeasuring()).toBe(false);          // a new login: carpenter mode
    m.startMeasurer();                            // the measuring step opened
    expect(m.isMeasuring()).toBe(true);
    m.syncMeasurer(); m.syncMeasurer();           // job list, back to the job (route changes)
    expect(m.isMeasuring()).toBe(true);
    m = await load();                             // reload / new tab: a fresh module reads the device store
    expect(m.isMeasuring()).toBe(true);           // login not known yet: locked (fail closed)
    m.setMeasurerUser('u1');
    expect(m.isMeasuring()).toBe(true);
    m.endMeasurer();                              // the carpenter's code
    expect(m.isMeasuring()).toBe(false);
    m = await load(); m.setMeasurerUser('u1');
    expect(m.isMeasuring()).toBe(false);          // ended on the device, not just in this tab
    m.startMeasurer();
    m.clearMeasurerAtLogin();                     // logout / a new login
    expect(m.isMeasuring()).toBe(false);
    expect(store.size).toBe(0);
  });

  it('an already-open second tab follows the window storage event, locking and unlocking', async () => {
    // the browser fires 'storage' in every OTHER tab of the same origin when one tab writes localStorage
    const handlers: ((e: { key: string | null }) => void)[] = [];
    vi.stubGlobal('window', { addEventListener: (type: string, f: (e: { key: string | null }) => void) => { if (type === 'storage') handlers.push(f); } });
    const tabB = await load();                     // the already-open tab
    tabB.setMeasurerUser('u1');
    expect(handlers).toHaveLength(1);
    expect(tabB.isMeasuring()).toBe(false);
    // tab A opens the measuring step: it writes the lock; tab B only hears the event (no route change in B)
    store.set('ruler.measurer', 'u1');
    expect(tabB.isMeasuring()).toBe(false);        // nothing re-read yet
    handlers[0]!({ key: 'ruler.measurer' });
    expect(tabB.isMeasuring()).toBe(true);
    handlers[0]!({ key: 'some.other.key' });       // other keys do not touch it
    expect(tabB.isMeasuring()).toBe(true);
    // tab A's code ends it: B unlocks on the event
    store.delete('ruler.measurer');
    handlers[0]!({ key: 'ruler.measurer' });
    expect(tabB.isMeasuring()).toBe(false);
    // localStorage.clear() in another tab fires the event with key null: re-read too
    store.set('ruler.measurer', 'u1');
    handlers[0]!({ key: null });
    expect(tabB.isMeasuring()).toBe(true);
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

describe('D-155: the simple quote\'s chip says «לפני מדידה» / "Before measuring"', () => {
  const q = (m: unknown) => (m as { quote: Record<string, string> }).quote;
  it('only that chip changes: the estimate chip on photo figures keeps «אומדן»', () => {
    expect(q(he).estSimple).toBe('לפני מדידה');
    expect(q(en).estSimple).toBe('Before measuring');
    expect(q(he).est).toBe('אומדן');
    expect(q(en).est).toBe('Estimate');
    expect(code('Estimate.tsx')).toMatch(/<span className="chip chip-est">\{t\(quoteWord\('quote\.est', kind\)\)\}<\/span>/);
    // owner's eye F6 (T-009b): estimated SIZES say «הערכה»; «אומדן» stays for the money estimate
    expect(q(he).estSize).toBe('הערכה');
    expect(code('Scale.tsx')).toMatch(/t\('quote\.estSize'\)/);
    expect(code('Measure.tsx')).toMatch(/t\('quote\.estSize'\)/);
  });
});

describe('owner-eye 12-17 fixes (T-013f r2)', () => {
  const d = (m: unknown) => (m as { quote: { defaults: Record<string, string> } }).quote.defaults;
  it('English and Hebrew default texts differ (an English screen never shows the Hebrew defaults)', () => {
    for (const k of ['taxLabel', 'pay1', 'pay2', 'pay3', 'ex1', 'ex2', 'ex3']) {
      expect(d(en)[k], k).toBeTruthy();
      expect(d(en)[k]).not.toBe(d(he)[k]);
      expect(d(en)[k]).not.toMatch(/[\u0590-\u05FF]/);
    }
  });
  it('every quote screen gets settings and the job quote through the localizing hooks', () => {
    const c = code('common.tsx');
    expect(c).toMatch(/const settings = useLocalSettings\(st\.settings\)/);
    expect(c).toMatch(/localizeJobQuote\(st\.quote, d\.all, d\.cur\)/);
    expect(c).toMatch(/s: settings, q, title:/);
    expect(c).toMatch(/\(\['en', 'he'\] as const\)\.map\(\(l\) => defaultTexts\(i18n\.getFixedT\(l\)\)\)/);
    expect(code('Settings.tsx')).toMatch(/const s = useLocalSettings\(useStore\(quoteStore/);
  });
  it('the estimate\'s "For: <name> · <date>" line: each piece isolated, the name isolated, the date unbroken', () => {
    const e = code('Estimate.tsx');
    expect(e).toMatch(/t\('quote\.estimate\.for', \{ name: `\\u2068\$\{title\}\\u2069` \}\)/);
    expect(e).toMatch(/<bdi style=\{i === xs\.length - 1 \? \{ whiteSpace: 'nowrap' \} : undefined\}>\{x\}<\/bdi>/);
  });
  it('T-009d r2 (owner\'s eye FIX 2): the Openings sizes go through the shared formatter, width first in the page\'s direction', () => {
    const p = code('OpeningsPanel.tsx');
    expect(p).toMatch(/<span dir=\{i18n\.dir\(\)\} className="op-wh">\{sizeText\(size\.w, size\.h, i18n\.language, !size\.measured\)\} \{mm\}<\/span>/);
    expect(p).not.toMatch(/<bdi dir="ltr">/);                  // an LTR box read the height first in Hebrew
    expect(code('Openings.tsx')).toMatch(/sizeText\(z\.w, z\.h, lang, !z\.measured\)/);
    expect(code('Openings.tsx')).not.toMatch(/\$\{z\.w\} × \$\{z\.h\}/);
  });
  it('T-009d r3 (Vera): the measuring sheet\'s size reads width first in Hebrew too (same formatter, page direction)', () => {
    const m = code('Measure.tsx');
    expect(m).toMatch(/<span className="estv wh" dir=\{i18n\.dir\(\)\}>\{sizeText\(x\.snapWidthMm, x\.snapHeightMm, i18n\.language, true\)\}<\/span>/);
    expect(m).not.toMatch(/dir="ltr">≈/);
    expect(readFileSync(new URL('./ui/quote/quote.css', import.meta.url), 'utf8')).toMatch(/\.shell \.estv\.wh \{ direction: inherit; \}/);
  });
});
