// T-040 item 4: the carpenter's business details on the customer's estimate. No DOM: the screens call the engine
// through the cloud client (GET / PUT /me/business, the logo routes); this file holds the rules they share.
import { BUSINESS_MAX, LOGO_MAX_BYTES, type Business, type BusinessUpdate } from './cloud';

export const BUSINESS_FIELDS = ['name', 'phone', 'email', 'address', 'tax_id'] as const;
export type BusinessField = (typeof BUSINESS_FIELDS)[number];
export const LOGO_TYPES = ['image/png', 'image/jpeg', 'image/heic', 'image/heif'] as const;

export const emptyBusiness = (): Business =>
  ({ name: '', phone: '', email: '', address: '', tax_id: '', has_logo: false, logo_type: null, updated_at: null });

/** The fields that differ from what the engine holds, trimmed and cut to the table's caps (never refused). */
export function businessPatch(saved: Business, edit: Record<BusinessField, string>): BusinessUpdate {
  const out: BusinessUpdate = {};
  for (const k of BUSINESS_FIELDS) {
    const v = edit[k].trim().slice(0, BUSINESS_MAX[k]);
    if (v !== saved[k]) out[k] = v;
  }
  return out;
}

/** A logo file the engine would refuse, told before it is sent (the engine checks again). */
export function logoFileProblem(size: number, type: string): 'LOGO_TOO_LARGE' | 'LOGO_TYPE' | null {
  if (type && !(LOGO_TYPES as readonly string[]).includes(type.toLowerCase())) return 'LOGO_TYPE';
  if (size > LOGO_MAX_BYTES) return 'LOGO_TOO_LARGE';
  if (size <= 0) return 'LOGO_TYPE';
  return null;
}

/** The estimate's header: the business name (the engine's, else the older device-only name from the quote
 * settings) and its contact lines, empty ones left out. `taxId` is the label + number when there is one. */
export interface BusinessHeader { name: string; contact: string[]; address: string; taxId: string | null }
export function businessHeader(b: Business | null, deviceName: string): BusinessHeader {
  const name = (b?.name || deviceName || '').trim();
  return {
    name,
    contact: [b?.phone ?? '', b?.email ?? ''].map((x) => x.trim()).filter(Boolean),
    address: (b?.address ?? '').trim(),
    taxId: (b?.tax_id ?? '').trim() || null,
  };
}

/** Path of the logo image with the save time, so a new logo is fetched again (the image adapter keys on the path). */
export const logoUrl = (path: string, b: Business | null): string | null =>
  b?.has_logo ? `${path}?v=${encodeURIComponent(b.updated_at ?? '')}` : null;
