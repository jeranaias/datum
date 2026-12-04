// Build the read-only Datum web demo (`npm run build:demo`) and copy it to site/public/demo/app/.
import { execSync } from 'node:child_process';
import { cpSync, existsSync, mkdirSync, rmSync, writeFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const site = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const web = resolve(site, '..', 'web');
const dest = join(site, 'public', 'demo', 'app');
const status = join(site, 'src', 'data', 'demo.json');
mkdirSync(dirname(status), { recursive: true });

if (!existsSync(join(web, 'package.json'))) {
  writeFileSync(status, JSON.stringify({ built: false, reason: 'web/ is not present' }));
  process.exit(0);
}

try {
  if (!existsSync(join(web, 'node_modules'))) {
    execSync('npm ci --no-audit --no-fund || npm install --no-audit --no-fund', { cwd: web, stdio: 'inherit', shell: true });
  }
  execSync('npm run build:demo', { cwd: web, stdio: 'inherit', shell: true });
  rmSync(dest, { recursive: true, force: true });
  cpSync(join(web, 'dist'), dest, { recursive: true });
  writeFileSync(status, JSON.stringify({ built: true }));
  console.log('demo: built read-only Datum web app into public/demo/app/');
} catch (err) {
  console.error(`demo: build failed (${err.message})`);
  rmSync(dest, { recursive: true, force: true });
  writeFileSync(status, JSON.stringify({ built: false, reason: 'the web demo build failed in this run' }));
  process.exit(1);
}
