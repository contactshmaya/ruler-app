// T-073 (D-236): the Formex demo maker ships in the engine, so nothing public may name it. Every file that goes into the
// public web bundle (app code, styles, texts, index.html, the host's rules) and, when it exists, the built bundle itself
// must not contain the maker's name or id; the simulator pages (any maker, /s/formex too) carry noindex. The maker is
// only reachable at the engine behind the demo code (server/tests/test_sim_t073.py SimVisibilityTest).
import { describe, expect, it } from 'vitest';
import { simMakerOf } from './core/entry';

const MAKER = /formex/i;
type Files = Record<string, string>;

const sources: Files = {
  ...import.meta.glob(['./**/*.{ts,tsx,css,json,md}', '!./**/*.test.ts'], { query: '?raw', import: 'default', eager: true }),
  ...import.meta.glob(['../index.html', '../vercel.json', '../messages/*.json'], { query: '?raw', import: 'default', eager: true }),
};
// the built bundle (web/dist), checked too whenever a build is present
const built: Files = import.meta.glob(['../dist/**/*.{html,js,css,json,txt,xml}'], { query: '?raw', import: 'default', eager: true });

describe('the Formex demo maker is on no public page (D-236)', () => {
  it('no public web source names it', () => {
    expect(Object.keys(sources).length).toBeGreaterThan(50);
    const named = Object.entries(sources).filter(([, text]) => MAKER.test(text)).map(([f]) => f);
    expect(named).toEqual([]);
  });

  it('no built bundle file names it (robots, sitemap, links included)', () => {
    const named = Object.entries(built).filter(([, text]) => MAKER.test(text)).map(([f]) => f);
    expect(named).toEqual([]);
  });

  it('there is no robots.txt or sitemap that could list a simulator page', () => {
    const all = Object.keys({ ...sources, ...built, ...import.meta.glob(['../public/**/*'], { eager: true }) });
    expect(all.filter((f) => /robots\.txt$|sitemap/i.test(f))).toEqual([]);
  });

  it('/s/formex is a simulator page under the noindex rule', () => {
    expect(simMakerOf('/s/formex')).toBe('formex');
    const v = JSON.parse(sources['../vercel.json'] ?? '{}') as { headers: { source: string; headers: { key: string; value: string }[] }[] };
    const rule = v.headers.find((h) => h.source === '/s/(.*)');
    expect(new RegExp('^' + rule!.source.replace('(.*)', '(.*)') + '$').test('/s/formex')).toBe(true);
    expect(rule!.headers).toEqual([{ key: 'X-Robots-Tag', value: 'noindex, nofollow' }]);
  });
});
