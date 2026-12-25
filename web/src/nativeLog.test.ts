// NATIVE_MIGRATION_LOG.md must be byte-stable (LF only) so `npm run check` never dirties the working tree (T-013e).
import { describe, expect, it } from 'vitest';
import { LOG_HEADER, compareCodePoints, renderLog, sortPaths } from '../scripts/native-log.mjs';
import committed from './NATIVE_MIGRATION_LOG.md?raw';

describe('native migration log line endings', () => {
  it('generator output has no CR, even from CRLF input', () => {
    const out = renderLog(['| `a.ts` | x; y |\r', '| `b.ts` | z\r\n |']);
    expect(out.includes('\r')).toBe(false);
    expect(out.startsWith(LOG_HEADER)).toBe(true);
    expect(out.endsWith('|\n')).toBe(true);
  });
  it('the log file on disk has no CR', () => {
    expect(committed.includes('\r')).toBe(false);
  });
});

// T-103: the cloud trial (Linux) wrote the log in another order than Windows. The order must not depend on the OS,
// the file system's listing order or the locale: plain code-point order, case-sensitive (capitals first).
describe('native migration log order (T-103)', () => {
  const mixed = ['ui/draw.ts', 'ui/EditorCanvas.tsx', 'ui/i18n.ts', 'ui/App.tsx', 'ui/quote/common.tsx',
    'ui/quote/Business.tsx', 'main.tsx', 'adapters/sim.ts', 'ui/Äpfel.ts', 'ui/zoom.tsx', 'ui/LocalEditor.tsx'];
  const want = ['adapters/sim.ts', 'main.tsx', 'ui/App.tsx', 'ui/EditorCanvas.tsx', 'ui/LocalEditor.tsx', 'ui/draw.ts',
    'ui/i18n.ts', 'ui/quote/Business.tsx', 'ui/quote/common.tsx', 'ui/zoom.tsx', 'ui/Äpfel.ts'];

  it('sorts by code point, capitals before lower case, non-ASCII last', () => {
    expect(sortPaths(mixed)).toEqual(want);
  });
  it('differs from case-insensitive and locale order (so the test would catch a localeCompare sort)', () => {
    const ci = [...mixed].sort((a, b) => (a.toLowerCase() < b.toLowerCase() ? -1 : a.toLowerCase() > b.toLowerCase() ? 1 : 0));
    const loc = [...mixed].sort((a, b) => a.localeCompare(b, 'en'));
    expect(ci).not.toEqual(want);
    expect(loc).not.toEqual(want);
  });
  it('gives the same result whatever the input order', () => {
    expect(sortPaths([...mixed].reverse())).toEqual(want);
    expect(sortPaths([...want].reverse())).toEqual(want);
  });
  it('compares by code point, not UTF-16 unit, and treats a prefix as smaller', () => {
    expect(compareCodePoints('a', 'a')).toBe(0);
    expect(compareCodePoints('a', 'ab')).toBeLessThan(0);
    expect(compareCodePoints('Z', 'a')).toBeLessThan(0);
    // U+FF5E (one unit) < U+1F600 (surrogate pair 0xD83D...): UTF-16 unit order would say the opposite.
    expect(compareCodePoints('\uFF5E', '\u{1F600}')).toBeLessThan(0);
    expect('\uFF5E' < '\u{1F600}').toBe(false);
  });
  it('the committed log lists its files in this order', () => {
    const files = committed.split('\n').filter((l) => l.startsWith('| `')).map((l) => l.slice(3, l.indexOf('`', 3)));
    expect(files.length).toBeGreaterThan(0);
    expect(files).toEqual(sortPaths(files));
  });
});
