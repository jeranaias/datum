// Sync repository docs/*.md into site/src/content/docs/ at build time (single source of truth).
import { existsSync, mkdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { dirname, join, posix, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const site = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const repo = resolve(site, '..');
const outDir = join(site, 'src', 'content', 'docs');
const BASE = '/datum/';
const GH = 'https://github.com/jeranaias/datum/blob/main/';

export const PAGES = [
  { src: 'docs/QUICKSTART.md', slug: 'quickstart', nav: 'Quickstart', order: 1 },
  { src: 'docs/CONCEPTS.md', slug: 'concepts', nav: 'Core concepts', order: 2 },
  { src: 'docs/ARCHITECTURE.md', slug: 'architecture', nav: 'Architecture', order: 3 },
  { src: 'docs/STATUS.md', slug: 'status', nav: 'Measured status', order: 4 },
  { src: 'docs/MCP.md', slug: 'mcp', nav: 'MCP server', order: 5 },
  { src: 'docs/RELEASE_NOTES.md', slug: 'release-notes', nav: 'Release notes', order: 6 },
  { src: 'examples/delta_uav/README.md', slug: 'delta-uav', nav: 'Example delta UAV', order: 7 },
];

const slugBySrc = Object.fromEntries(PAGES.map((p) => [p.src, p.slug]));

function relink(line, srcDir) {
  return line.replace(/(!?)\[([^\]]*)\]\(([^)\s]+)(\s+"[^"]*")?\)/g, (all, bang, text, href, ttl = '') => {
    if (/^(https?:|mailto:|#)/.test(href)) return all;
    const [path, hash] = href.split('#');
    const target = posix.normalize(posix.join(srcDir, path));
    if (!bang && slugBySrc[target]) {
      return `[${text}](${BASE}docs/${slugBySrc[target]}/${hash ? `#${hash}` : ''}${ttl})`;
    }
    if (bang && target.startsWith('docs/images/')) {
      return `![${text}](${BASE}media/${posix.basename(target)}${ttl})`;
    }
    return `${bang}[${text}](${GH}${target}${bang ? '?raw=true' : ''}${hash ? `#${hash}` : ''}${ttl})`;
  });
}

rmSync(outDir, { recursive: true, force: true });
mkdirSync(outDir, { recursive: true });

const written = [];
for (const p of PAGES) {
  const full = join(repo, p.src);
  if (!existsSync(full)) continue;
  const srcDir = posix.dirname(p.src);
  const lines = readFileSync(full, 'utf8').replace(/\r\n/g, '\n').split('\n');
  const h1 = lines.findIndex((l) => /^# /.test(l));
  const title = h1 >= 0 ? lines[h1].slice(2).trim() : p.nav;
  const body = h1 >= 0 ? lines.slice(h1 + 1) : lines;
  let fence = false;
  const out = body.map((l) => {
    if (/^\s*(```|~~~)/.test(l)) { fence = !fence; return l; }
    if (fence) return l;
    return relink(l, srcDir);
  });
  const firstPara = out.join('\n').split(/\n\s*\n/).map((s) => s.trim()).find((s) => s && !/^[#|>`<!-]/.test(s)) ?? '';
  const description = firstPara.replace(/\[([^\]]*)\]\([^)]*\)/g, '$1').replace(/[`*_]/g, '').replace(/\s+/g, ' ').slice(0, 200);
  const fm = [
    '---',
    `title: ${JSON.stringify(title)}`,
    `nav: ${JSON.stringify(p.nav)}`,
    `description: ${JSON.stringify(description)}`,
    `order: ${p.order}`,
    `source: ${JSON.stringify(p.src)}`,
    '---',
    '',
  ];
  writeFileSync(join(outDir, `${p.slug}.md`), [...fm, ...out, ''].join('\n'));
  written.push(p.slug);
}
console.log(`sync-docs: ${written.length} pages (${written.join(', ')})`);
