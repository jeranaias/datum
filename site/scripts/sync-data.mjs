// Collect live site data from git, web/src/demoData.json, and docs/images/.
import { execSync } from 'node:child_process';
import { copyFileSync, existsSync, mkdirSync, readdirSync, readFileSync, writeFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const site = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const repo = resolve(site, '..');
const pub = join(site, 'public');
const dataDir = join(site, 'src', 'data');
mkdirSync(dataDir, { recursive: true });
mkdirSync(join(pub, 'media'), { recursive: true });

// 1. Build info for the title block
let commit = process.env.GITHUB_SHA?.slice(0, 7) || 'dev';
try { commit = execSync('git rev-parse --short HEAD', { cwd: repo }).toString().trim(); } catch {}
writeFileSync(join(dataDir, 'build.json'), JSON.stringify({ commit, date: new Date().toISOString().slice(0, 10) }, null, 2));

// 2. Copy light/dark WebP UI captures & walkthrough GIF into public/media/
const imagesDir = join(repo, 'docs', 'images');
let copied = 0;
if (existsSync(imagesDir)) {
  for (const f of readdirSync(imagesDir).filter((n) => /\.(webp|gif|png|jpe?g)$/i.test(n))) {
    copyFileSync(join(imagesDir, f), join(pub, 'media', f));
    copied++;
  }
}

// 3. Extract real live metrics & seeded demo state from web/src/demoData.json
const demoJsonPath = join(repo, 'web', 'src', 'demoData.json');
let demo = null;
if (existsSync(demoJsonPath)) {
  demo = JSON.parse(readFileSync(demoJsonPath, 'utf8'));
}

const readiness = demo?.['/readiness'] ?? null;
const summary = demo?.['/summary'] ?? null;
const stale = demo?.['/stale'] ?? null;
const home = demo?.['/home'] ?? null;
const reqs = demo?.['/requirements'] ?? [];
const runs = demo?.['/runs'] ?? [];
const decisions = demo?.['/decisions'] ?? [];
const issues = demo?.['/issues'] ?? [];

const siteData = {
  project: summary?.project ?? { name: 'Example delta UAV', current_issue: 'A.2', active_variant: 'baseline' },
  counts: {
    pillars: readiness?.pillars?.length ?? 4,
    analyses: summary?.counts?.analyses ? Object.values(summary.counts.analyses).reduce((a, b) => a + b, 0) : 9,
    analysesStale: (summary?.counts?.analyses?.stale ?? 0) + (summary?.counts?.analyses?.upstream ?? 0),
    requirements: reqs.length || 12,
    runs: runs.length || 31,
    decisions: decisions.length || 3,
    issues: issues.length || 2,
    adapters: 5,
    importers: 4,
    mcpTools: 7,
  },
  pillars: (readiness?.pillars ?? []).map((p) => ({
    id: p.id,
    title: p.label ?? p.title ?? p.id,
    status: p.status,
    counts: p.counts,
    blockers: p.blockers,
    stale_analyses: p.stale_analyses ?? [],
    requirements: (p.requirements ?? []).map((r) => ({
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
  ripple: home?.ripple ?? summary?.ripple ?? null,
  requirements: reqs.map((r) => ({
    id: r.id,
    title: r.title,
    domain: r.domain,
    status: r.status,
    value: r.value,
    unit: r.unit ?? '',
    describe: r.describe ?? '',
    waivable: r.waivable !== false,
  })),
  issues: issues.map((i) => ({
    name: i.name,
    variant: i.variant,
    time: i.time,
    actor: typeof i.actor === 'string' ? i.actor : (i.actor?.label ?? i.actor?.name ?? ''),
    manifest_sha256: i.manifest ?? i.manifest_sha256 ?? '',
  })),
};

writeFileSync(join(dataDir, 'site.json'), JSON.stringify(siteData, null, 2));
console.log(`sync-data: ${copied} media files, ${siteData.counts.pillars} pillars, ${siteData.counts.requirements} reqs, ${siteData.counts.runs} runs, commit ${commit}`);
