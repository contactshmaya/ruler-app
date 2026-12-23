// The cloud app's single instances: login adapter, engine client, shell store.
import i18next from 'i18next';
import { createAuth } from '../../adapters/auth';
import { cloudHttp } from '../../adapters/cloudHttp';
import { connectFeedback } from '../../adapters/feedback';
import { appConfig } from '../../adapters/config';
import { deviceKv, newId, sleep } from '../../adapters/storage';
import { createCloudClient } from '../../core/cloud';
import { createShellStore } from '../../core/shellStore';
import { createStraightenStore } from '../../core/straighten';

export const auth = createAuth();
export const client = createCloudClient({
  http: cloudHttp,
  root: appConfig().engineRoot,
  token: () => auth.token(),
  lang: () => (i18next.language === 'en' ? 'en' : 'he'),
});
// T-047: feedback notes go to the engine through this client (device outbox until it answers OK)
connectFeedback(client);
export const shellStore = createShellStore({ client, kv: deviceKv, uuid: newId, sleep });
/** T-023: the "align fronts" step's own store (used only with the `straighten` flag on). */
export const straightenStore = createStraightenStore({ client, kv: deviceKv, uuid: newId, sleep });
export const flags = appConfig().flags;
