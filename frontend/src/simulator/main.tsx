import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import SimulatorApp from './SimulatorApp';
import '@fontsource-variable/atkinson-hyperlegible-next';
import './simulator.css';

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <SimulatorApp />
  </StrictMode>,
);
