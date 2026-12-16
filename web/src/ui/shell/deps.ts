// The cloud app's single instances: login adapter, engine client, shell store.
import i18next from 'i18next';
import { createAuth } from '../../adapters/auth';
import { cloudHttp } from '../../adapters/cloudHttp';
import { appConfig } from '../../adapters/config';
import { deviceKv, newId, sleep } from '../../adapters/storage';
import { createCloudClient } from '../../core/cloud';
import { createShellStore } from '../../core/shellStore';

export const auth = createAuth();
export const client = createCloudClient({
  http: cloudHttp,
  root: appConfig().engineRoot,
  token: () => auth.token(),
  lang: () => (i18next.language === 'en' ? 'en' : 'he'),
});
export const shellStore = createShellStore({ client, kv: deviceKv, uuid: newId, sleep });
