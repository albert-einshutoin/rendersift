import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import { resolve } from 'node:path';
import { sharedHead } from '../shared-head.js';

const pages = ['r01-dashboard', 'r02-wizard', 'r03-router', 'r04-fetch', 'p5'];

export default defineConfig({
  base: '/apps/react/',
  plugins: [react(), sharedHead()],
  build: {
    outDir: 'dist',
    emptyOutDir: true,
    rollupOptions: { input: Object.fromEntries(pages.map((p) => [p, resolve(import.meta.dirname, `${p}.html`)])) },
  },
});
