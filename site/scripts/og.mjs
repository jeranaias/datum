// Social cards: one ASME-style blueprint sheet per page matching OpenTraveler's OG cards
// with Datum's cobalt accent bar (#5ea2ff). Skips cleanly if @resvg/resvg-js is absent.
import { existsSync, mkdirSync, readdirSync, renameSync, rmSync, writeFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { OG_PAGES, REPO_SLUG } from '../src/site-config.mjs';

const site = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const out = join(site, 'public', 'og');
let Resvg;
try {
  ({ Resvg } = await import('@resvg/resvg-js'));
} catch (err) {
  const code = typeof err === 'object' && err !== null && 'code' in err ? err.code : '';
  const msg = err instanceof Error ? err.message : String(err);
  if (code === 'ERR_MODULE_NOT_FOUND' && msg.includes('@resvg/resvg-js')) {
    console.log('og: @resvg/resvg-js not installed, skipping social cards');
    process.exit(0);
  }
  console.error(`og: failed to load @resvg/resvg-js: ${msg}`);
  process.exit(1);
}

mkdirSync(out, { recursive: true });
const expectedKeys = new Set(Object.keys(OG_PAGES));
for (const existing of readdirSync(out, { withFileTypes: true })) {
  if (!existing.isFile()) continue;
  const key = existing.name.replace(/\.png(?:\.tmp)?$/, '');
  if (!expectedKeys.has(key) || existing.name.endsWith('.tmp')) {
    rmSync(join(out, existing.name), { force: true });
  }
}

const esc = (s) =>
  String(s)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');

const W = 1200;
const H = 630;
const m = 28;
const MAX_SUB_LINES = 6;
const TOTAL_SHEETS = Object.keys(OG_PAGES).length;

function wrapSubtitle(sub) {
  const words = String(sub).split(/\s+/).filter(Boolean);
  const lines = [''];
  for (const w of words) {
    if ((lines.at(-1) + ' ' + w).length > 52) lines.push(w);
    else lines[lines.length - 1] = (lines.at(-1) + ' ' + w).trim();
  }
  if (lines.length > MAX_SUB_LINES) {
    lines.length = MAX_SUB_LINES;
    lines[MAX_SUB_LINES - 1] = `${lines[MAX_SUB_LINES - 1].slice(0, 49).trimEnd()}...`;
  }
  if (m + 180 + (lines.length - 1) * 42 >= H - m - 120) {
    throw new Error(`OG subtitle vertical overflow (${lines.length} lines)`);
  }
  return lines;
}

function card(title, sub, n, total) {
  const ticks = [];
  for (let i = 1; i < 8; i++) {
    const x = m + ((W - 2 * m) / 8) * i;
    ticks.push(`<path d="M${x} ${m / 2}V${m}M${x} ${H - m}V${H - m / 2}"/>`);
  }
  for (let i = 1; i < 6; i++) {
    const y = m + ((H - 2 * m) / 6) * i;
    ticks.push(`<path d="M${m / 2} ${y}H${m}M${W - m} ${y}H${W - m / 2}"/>`);
  }
  const lines = wrapSubtitle(sub);
  return `<svg xmlns="http://www.w3.org/2000/svg" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}">
  <rect width="${W}" height="${H}" fill="#0d2340"/>
  <g fill="none" stroke="#e6eefb">
    <rect x="${m / 2}" y="${m / 2}" width="${W - m}" height="${H - m}" stroke-width="1.5"/>
    <rect x="${m}" y="${m}" width="${W - 2 * m}" height="${H - 2 * m}" stroke-width="3"/>
    <g stroke-width="1.5">${ticks.join('')}</g>
    <rect x="${W - m - 520}" y="${H - m - 120}" width="520" height="120" stroke-width="2"/>
    <path d="M${W - m - 520} ${H - m - 60}H${W - m}M${W - m - 170} ${H - m - 120}V${H - m}" stroke-width="1.5"/>
  </g>
  <g fill="#e6eefb" font-family="IBM Plex Mono, DejaVu Sans Mono, monospace">
    <text x="${m + 50}" y="${m + 110}" font-size="64" font-family="IBM Plex Sans, DejaVu Sans, sans-serif">${esc(title)}</text>
    ${lines.map((l, i) => `<text x="${m + 50}" y="${m + 180 + i * 42}" font-size="30" fill="#a7b3c2">${esc(l)}</text>`).join('')}
    <text x="${W - m - 505}" y="${H - m - 84}" font-size="15" fill="#a7b3c2">PROJECT</text>
    <text x="${W - m - 505}" y="${H - m - 66}" font-size="22">Datum</text>
    <text x="${W - m - 155}" y="${H - m - 84}" font-size="15" fill="#a7b3c2">SHEET</text>
    <text x="${W - m - 155}" y="${H - m - 66}" font-size="22">${n} OF ${total}</text>
    <text x="${W - m - 505}" y="${H - m - 24}" font-size="15" fill="#a7b3c2">REPO</text>
    <text x="${W - m - 505}" y="${H - m - 6}" font-size="20">github.com/${esc(REPO_SLUG)}</text>
    <text x="${W - m - 155}" y="${H - m - 24}" font-size="15" fill="#a7b3c2">LICENSE</text>
    <text x="${W - m - 155}" y="${H - m - 6}" font-size="20">Apache-2.0</text>
  </g>
  <rect x="${m + 50}" y="${m + 130}" width="90" height="4" fill="#5ea2ff"/>
</svg>`;
}

let n = 1;
const failures = [];
for (const [key, [title, sub]] of Object.entries(OG_PAGES)) {
  const sheetNum = n++;
  const tmpFile = join(out, `${key}.png.tmp`);
  const outFile = join(out, `${key}.png`);
  try {
    const png = new Resvg(card(title, sub, sheetNum, TOTAL_SHEETS), {
      font: { loadSystemFonts: true },
      fitTo: { mode: 'width', value: W },
    })
      .render()
      .asPng();
    writeFileSync(tmpFile, png);
    renameSync(tmpFile, outFile);
  } catch (err) {
    if (existsSync(tmpFile)) rmSync(tmpFile, { force: true });
    failures.push(`${key}: ${err instanceof Error ? err.message : String(err)}`);
  }
}

if (failures.length > 0) {
  console.error(`og: failed to render ${failures.length} card(s):\n  ${failures.join('\n  ')}`);
  process.exit(1);
}
console.log(`og: wrote ${TOTAL_SHEETS} cards`);
