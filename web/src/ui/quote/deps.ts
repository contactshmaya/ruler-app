// The quote screens' single store: the engine client of the shell + the device stub for quote data (adapters/quoteStore.ts).
import { createDeviceQuoteBackend } from '../../adapters/quoteStore';
import { createQuoteStore } from '../../core/quoteStore';
import { auth, client } from '../shell/deps';

export const quoteBackend = createDeviceQuoteBackend(async () => (await auth.session())?.userId ?? null);
export const quoteStore = createQuoteStore({ client, backend: quoteBackend });
