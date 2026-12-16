// @ts-check
import { defineConfig } from 'astro/config';
import { SITE_BASE, SITE_ORIGIN } from './src/site-config.mjs';

// GitHub Pages project site: https://jeranaias.github.io/datum/
export default defineConfig({
  site: SITE_ORIGIN,
  base: SITE_BASE,
  trailingSlash: 'always',
  build: { inlineStylesheets: 'always' },
  // Intentional: keeps the zero-CDN static bundle minimal; code blocks rely on monospace .prose pre styling.
  markdown: { syntaxHighlight: false },
  server: { allowedHosts: ['localhost', '127.0.0.1'] },
  vite: { preview: { allowedHosts: ['localhost', '127.0.0.1'] } },
});
