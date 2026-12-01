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

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
