import { fileURLToPath } from 'node:url';
import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

const page = (name: string) => fileURLToPath(new URL(name, import.meta.url));

// The UI calls the CrimeRadar API directly (CORS allows any origin). Set VITE_API_BASE to point it at
// another server, for example a local uvicorn on http://localhost:8000; the default is the live API.
export default defineConfig({
  // Relative paths, so the same build works at a site root (Render) or in a subfolder (GitHub Pages).
  base: './',
  plugins: [react()],
  worker: { format: 'es' },
  build: {
    rolldownOptions: {
      // Two pages: the map app and the disaster simulator (simulator.html).
      input: { main: page('index.html'), simulator: page('simulator.html') },
      output: { codeSplitting: { groups: [{ name: 'maplibre', test: /maplibre-gl/ }] } },
    },
    chunkSizeWarningLimit: 1200,
  },
  server: { port: 5173 },
  preview: { port: 4173 },
});
