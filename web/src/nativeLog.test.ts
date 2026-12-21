// NATIVE_MIGRATION_LOG.md must be byte-stable (LF only) so `npm run check` never dirties the working tree (T-013e).
import { describe, expect, it } from 'vitest';
import { LOG_HEADER, renderLog } from '../scripts/native-log.mjs';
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
