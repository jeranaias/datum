// Build the read-only Datum web demo (`npm run build:demo`) and copy it to site/public/demo/app/.
import { execSync } from 'node:child_process';
import { cpSync, existsSync, mkdirSync, readdirSync, readFileSync, renameSync, rmSync, writeFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { DEMO_APP_REL } from '../src/site-config.mjs';

const site = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const web = resolve(site, '..', 'web');
const dest = join(site, 'public', 'demo', 'app');
const tmpDest = join(site, 'public', 'demo', '.app-staging');
const statusPath = join(site, 'src', 'data', 'demo.json');
mkdirSync(dirname(statusPath), { recursive: true });

function writeStatus(payload) {
  writeFileSync(
    statusPath,
    JSON.stringify(
      {
        built: Boolean(payload.built),
        reason: payload.reason ?? null,
        exitCode: payload.exitCode ?? (payload.built ? 0 : 1),
        generated_at: new Date().toISOString(),
        app: payload.built ? DEMO_APP_REL : null,
        packs: payload.packs ?? [],
      },
      null,
      2,
    ),
  );
}

if (!existsSync(join(web, 'package.json'))) {
  rmSync(dest, { recursive: true, force: true });
  writeStatus({ built: false, reason: 'web/ is not present', exitCode: 1 });
  console.error('demo: web/package.json is missing; cleared stale public/demo/app/');
  process.exit(1);
}

try {
  if (!existsSync(join(web, 'node_modules'))) {
    execSync('npm ci --no-fund', { cwd: web, encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'], shell: true });
  }
  execSync('npm run build:demo', { cwd: web, encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'], shell: true });

  const webDist = join(web, 'dist');
  const distIndex = join(webDist, 'index.html');
  if (!existsSync(webDist) || !existsSync(distIndex)) {
    throw new Error('web/dist/index.html was not emitted by npm run build:demo');
  }

  const indexHtml = readFileSync(distIndex, 'utf8');
  if (/src="\/assets\//.test(indexHtml) || /href="\/assets\//.test(indexHtml)) {
    throw new Error('web/dist/index.html references root /assets/ instead of relative ./assets/ (--mode demo required)');
  }

  mkdirSync(dirname(tmpDest), { recursive: true });
  rmSync(tmpDest, { recursive: true, force: true });
  cpSync(webDist, tmpDest, { recursive: true });

  const packsDir = join(tmpDest, 'packs');
  const packs = existsSync(packsDir)
    ? readdirSync(packsDir)
        .filter((f) => f.endsWith('.html'))
        .map((f) => f.slice(0, -5))
        .sort()
    : [];

  rmSync(dest, { recursive: true, force: true });
  renameSync(tmpDest, dest);

  writeStatus({ built: true, reason: null, exitCode: 0, packs });
  console.log(`demo: built read-only Datum web app into public/${DEMO_APP_REL} (${packs.length} pack(s))`);
} catch (err) {
  rmSync(tmpDest, { recursive: true, force: true });
  const message = err instanceof Error ? err.message : String(err);
  const exitCode = typeof err === 'object' && err !== null && 'status' in err && typeof err.status === 'number'
    ? err.status
    : 1;
  const stderr = typeof err === 'object' && err !== null && 'stderr' in err && err.stderr
    ? String(err.stderr).trim().slice(-400)
    : '';
  const detail = stderr ? `${message}: ${stderr}` : message;
  console.error(`demo: build failed (${detail})`);
  writeStatus({ built: false, reason: detail.slice(0, 300), exitCode });
  process.exit(1);
}
