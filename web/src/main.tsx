// @NATIVE_MIGRATION navigation: mounts into the DOM with react-dom; native: AppRegistry / Expo root component.
// Two apps in one build: the local map editor (/, this PC's server) and the cloud app shell (/app, engine API v1).
// T-038: a production build has only the shell (any path goes to /app, core/entry.ts); the local editor's file is
// loaded behind __PRODUCTION_BUILD__, so the bundler drops it and the local editor API from production builds.
import { lazy, StrictMode, Suspense } from 'react';
import { createRoot } from 'react-dom/client';
import './index.css';
import './ui/i18n';
import { pageEntry } from './adapters/nav';
import { appConfig } from './adapters/config';
import { setGlassFlag } from './core/glass';

setGlassFlag(appConfig().glass);   // T-024 feature flag (build config)

const Shell = lazy(() => import('./ui/shell/Shell'));
const SimApp = lazy(() => import('./ui/sim/SimApp'));          // T-073: the maker-site simulator (/s/<maker>)
const LocalEditor = __PRODUCTION_BUILD__ ? null : lazy(() => import('./ui/LocalEditor'));

const entry = pageEntry(__PRODUCTION_BUILD__);

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <Suspense fallback={null}>
      {entry.page === 'sim' && entry.maker ? <SimApp maker={entry.maker} />
        : entry.page === 'editor' && LocalEditor ? <LocalEditor /> : <Shell />}
    </Suspense>
  </StrictMode>,
);
