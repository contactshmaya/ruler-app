// T-040 (owner's first live test): the scale's step lock, the approve button's missing steps, the business header.
import { describe, expect, it } from 'vitest';
import { businessHeader, businessPatch, emptyBusiness, logoFileProblem, logoUrl } from './business';
import { canSign, scaleMeasured, signMissing } from './quoteFlow';

describe('T-040 item 7: what is still missing before "Approve and sign"', () => {
  const sig = [[[0.1, 0.1], [0.5, 0.4]]] as [number, number][][];
  it('names each missing step in screen order; none missing = can sign', () => {
    expect(signMissing('', [], false)).toEqual(['name', 'signature', 'agree']);
    expect(signMissing('', sig, false)).toEqual(['name', 'agree']);          // the owner's case: signed only
    expect(signMissing('  ', sig, true)).toEqual(['name']);
    expect(signMissing('Synthetic Customer', [[[0.2, 0.2]]], true)).toEqual(['signature']);   // a dot is no signature
    expect(signMissing('Synthetic Customer', sig, true)).toEqual([]);
    expect(canSign('Synthetic Customer', sig, true)).toBe(true);
    expect(canSign('Synthetic Customer', sig, false)).toBe(false);
  });
});

describe('T-040 item 2: the tile step opens only after a front is measured', () => {
  it('needs a front and a real width', () => {
    expect(scaleMeasured(null)).toBe(false);
    expect(scaleMeasured({ frontId: '', widthMm: 430 })).toBe(false);
    expect(scaleMeasured({ frontId: 'N7', widthMm: 0 })).toBe(false);
    expect(scaleMeasured({ frontId: 'N7', widthMm: Number.NaN })).toBe(false);
    expect(scaleMeasured({ frontId: 'N7', widthMm: 430 })).toBe(true);
  });
});

describe('T-040 item 4: business details', () => {
  it('sends only changed fields, trimmed and cut to the table caps', () => {
    const saved = { ...emptyBusiness(), name: 'Shop', phone: '050' };
    expect(businessPatch(saved, { name: 'Shop ', phone: '050', email: '', address: '', tax_id: ' 512345678 ' }))
      .toEqual({ tax_id: '512345678' });
    expect(businessPatch(saved, { name: 'x'.repeat(130), phone: '050', email: '', address: '', tax_id: '' }).name).toHaveLength(120);
  });
  it('T-040b: the details save never carries the logo (only the five text fields)', () => {
    const saved = { ...emptyBusiness(), has_logo: true, logo_type: 'image/png' };
    const p = businessPatch(saved, { name: 'a', phone: 'b', email: 'c', address: 'd', tax_id: 'e' });
    expect(Object.keys(p).sort()).toEqual(['address', 'email', 'name', 'phone', 'tax_id']);
  });
  it('the header: engine name first, the device name as fallback; empty lines left out', () => {
    expect(businessHeader(null, ' Old name ')).toEqual({ name: 'Old name', contact: [], address: '', taxId: null });
    const b = { ...emptyBusiness(), name: 'נגרות', phone: '050-0000000', email: '', address: 'רחוב 1', tax_id: '512345678' };
    expect(businessHeader(b, 'Old name')).toEqual({ name: 'נגרות', contact: ['050-0000000'], address: 'רחוב 1', taxId: '512345678' });
  });
  it('logo files: type and size told before sending; the logo path changes with each save', () => {
    expect(logoFileProblem(1000, 'image/png')).toBeNull();
    expect(logoFileProblem(1000, 'image/gif')).toBe('LOGO_TYPE');
    expect(logoFileProblem(4 * 1024 * 1024, 'image/jpeg')).toBe('LOGO_TOO_LARGE');
    expect(logoFileProblem(0, 'image/jpeg')).toBe('LOGO_TYPE');
    expect(logoUrl('/x/logo', emptyBusiness())).toBeNull();
    expect(logoUrl('/x/logo', { ...emptyBusiness(), has_logo: true, updated_at: '2026-12-22T10:00:00+00:00' }))
      .toBe('/x/logo?v=2026-12-22T10%3A00%3A00%2B00%3A00');
  });
});
