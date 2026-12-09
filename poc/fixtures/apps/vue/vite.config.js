import { defineConfig } from 'vite';
import vue from '@vitejs/plugin-vue';
import { resolve } from 'node:path';
import { sharedHead } from '../shared-head.js';

const pages = ['v01-board', 'v02-settings', 'p5'];

export default defineConfig({
  base: '/apps/vue/',
  plugins: [vue(), sharedHead()],
  build: {
    outDir: 'dist',
    emptyOutDir: true,
    rollupOptions: { input: Object.fromEntries(pages.map((p) => [p, resolve(import.meta.dirname, `${p}.html`)])) },
  },
});
