// @NATIVE_MIGRATION navigation: mounts into the DOM with react-dom; native: AppRegistry / Expo root component.
// Two apps in one build: the local map editor (/, this PC's server) and the cloud app shell (/app, engine API v1).
import { lazy, StrictMode, Suspense } from 'react';
import { createRoot } from 'react-dom/client';
import './index.css';
import './ui/i18n';
import App from './ui/App';
import { isShellPage } from './adapters/nav';
import { appConfig } from './adapters/config';
import { setGlassFlag } from './core/glass';

setGlassFlag(appConfig().glass);   // T-024 feature flag (build config)

const Shell = lazy(() => import('./ui/shell/Shell'));

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    {isShellPage() ? <Suspense fallback={null}><Shell /></Suspense> : <App />}
  </StrictMode>,
);
