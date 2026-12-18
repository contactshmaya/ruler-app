// app-CLAUDE §6: every user-facing string from messages/{he,en}.json; this test fails on a missing key.
import { describe, expect, it } from 'vitest';
import he from '../messages/he.json';
import en from '../messages/en.json';
import pdfHe from '../../server/cloud/messages/pdf/he.json';

const flat = (o: object, p = ''): string[] =>
  Object.entries(o).flatMap(([k, v]) => (v && typeof v === 'object' ? flat(v, `${p}${k}.`) : [`${p}${k}`]));

const sources = import.meta.glob(['./ui/**/*.{ts,tsx}', './core/**/*.ts', '!./**/*.test.ts'], {
  query: '?raw', import: 'default', eager: true,
}) as Record<string, string>;

describe('i18n', () => {
  it('Hebrew and English have the same keys', () => {
    expect(flat(he).sort()).toEqual(flat(en).sort());
  });

  it('every key used in the code exists', () => {
    const keys = new Set(flat(en));
    const used = new Set<string>();
    for (const src of Object.values(sources)) {
      for (const m of src.matchAll(/\bt\(\s*'([a-zA-Z.]+)'/g)) used.add(m[1]!);
      for (const m of src.matchAll(/\bcode:\s*'([a-zA-Z.]+)'/g)) used.add(m[1]!);
      // template keys like t(`map.${m}`) -> check every value the prefix can take
      for (const m of src.matchAll(/\bt\(\s*`([a-zA-Z]+)\.\$\{/g)) expect([...keys].some((k) => k.startsWith(`${m[1]}.`))).toBe(true);
    }
    expect(used.size).toBeGreaterThan(20);
    for (const k of used) expect(keys.has(k), `missing message key ${k}`).toBe(true);
    for (const p of ['map.hand', 'map.agent', 'map.best', 'kind.door', 'kind.drawer', 'kind.panel', 'kind.glass', 'kind.other',
      'save.saved', 'save.saving', 'save.error', 'hint.add', 'hint.join']) expect(keys.has(p), p).toBe(true);
  });

  it('T-009d: the guessed-row note says the row in words in Hebrew (no Latin letters), W/B in English', () => {
    const note = (m: object) => (m as { quote: { rowGuess: { note: string } } }).quote.rowGuess.note;
    expect(note(he)).toBe('שורה משוערת – בדקו עליון/תחתון');
    expect(note(he)).not.toMatch(/[A-Za-z]/);
    expect(note(en)).toBe('Row guessed – check W/B');
  });

  it('T-009d r3 (owner\'s eye): the countertop is «שיש» on screen and in the PDFs, never «משטח»', () => {
    const q = (he as unknown as { quote: { fill: { counter: string }; defaults: { ex1: string } } }).quote;
    expect(q.fill.counter).toBe('שיש');
    expect(q.defaults.ex1).toBe('שיש');
    expect((pdfHe as { ct: string }).ct).toBe('שיש');
    expect(JSON.stringify(he)).not.toContain('משטח');
    expect(JSON.stringify(pdfHe)).not.toContain('משטח');
  });

  it('numbers stay readable inside Hebrew text (placeholder kept)', () => {
    expect((he as { top: { edits: string } }).top.edits).toContain('{{n}}');
  });
});
