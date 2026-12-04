// @NATIVE_MIGRATION navigation: mounts into the DOM with react-dom; native: AppRegistry / Expo root component.
import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import './index.css';
import './ui/i18n';
import App from './ui/App';

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
