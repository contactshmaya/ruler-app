// The quote screens' single store: the engine client of the shell + the device stub for quote data (adapters/quoteStore.ts).
import { createDeviceQuoteBackend } from '../../adapters/quoteStore';
import { createQuoteStore } from '../../core/quoteStore';
import { auth, client } from '../shell/deps';
import { lockPrice } from './lock';
import { clearMeasurerAtLogin, isMeasuring } from './measurer';

export const quoteBackend = createDeviceQuoteBackend(async () => (await auth.session())?.userId ?? null);
export const quoteStore = createQuoteStore({ client, backend: quoteBackend });

/** The logout button: this login's job quotes and signatures leave the device first (settings + code hash stay,
 * scoped to the login). An expired login (engine refusal) does not wipe them: the same carpenter logs in again. */
export async function signOutAndForget(): Promise<boolean> {
  if (isMeasuring()) return false;   // measurer mode: no logout until the carpenter's code ends it (T-016c)
  lockPrice();
  clearMeasurerAtLogin();   // no lock is on here (checked above); a new login starts in carpenter mode (T-016c)
  await quoteStore.getState().forget();
  await auth.signOut();
  return true;
}
