// The quote screens' single store: the engine client of the shell + the device stub for quote data (adapters/quoteStore.ts).
import { createDeviceQuoteBackend } from '../../adapters/quoteStore';
import { removeDeviceKeys, rewriteDeviceKeys } from '../../adapters/storage';
import { accountDeviceKeys, deleteAccount, jobQuoteKeys, withoutCustomerData, type DeleteAccountResult } from '../../core/account';
import { saveFeedback } from '../../adapters/feedback';
import { createCloudEditorApi } from '../../core/cloudEditor';
import { createEditorRegistry } from '../../core/editorRegistry';
import { createQuoteStore } from '../../core/quoteStore';
import { createEditorStore, type EditorStore } from '../../core/store';
import i18next from 'i18next';
import { countryOfLang } from '../../core/locale';
import { auth, client, shellStore } from '../shell/deps';
import { lockPrice } from './lock';
import { clearMeasurerAtLogin, isMeasuring } from './measurer';

export const quoteBackend = createDeviceQuoteBackend(async () => (await auth.session())?.userId ?? null);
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

/** The logout button: this login's job quotes and signatures leave the device first (settings + code hash stay,
 * scoped to the login). T-030 item 9: an expired or ended login keeps the quotes but loses the customer data in them
 * (forgetCustomerDataHere, run by the shell whenever there is no login). */
export async function signOutAndForget(): Promise<boolean> {
  if (isMeasuring()) return false;   // measurer mode: no logout until the carpenter's code ends it (T-016c)
  lockPrice();
  clearMeasurerAtLogin();   // no lock is on here (checked above); a new login starts in carpenter mode (T-016c)
  await quoteStore.getState().forget();
  quoteEditors.clear();
  editorApis.clear();
  await auth.signOut();
  return true;
}

/** T-030 item 9 (privacy): no login on this device – logged out, expired, ended by the engine, or the app opened
 * without one. The customer's name, signature and site note leave every job quote on the device (any login's: with no
 * login, nobody's quote may show them) and the open quote leaves memory. The carpenter's own quote work stays. False when
 * the device storage refused the change (nothing more can be done from here). */
export function forgetCustomerDataHere(): boolean {
  quoteStore.getState().forgetInMemory();
  quoteEditors.clear();
  editorApis.clear();
  try { rewriteDeviceKeys(jobQuoteKeys, withoutCustomerData); return true; } catch { return false; }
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
      if (userId) removeDeviceKeys((keys) => accountDeviceKeys(keys, userId));
      else throw new Error('NO_SESSION');   // unknown login: its keys can't be told apart, the screen says so
    },
    signOut: () => auth.signOut(),
  });
}
