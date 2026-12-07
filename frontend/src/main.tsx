import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import App from './App';
import '@fontsource-variable/fraunces/soft.css';
import '@fontsource-variable/fraunces/soft-italic.css';
import '@fontsource-variable/atkinson-hyperlegible-next';
import './styles/app.css';
import './styles/crimeradar.css';
import './styles/easy.css';
import './styles/theme.css';
import './styles/controls.css';
import './styles/panel.css';
import './styles/dial.css';
import './styles/companion.css';
import './styles/team.css';
import './styles/sheet.css';
import './styles/navigation.css';
import './styles/reports.css';
import './styles/simple.css';

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);

// Installable app: a service worker keeps the app's own files so it opens without a connection (public/sw.js).
// Production builds only, so the dev server always serves fresh code.
if (import.meta.env.PROD && 'serviceWorker' in navigator) {
  window.addEventListener('load', () => {
    navigator.serviceWorker.register(`${import.meta.env.BASE_URL}sw.js`).catch(() => undefined);
  });
}
