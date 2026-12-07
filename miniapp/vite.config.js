import { miniappManifest } from '@heybox/hb-sdk/vite';
import { defineConfig } from 'vite';
import pkg from './package.json';

export default defineConfig({
  base: './',
  plugins: [miniappManifest()],
  define: {
    __APP_VERSION__: JSON.stringify(pkg.version),
  },
});
