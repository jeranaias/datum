// Collect live site data from git, web/src/demoData.json, source registries, and docs/images/.
import { execSync } from 'node:child_process';
import { copyFileSync, existsSync, mkdirSync, readdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { DEMO_APP_REL } from '../src/site-config.mjs';

const site = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const repo = resolve(site, '..');
const pub = join(site, 'public');
const mediaDir = join(pub, 'media');
const dataDir = join(site, 'src', 'data');
mkdirSync(dataDir, { recursive: true });
mkdirSync(mediaDir, { recursive: true });

// 1. Build info for the title block
let commit = process.env.GITHUB_SHA?.slice(0, 7) || '';
try {
  const gitHead = execSync('git rev-parse --short HEAD', { cwd: repo, encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] }).trim();
  if (gitHead) commit = gitHead;
} catch (err) {
  const msg = err instanceof Error ? err.message : String(err);
  console.warn(`sync-data: git rev-parse unavailable (${msg}); using ${commit || 'unavailable'}`);
}
if (!commit) {
  if (process.env.CI) {
    console.error('sync-data: unable to determine git commit SHA in CI environment');
    process.exit(1);
  }
  commit = 'unavailable';
}
const buildMeta = { commit, date: new Date().toISOString().slice(0, 10) };
writeFileSync(join(dataDir, 'build.json'), JSON.stringify(buildMeta, null, 2));

// 2. Copy light/dark WebP UI captures & walkthrough GIF into public/media/ (prune stale files first)
const imagesDir = join(repo, 'docs', 'images');
const mediaFiles = existsSync(imagesDir)
  ? readdirSync(imagesDir).filter((n) => /\.(webp|gif|png|jpe?g)$/i.test(n))
  : [];
const mediaSet = new Set(mediaFiles);
for (const existing of readdirSync(mediaDir)) {
  if (!mediaSet.has(existing)) rmSync(join(mediaDir, existing), { force: true });
}
let copied = 0;
for (const f of mediaFiles) {
  copyFileSync(join(imagesDir, f), join(mediaDir, f));
  copied++;
}

// 3. Derive adapter, importer, MCP tool, and web UI section counts from canonical source files
function parseDictKeys(pyText, varName) {
  const match = pyText.match(
    new RegExp(`${varName}\\b[^=]*=\\s*(?:MappingProxyType\\s*\\()?\\{([\\s\\S]*?)\\n\\}\\)?`),
  );
  if (!match) return [];
  return Array.from(match[1].matchAll(/"([a-z0-9_]+)"\s*:/g), (m) => m[1]);
}

function deriveSourceCounts() {
  const adaptersInitPath = join(repo, 'src', 'datum', 'adapters', '__init__.py');
  const mcpPath = join(repo, 'src', 'datum', 'mcp.py');
  const appTsxPath = join(repo, 'web', 'src', 'App.tsx');

  let adapters = null;
  let importers = null;
  if (existsSync(adaptersInitPath)) {
    const txt = readFileSync(adaptersInitPath, 'utf8');
    const allAdapters = parseDictKeys(txt, 'ADAPTERS');
    const impList = parseDictKeys(txt, 'IMPORTERS');
    const impSet = new Set(impList);
    importers = impList.length || null;
    adapters = allAdapters.length ? allAdapters.filter((k) => !impSet.has(k)).length : null;
  }

  let mcpTools = null;
  if (existsSync(mcpPath)) {
    const txt = readFileSync(mcpPath, 'utf8');
    const toolsBlock = txt.match(/TOOLS\b[^=]*=\s*\[([\s\S]*?)\n\]/);
    if (toolsBlock) {
      mcpTools = Array.from(toolsBlock[1].matchAll(/"name"\s*:/g)).length;
    }
  }

  let uiSections = null;
  if (existsSync(appTsxPath)) {
    const txt = readFileSync(appTsxPath, 'utf8');
    const navBlock = txt.match(/const NAV\b[^=]*=\s*\[([\s\S]*?)\n\];/);
    if (navBlock) {
      uiSections = Array.from(navBlock[1].matchAll(/\{\s*to:/g)).length;
    }
  }

  return { adapters, importers, mcpTools, uiSections };
}

// 4. Extract real live metrics & seeded demo state from web/src/demoData.json
const demoJsonPath = join(repo, 'web', 'src', 'demoData.json');
let demo = null;
if (!existsSync(demoJsonPath)) {
  console.warn(`sync-data: ${demoJsonPath} not found; writing unavailable demo metrics`);
} else {
  try {
    demo = JSON.parse(readFileSync(demoJsonPath, 'utf8'));
  } catch (err) {
    const msg = err instanceof Error ? err.message : String(err);
    throw new Error(`Failed to parse ${demoJsonPath}: ${msg}`);
  }
}

const readiness = demo?.['/readiness'] ?? null;
const summary = demo?.['/summary'] ?? null;
const stale = demo?.['/stale'] ?? null;
const reqs = Array.isArray(demo?.['/requirements']) ? demo['/requirements'] : null;
const runs = Array.isArray(demo?.['/runs']) ? demo['/runs'] : null;
const decisions = Array.isArray(demo?.['/decisions']) ? demo['/decisions'] : null;
const issues = Array.isArray(demo?.['/issues']) ? demo['/issues'] : null;
const sourceCounts = deriveSourceCounts();

function countAnalyses(analysesSummary) {
  if (!analysesSummary || typeof analysesSummary !== 'object') return null;
  if (typeof analysesSummary.total === 'number') return analysesSummary.total;
  return Object.entries(analysesSummary)
    .filter(([k, v]) => k !== 'total' && typeof v === 'number')
    .reduce((acc, [, v]) => acc + v, 0);
}

const analysesTotal = countAnalyses(summary?.counts?.analyses);
const analysesStale = summary?.counts?.analyses
  ? (summary.counts.analyses.stale ?? 0) + (summary.counts.analyses.upstream ?? 0)
  : null;

function normalizeActor(actor) {
  if (typeof actor === 'string') return actor;
  if (actor && typeof actor === 'object') {
    if (typeof actor.label === 'string' && actor.label) return actor.label;
    if (typeof actor.name === 'string' && actor.name) return actor.name;
    console.warn(`sync-data: unexpected actor shape ${JSON.stringify(actor)}`);
    return JSON.stringify(actor);
  }
  return '';
}

const packsDir = join(repo, 'web', 'public', 'packs');
const knownPacks = new Set(
  existsSync(packsDir)
    ? readdirSync(packsDir).filter((f) => f.endsWith('.html')).map((f) => f.slice(0, -5))
    : [],
);

const siteData = {
  hasDemoData: Boolean(demo && readiness && summary),
  commit,
  project: summary?.project ?? { name: 'Example delta UAV', current_issue: null, active_variant: 'baseline' },
  counts: {
    pillars: Array.isArray(readiness?.pillars) ? readiness.pillars.length : null,
    analyses: analysesTotal,
    analysesStale,
    requirements: reqs ? reqs.length : null,
    runs: runs ? runs.length : null,
    decisions: decisions ? decisions.length : null,
    issues: issues ? issues.length : null,
    adapters: sourceCounts.adapters,
    importers: sourceCounts.importers,
    mcpTools: sourceCounts.mcpTools,
    uiSections: sourceCounts.uiSections,
  },
  pillars: (Array.isArray(readiness?.pillars) ? readiness.pillars : []).map((p) => ({
    id: p.id,
    title: p.label ?? p.title ?? p.id,
    status: p.status,
    counts: p.counts ?? {},
    blockers: typeof p.blockers === 'number' ? p.blockers : 0,
    stale_analyses: Array.isArray(p.stale_analyses) ? p.stale_analyses : [],
    requirements: (Array.isArray(p.requirements) ? p.requirements : []).map((r) => ({
      id: r.id,
      title: r.title,
      status: r.status,
      value: r.value,
      unit: r.unit ?? '',
      describe: r.describe ?? '',
      waivable: r.waivable !== false,
      turns_green: r.what_turns_green ?? r.turns_green ?? '',
      worst_failure: r.failures?.[0]?.detail ?? null,
    })),
  })),
  staleRows: (stale?.details ?? []).slice(0, 8).map((row) => ({
    analysis: row.analysis,
    kind: row.kind,
    input: row.name,
    detail: row.detail,
  })),
  ripple: summary?.ripple ?? null,
  requirements: (reqs ?? []).map((r) => ({
    id: r.id,
    title: r.title,
    domain: r.domain,
    status: r.status,
    value: r.value,
    unit: r.unit ?? '',
    describe: r.describe ?? '',
    waivable: r.waivable !== false,
  })),
  issues: (issues ?? []).map((i) => ({
    name: i.name,
    variant: i.variant,
    time: i.time,
    actor: normalizeActor(i.actor),
    manifest_sha256: i.manifest ?? i.manifest_sha256 ?? '',
    pack_rel: knownPacks.has(i.name) ? `${DEMO_APP_REL}packs/${encodeURIComponent(i.name)}.html` : null,
  })),
};

if (!siteData.hasDemoData) {
  const why = `sync-data: demo data missing or incomplete (${demoJsonPath} needs /readiness and /summary); run web/scripts/export_demo_data.py first`;
  if (process.env.CI) {
    console.error(`${why}. Refusing to build a site with unknown counts in CI.`);
    process.exit(1);
  }
  console.warn(`${why}. Live counts will render as unknown.`);
}

writeFileSync(join(dataDir, 'site.json'), JSON.stringify(siteData, null, 2));
console.log(
  `sync-data: ${copied} media files, ${siteData.counts.pillars ?? 'n/a'} pillars, ${siteData.counts.analyses ?? 'n/a'} analyses, ${siteData.counts.requirements ?? 'n/a'} reqs, ${siteData.counts.runs ?? 'n/a'} runs, commit ${commit}`,
);
