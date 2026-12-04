// @ts-check
import { defineConfig } from 'astro/config';

// GitHub Pages project site: https://jeranaias.github.io/datum/
export default defineConfig({
  site: 'https://jeranaias.github.io',
  base: '/datum',
  trailingSlash: 'always',
  build: { inlineStylesheets: 'always' },
  markdown: { syntaxHighlight: false },
  server: { allowedHosts: true },
  vite: { preview: { allowedHosts: true } },
});
