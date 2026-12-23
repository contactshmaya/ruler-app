import { describe, expect, it } from 'vitest';
import { defaultPhoto, mappedFirst, mappedPhotos, photoNumbers } from './photoPick';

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

describe('T-044 one photo number (Vera, P1b): the place in the job\'s photo list, every photo counted', () => {
  it('photo 1 has no map: the mapped photos 2 and 3 keep "Photo 2" and "Photo 3" (never 1 and 2)', () => {
    const no = photoNumbers(ids);
    expect(mappedPhotos(ids, mapped('p2', 'p3')).map((id) => no.get(id))).toEqual([2, 3]);
    expect(no.get('p1')).toBe(1);
    expect(no.get('p9')).toBeUndefined();
  });

  it('job order as given (the app sorts the job\'s photos by when they were taken, as the engine does)', () => {
    expect([...photoNumbers(['b', 'a', 'c'])]).toEqual([['b', 1], ['a', 2], ['c', 3]]);
    expect(photoNumbers([]).size).toBe(0);
  });
});

