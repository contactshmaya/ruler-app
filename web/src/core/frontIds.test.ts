// Owner's eye 12-16 (B2): the carpenter sees front numbers, never Latin letters inside a Hebrew line.
import { describe, expect, it } from 'vitest';
import { displayIds } from './frontIds';
import { featuresOf } from './edition';

const fronts = (...ids: string[]) => ({ fronts: ids.map((id) => ({ id, type: 'front', kind: 'door', sides: ['T', 'R', 'B', 'L'] })) }) as never;

describe('displayIds', () => {
  it('drops the letters of F-ids, keeps split numbers', () => {
    expect([...displayIds(fronts('F1', 'F2', 'F1.2', 'F10')).values()]).toEqual(['1', '2', '1.2', '10']);
  });

  it('numbers by place when letters are needed to tell fronts apart', () => {
    expect([...displayIds(fronts('U3', 'B3', 'F1')).values()]).toEqual(['1', '2', '3']);
  });

  it('numbers by place when an id has no number', () => {
    expect([...displayIds(fronts('F1', 'plinth')).values()]).toEqual(['1', '2']);
  });

  it('every name is digits only and unique', () => {
    const shown = [...displayIds(fronts('A1', 'A2', 'X', 'F1.1', 'Q7')).values()];
    for (const x of shown) expect(x).toMatch(/^[\d.]+$/);
    expect(new Set(shown).size).toBe(shown.length);
  });

  it('empty for no map', () => {
    expect(displayIds(null).size).toBe(0);
  });

  it('only the carpenter version hides map ids', () => {
    expect(featuresOf('carpenter').numberIds).toBe(true);
    expect(featuresOf('internal').numberIds).toBe(false);
  });
});
