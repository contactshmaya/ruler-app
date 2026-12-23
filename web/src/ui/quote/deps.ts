// The quote screens' single store: the engine client of the shell + the device stub for quote data (adapters/quoteStore.ts).
import { createDeviceQuoteBackend } from '../../adapters/quoteStore';
import { lastLogin, removeDeviceKeys } from '../../adapters/storage';
import { accountDeviceKeys, deleteAccount, kitchenCopyKeys, type DeleteAccountResult } from '../../core/account';
import { saveFeedback } from '../../adapters/feedback';
import { createCloudEditorApi } from '../../core/cloudEditor';
import { createEditorRegistry } from '../../core/editorRegistry';
import { createQuoteStore } from '../../core/quoteStore';
import { createEditorStore, type EditorStore } from '../../core/store';
import i18next from 'i18next';
import { countryOfLang } from '../../core/locale';
import { mapConsentKeys } from '../../core/shellStore';
import { auth, client, shellStore } from '../shell/deps';
import { lockPrice } from './lock';
import { clearMeasurerAtLogin, isMeasuring } from './measurer';

// T-056: the price-screen code per account on the engine (the device keeps its offline copy)
export const quoteBackend = createDeviceQuoteBackend(async () => (await auth.session())?.userId ?? null, client);
// T-018: new settings and new quotes follow the account's country (the app language's home country if it can't be read)
export const quoteStore = createQuoteStore({ client, backend: quoteBackend,
  country: () => shellStore.getState().country ?? countryOfLang(i18next.language) });

/** T-009d r2: one editor store per photo for the Openings tab and the Drawing tab's W / B (core/editorRegistry.ts).
 * The engine's openings gate follows the core one: signed = the Openings tab opened this store's openings mode. */
const editorApis = new Map<string, ReturnType<typeof createCloudEditorApi>>();
export const quoteEditors = createEditorRegistry((photo) => {
  let st: EditorStore | null = null;
  const api = createCloudEditorApi({ client, photoUrl: () => '', feedback: saveFeedback, openingsSigned: () => !!st?.getState().openingsBy });
  api.photos.push(photo);
  editorApis.set(photo, api);
  st = createEditorStore(api);
  return st;
}, async (photo) => {
  // T-009d r3: the engine still has the version this store saved or loaded – keep it (and its undo) as it is
  const known = editorApis.get(photo)?.version(photo) ?? null;
  return known !== null && (await client.getMap(photo))?.version === known;
});

/** T-025: after the engine deleted a photo / a job, the copies on this device go too: the photo's editor store (its
 * map in memory) and, for a job, its quote and signature (the shell store already dropped request ids and state). */
export function forgetPhotoHere(photo: string): void {
  quoteEditors.drop(photo);
  editorApis.delete(photo);
}
export async function forgetJobHere(job: string, photos: string[]): Promise<void> {
  photos.forEach(forgetPhotoHere);
  await quoteStore.getState().forgetJob(job);
}

/** The logout button. D-201 (owner 2026-12-21, "Keep everything"): the device quotes stay whole – customer name,
 * signature and site note included – under this login's key prefix (`ruler.quote.<user id>.`), so they show again only
 * when the same account logs back in, never to another login on this device. Only the open quote and the editor
 * stores leave memory (forgetOpenQuoteHere), and the kitchen's device copies go (T-042 P1b, §6a). Account delete still removes this login's device data (deleteAccountHere). */
export async function signOutAndForget(): Promise<boolean> {
  if (isMeasuring()) return false;   // measurer mode: no logout until the carpenter's code ends it (T-016c)
  lockPrice();
  clearMeasurerAtLogin();   // no lock is on here (checked above); a new login starts in carpenter mode (T-016c)
  const userId = (await auth.session().catch(() => null))?.userId ?? null;
  forgetOpenQuoteHere();
  if (userId) forgetKitchenCopiesHere(userId);   // T-042 P1b: this login's kitchen copies, by its own id
  await auth.signOut();
  return true;
}

/** No login on this device – logged out, expired, ended by the engine (NOT_INVITED …), or the app opened without one.
 * D-201: nothing on the device changes (each login's quotes stay whole under its own key prefix); the open quote and
 * the editor stores leave memory, so the next login only ever sees what its own key prefix holds. */
export function forgetOpenQuoteHere(): void {
  quoteStore.getState().forgetInMemory();
  quoteEditors.clear();
  editorApis.clear();
  forgetMapConsentHere();
  forgetKitchenCopiesHere();
}

/** T-042 P1b (app-CLAUDE §6a): the kitchen's device copies of the login that ends (the device's last login: the logout
 * button runs this before the login is gone) are deleted, like the map copies above (quoteEditors.clear: dropped
 * whether synced or not). The engine keeps the last saved kitchen. A blocked storage kept nothing to remove. */
export function forgetKitchenCopiesHere(userId: string | null = lastLogin()): void {
  try { removeDeviceKeys((keys) => kitchenCopyKeys(keys, userId)); } catch { /* storage blocked */ }
}

/** T-039 QA (Vera): every way a login ends (the logout button, expiry, an engine refusal, account delete, the app opened
 * without a login) runs forgetOpenQuoteHere, so the provider-notice taps never outlive a login: every
 * `ruler.mapConsent.<photo>` device key and the in-memory taps go. A blocked storage keeps nothing to remove. */
export function forgetMapConsentHere(): void {
  try { removeDeviceKeys(mapConsentKeys); } catch { /* storage blocked: the keys could not be written either */ }
  shellStore.getState().forgetMapConsent();
}

/** T-030 (app-CLAUDE §6, privacy B1): delete the account and all its data. The engine deletes first; only after its
 * yes do this login's device copies go (quotes, signatures, settings, code, request ids, feedback outbox, measurer
 * lock, editor stores in memory), then the login ends. A refusal keeps everything (core/account.ts). */
export async function deleteAccountHere(): Promise<DeleteAccountResult> {
  const userId = (await auth.session().catch(() => null))?.userId ?? null;
  return deleteAccount({
    client,
    async clearDevice() {
      lockPrice();
      clearMeasurerAtLogin();
      quoteEditors.clear();
      editorApis.clear();
      await quoteStore.getState().forget();
      forgetMapConsentHere();               // T-039 QA: the provider-notice taps go too
      if (userId) removeDeviceKeys((keys) => accountDeviceKeys(keys, userId));
      else throw new Error('NO_SESSION');   // unknown login: its keys can't be told apart, the screen says so
    },
    signOut: () => auth.signOut(),
  });
}
