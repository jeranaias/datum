// Single source of truth for Datum site paths, repository metadata, navigation, docs manifest, and OG cards.

export const SITE_ORIGIN = 'https://jeranaias.github.io';
export const SITE_BASE = '/datum';
export const SITE_BASE_SLASH = `${SITE_BASE}/`;

export const REPO_SLUG = 'jeranaias/datum';
export const REPO_URL = `https://github.com/${REPO_SLUG}`;
export const REPO_BLOB_MAIN = `${REPO_URL}/blob/main/`;

export const DEMO_ROUTE = 'demo/';
export const DEMO_APP_REL = 'demo/app/';
export const SHEETS = 5;

export const DOC_PAGES = [
  { src: 'docs/QUICKSTART.md', slug: 'quickstart', nav: 'Quickstart', order: 1 },
  { src: 'docs/CONCEPTS.md', slug: 'concepts', nav: 'Core concepts', order: 2 },
  { src: 'docs/ARCHITECTURE.md', slug: 'architecture', nav: 'Architecture', order: 3 },
  { src: 'docs/STATUS.md', slug: 'status', nav: 'Measured status', order: 4 },
  { src: 'docs/MCP.md', slug: 'mcp', nav: 'MCP server', order: 5 },
  { src: 'docs/RELEASE_NOTES.md', slug: 'release-notes', nav: 'Release notes', order: 6 },
  { src: 'examples/delta_uav/README.md', slug: 'delta-uav', nav: 'Example delta UAV', order: 7 },
];

export const DOC_SLUGS = DOC_PAGES.map((p) => p.slug);
export const DOC_SLUG_BY_SRC = Object.fromEntries(DOC_PAGES.map((p) => [p.src, p.slug]));

export const NAV_ITEMS = [
  { label: 'Overview', href: '/' },
  { label: 'Pillars', href: '/pillars/' },
  { label: 'Demo', href: `/${DEMO_ROUTE}` },
  { label: 'Docs', href: `/docs/${DOC_PAGES[0].slug}/` },
  { label: 'Status', href: '/status/' },
];

export const OG_PAGES = {
  index: ['Datum', 'Parameters in. Staleness cascades, 4-pillar readiness and signed evidence packs out.'],
  pillars: ['Four-pillar verification', 'Aircraft, Software & model, Drawings, and Build & manufacturing gated by plain files.'],
  demo: ['Read-only live demo', 'Explore the 11-page Datum UI on Example delta UAV directly in your browser.'],
  docs: ['Documentation', 'Quickstart, core concepts, architecture, measured status, and zero-dependency MCP server.'],
  status: ['Measured status', 'Verified test baselines, implemented capabilities, and honest programme limitations.'],
};

export function docHref(slug) {
  if (!DOC_SLUGS.includes(slug)) {
    throw new Error(`Unknown docs slug ${JSON.stringify(slug)}; expected one of ${DOC_SLUGS.join(', ')}`);
  }
  return `docs/${slug}/`;
}
