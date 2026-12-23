// T-039 (D-209): automatic mapping only after the one-tap provider notice; the tap sends provider_consent + version.
import { describe, expect, it } from 'vitest';
import he from '../../messages/he.json';
import en from '../../messages/en.json';
import { createCloudClient, type CloudClient, type CloudHttp, type Job, type Photo, type Project } from './cloud';
import { MAP_CONSENT_VERSION, photosNeedingConsent, REASONS } from './shell';
import { createShellStore, mapConsentKey, photoDeviceKeys, type Kv } from './shellStore';

const photo = (id: string): Photo => ({ photo_id: id, project_id: 'j1', width: 1800, height: 1200, small_override: false, created_at: '' });
const job = (photoId: string, status: Job['status'], rid: string): Job =>
  ({ job_id: `job-${photoId}-${rid}`, kind: 'auto_map', status, request_id: rid, photo_id: photoId, attempts: 0, created_at: '' });

function setup(kvData = new Map<string, string>(), mapped: string[] = []) {
  const photos = [photo('p1'), photo('p2')];
  const project: Project = { project_id: 'j1', job_number: 1, title: '', training_consent: false, created_at: '', photos };
  const maps = new Set(mapped);
  const sent: { id: string; rid: string; version: string }[] = [];
  const client = {
    project: async () => project,
    getMap: async (id: string) => (maps.has(id) ? { photo_id: id, version: 1, source: 'auto', saved_at: '' } : null),
    autoMap: async (id: string, rid: string, version: string) => { sent.push({ id, rid, version }); return job(id, 'queued', rid); },
    job: async (jid: string) => { const [, pid, rid] = jid.split('-'); maps.add(pid!); return job(pid!, 'done', rid!); },
  } as unknown as CloudClient;
  const kv: Kv = { get: (k) => kvData.get(k) ?? null, set: (k, v) => void kvData.set(k, v), del: (k) => void kvData.delete(k) };
  let n = 0;
  const store = createShellStore({ client, kv, uuid: () => `u${++n}`, sleep: async () => {}, pollMs: 0 });
  return { store, sent, kvData };
}

describe('provider notice before automatic mapping (T-039)', () => {
  it('the client sends provider_consent: true and the notice version', async () => {
    const calls: { url: string; body?: string }[] = [];
    const http: CloudHttp = async (url, init) => {
      calls.push({ url, body: init?.body as string | undefined });
      return { ok: true, status: 202, json: async () => job('p1', 'queued', 'r1') };
    };
    await createCloudClient({ http, root: '/api/v1', token: async () => 'fake:u', lang: () => 'he' }).autoMap('p1', 'r1', MAP_CONSENT_VERSION);
    expect(calls[0]!.url).toBe('/api/v1/jobs/auto-map');
    expect(JSON.parse(calls[0]!.body!)).toEqual({ photo_id: 'p1', request_id: 'r1', provider_consent: true, consent_version: '2026-12-23' });   // D-217: the 30-day sentence = a new notice version
  });

  it('without the tap nothing is sent; the tap sends every unmapped photo with the version, once', async () => {
    const { store, sent, kvData } = setup(undefined, ['p2']);
    await store.getState().openProject('j1');
    await store.getState().startMaps();
    expect(sent).toEqual([]);
    expect(photosNeedingConsent(['p1', 'p2'], store.getState().maps, store.getState().jobs, store.getState().mapConsent)).toEqual(['p1']);
    await store.getState().consentToMaps(MAP_CONSENT_VERSION);
    expect(sent).toEqual([{ id: 'p1', rid: 'u1', version: MAP_CONSENT_VERSION }]);
    expect(kvData.get(mapConsentKey('p1'))).toBe(MAP_CONSENT_VERSION);
    expect(kvData.has(mapConsentKey('p2'))).toBe(false);                // already mapped: no consent asked or stored
    expect(photosNeedingConsent(['p1', 'p2'], store.getState().maps, store.getState().jobs, store.getState().mapConsent)).toEqual([]);
  });

  it('after a reload the stored tap re-attaches to the same request id (charged once), no new notice', async () => {
    const kvData = new Map<string, string>([[mapConsentKey('p1'), MAP_CONSENT_VERSION], ['ruler.req.auto_map.p1', 'kept']]);
    const { store, sent } = setup(kvData);
    await store.getState().openProject('j1');
    expect(store.getState().mapConsent).toEqual({ p1: MAP_CONSENT_VERSION });
    await store.getState().startMaps();
    expect(sent).toEqual([{ id: 'p1', rid: 'kept', version: MAP_CONSENT_VERSION }]);   // p2 has no tap: not sent
  });

  it('D-217: a tap stored for an older notice text does not count – the notice is shown again, nothing is sent', async () => {
    expect(MAP_CONSENT_VERSION).toBe('2026-12-23');
    const kvData = new Map<string, string>([[mapConsentKey('p1'), '2026-12-22'], ['ruler.req.auto_map.p1', 'kept']]);
    const { store, sent } = setup(kvData, ['p2']);
    await store.getState().openProject('j1');
    expect(store.getState().mapConsent).toEqual({});
    expect(photosNeedingConsent(['p1', 'p2'], store.getState().maps, store.getState().jobs, store.getState().mapConsent)).toEqual(['p1']);
    await store.getState().startMaps();
    expect(sent).toEqual([]);
    await store.getState().consentToMaps(MAP_CONSENT_VERSION);
    expect(sent).toEqual([{ id: 'p1', rid: 'kept', version: MAP_CONSENT_VERSION }]);
  });

  it('D-217: the privacy paragraph says Anthropic deletes the photo within 30 days, right after the training sentence', () => {
    type P = { privacy: { autoMap: { text: string } } };
    expect((en as unknown as P).privacy.autoMap.text).toContain('it may not use the photo to train its models. Anthropic deletes it within 30 days, unless it must keep it longer for safety or by law. Nothing');
    expect((he as unknown as P).privacy.autoMap.text).toContain('כדי לאמן את המודלים שלה. \u200fAnthropic מוחקת אותה תוך 30 יום, אלא אם עליה לשמור אותה יותר זמן מטעמי בטיחות או לפי חוק. שום');
  });

  it('the tap is a per-photo device key, deleted with the photo', () => {
    expect(photoDeviceKeys('p1')).toContain(mapConsentKey('p1'));
  });

  it('notice texts in HE and EN (owner-proposed wording), buttons, and the new reasons', () => {
    type M = { shell: { mapConsent: Record<string, string> }; reason: Record<string, string> };
    for (const m of [he, en] as unknown as M[]) {
      for (const k of ['title', 'text', 'send', 'cancel', 'ask', 'more']) expect(m.shell.mapConsent[k], k).toBeTruthy();
      for (const r of ['PROVIDER_CONSENT_REQUIRED', 'BLUR_FAILED']) expect(m.reason[r], r).toBeTruthy();
      expect(m.shell.mapConsent.text).toContain('Anthropic');
    }
    expect((en as unknown as M).shell.mapConsent.text).toBe('Automatic mapping sends a copy of the photo to Anthropic (an AI service) to mark the cabinet fronts. Before sending, we blur people, framed photos, papers and screens. Anthropic does not train models on it.');
    expect((he as unknown as M).shell.mapConsent.send).toBe('שלחו למיפוי');
    expect((en as unknown as M).shell.mapConsent.send).toBe('Send for mapping');
    expect((he as unknown as M).shell.mapConsent.cancel).toBe('ביטול');
    expect((he as unknown as M).shell.mapConsent.more).toBe('פרטים נוספים על הפרטיות');   // D-214: opens privacy.autoMap
    expect((en as unknown as M).shell.mapConsent.more).toBe('More about privacy');
    expect(REASONS).toContain('PROVIDER_CONSENT_REQUIRED');
    expect(REASONS).toContain('BLUR_FAILED');
  });

  it('D-214: the privacy paragraph on automatic mapping (owner-approved block B), without the "to verify" notes', () => {
    type P = { privacy: { autoMap: { title: string; text: string } } };
    const [h, e] = [he, en] as unknown as P[];
    expect(e!.privacy.autoMap.title).toBe('Automatic mapping');
    expect(h!.privacy.autoMap.title).toBe('מיפוי אוטומטי');
    expect(e!.privacy.autoMap.text).toBe('When you tap "Send for mapping", the app sends one copy of that photo to Anthropic, PBC (USA), which runs the AI model that marks the cabinet fronts. Before it is sent, our server automatically blurs people, faces, framed or printed photos, papers and screens it finds in the photo. The automatic blur can miss things, so please still avoid photographing them. Anthropic receives the photo only to make your map. Under Anthropic\'s commercial terms, it may not use the photo to train its models. Anthropic deletes it within 30 days, unless it must keep it longer for safety or by law. Nothing is sent unless you tap "Send for mapping". You can always draw the map yourself instead.');   // D-217 sentence added
    expect(h!.privacy.autoMap.text).toContain('Anthropic, PBC');
    for (const m of [h!, e!]) {
      expect(m.privacy.autoMap.text).not.toMatch(/[[\]]|to verify|לבדיקה/);
    }
    // the button named in the paragraph is the notice's own button
    expect(e!.privacy.autoMap.text).toContain(`"${(en as unknown as { shell: { mapConsent: { send: string } } }).shell.mapConsent.send}"`);
    expect(h!.privacy.autoMap.text).toContain(`"${(he as unknown as { shell: { mapConsent: { send: string } } }).shell.mapConsent.send}"`);
  });
});
