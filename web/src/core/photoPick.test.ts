import { describe, expect, it } from 'vitest';
import { defaultPhoto, mappedFirst, mappedPhotos } from './photoPick';

const ids = ['p1', 'p2', 'p3'];
const mapped = (...m: string[]) => (id: string) => m.includes(id);

describe('T-041 photo pick (D-210)', () => {
  it('none mapped: the first photo; all photos in job order; nothing for the estimate', () => {
    expect(defaultPhoto(ids, mapped())).toBe('p1');
    expect(mappedFirst(ids, mapped())).toEqual(['p1', 'p2', 'p3']);
    expect(mappedPhotos(ids, mapped())).toEqual([]);
  });

  it('only photo 2 mapped: photo 2 opens and comes first; the estimate shows photo 2 only', () => {
    expect(defaultPhoto(ids, mapped('p2'))).toBe('p2');
    expect(mappedFirst(ids, mapped('p2'))).toEqual(['p2', 'p1', 'p3']);
    expect(mappedPhotos(ids, mapped('p2'))).toEqual(['p2']);
  });

  it('several mapped: the first mapped in job order; mapped first, job order inside each group', () => {
    expect(defaultPhoto(ids, mapped('p3', 'p2'))).toBe('p2');
    expect(mappedFirst(ids, mapped('p3', 'p2'))).toEqual(['p2', 'p3', 'p1']);
    expect(mappedPhotos(ids, mapped('p3', 'p2'))).toEqual(['p2', 'p3']);
    expect(defaultPhoto([...ids, 'p4'], mapped('p1', 'p4'))).toBe('p1');
    expect(mappedFirst([...ids, 'p4'], mapped('p1', 'p4'))).toEqual(['p1', 'p4', 'p2', 'p3']);
  });

  it('no photos: null', () => {
    expect(defaultPhoto([], mapped())).toBeNull();
    expect(mappedFirst([], mapped())).toEqual([]);
  });
});
