// The quote screens' single store: the engine client of the shell + the device stub for quote data (adapters/quoteStore.ts).
import { createDeviceQuoteBackend } from '../../adapters/quoteStore';
import { saveFeedback } from '../../adapters/feedback';
import { createCloudEditorApi } from '../../core/cloudEditor';
import { createEditorRegistry } from '../../core/editorRegistry';
import { createQuoteStore } from '../../core/quoteStore';
import { createEditorStore, type EditorStore } from '../../core/store';
import { auth, client } from '../shell/deps';
import { lockPrice } from './lock';
import { clearMeasurerAtLogin, isMeasuring } from './measurer';

export const quoteBackend = createDeviceQuoteBackend(async () => (await auth.session())?.userId ?? null);
export const quoteStore = createQuoteStore({ client, backend: quoteBackend });

/** T-009d r2: one editor store per photo for the Openings tab and the Drawing tab's W / B (core/editorRegistry.ts).
 * The engine's openings gate follows the core one: signed = the Openings tab opened this store's openings mode. */
export const quoteEditors = createEditorRegistry((photo) => {
  let st: EditorStore | null = null;
  const api = createCloudEditorApi({ client, photoUrl: () => '', feedback: saveFeedback, openingsSigned: () => !!st?.getState().openingsBy });
  api.photos.push(photo);
  st = createEditorStore(api);
  return st;
});

/** The logout button: this login's job quotes and signatures leave the device first (settings + code hash stay,
 * scoped to the login). An expired login (engine refusal) does not wipe them: the same carpenter logs in again. */
export async function signOutAndForget(): Promise<boolean> {
  if (isMeasuring()) return false;   // measurer mode: no logout until the carpenter's code ends it (T-016c)
  lockPrice();
  clearMeasurerAtLogin();   // no lock is on here (checked above); a new login starts in carpenter mode (T-016c)
  await quoteStore.getState().forget();
  quoteEditors.clear();
  await auth.signOut();
  return true;
}
