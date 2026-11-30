import { fileURLToPath } from 'node:url';
import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

const page = (name: string) => fileURLToPath(new URL(name, import.meta.url));

// The app calls the CrimeRadar API directly (VITE_API_BASE, see src/api.ts). The hosted API allows any origin, so the dev server needs no proxy.
export default defineConfig({
  plugins: [react()],
  worker: { format: 'es' },
  build: {
    rolldownOptions: {
      // Two pages: the app and the CrimeRadar Simulator demo (served at /simulator.html).
      input: { main: page('index.html'), simulator: page('simulator.html') },
      output: { codeSplitting: { groups: [{ name: 'maplibre', test: /maplibre-gl/ }] } },
    },
    chunkSizeWarningLimit: 1200,
  },
  server: { port: 5173 },
  // `vite preview` serves the production build.
  preview: { port: 4173, strictPort: true },
});
