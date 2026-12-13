// Sync repository docs/*.md into site/src/content/docs/ at build time (single source of truth).
import { existsSync, mkdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { dirname, join, posix, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { DOC_PAGES, DOC_SLUG_BY_SRC, REPO_BLOB_MAIN, SITE_BASE_SLASH } from '../src/site-config.mjs';

export const PAGES = DOC_PAGES;

const site = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const repo = resolve(site, '..');
const outDir = join(site, 'src', 'content', 'docs');

// Validate PAGES uniqueness and existence of every source file before touching outDir
const seenSrc = new Set();
const seenSlug = new Set();
const seenOrder = new Set();
const missingSources = [];
for (const p of PAGES) {
  if (seenSrc.has(p.src)) throw new Error(`Duplicate doc source in DOC_PAGES: ${p.src}`);
  if (seenSlug.has(p.slug)) throw new Error(`Duplicate doc slug in DOC_PAGES: ${p.slug}`);
  if (seenOrder.has(p.order)) throw new Error(`Duplicate doc order in DOC_PAGES: ${p.order}`);
  seenSrc.add(p.src);
  seenSlug.add(p.slug);
  seenOrder.add(p.order);
  if (!existsSync(join(repo, p.src))) missingSources.push(p.src);
}
if (missingSources.length > 0) {
  console.error(`sync-docs: missing documentation source(s): ${missingSources.join(', ')}`);
  process.exit(1);
}

const imageBasenames = new Map();

function matchFenceOpen(line) {
  const m = line.match(/^ {0,3}(`{3,}|~{3,})(.*)$/);
  if (!m) return null;
  const seq = m[1];
  const info = m[2];
  // CommonMark: backtick info strings cannot contain backticks
  if (seq[0] === '`' && info.includes('`')) return null;
  return { char: seq[0], len: seq.length };
}

function isFenceClose(line, openFence) {
  const m = line.match(/^ {0,3}(`{3,}|~{3,})\s*$/);
  if (!m) return false;
  return m[1][0] === openFence.char && m[1].length >= openFence.len;
}

function findH1OutsideFences(lines) {
  let openFence = null;
  for (let i = 0; i < lines.length; i++) {
    const l = lines[i];
    if (openFence) {
      if (isFenceClose(l, openFence)) openFence = null;
      continue;
    }
    const opened = matchFenceOpen(l);
    if (opened) {
      openFence = opened;
      continue;
    }
    if (/^# /.test(l)) return i;
  }
  return -1;
}

function relink(line, srcDir, srcPath) {
  return line.replace(/(!?)\[([^\]]*)\]\(([^)\s]+)(\s+"[^"]*")?\)/g, (all, bang, text, href, ttl = '') => {
    if (/^(https?:|mailto:|#)/.test(href)) return all;
    const [rawPath, hash] = href.split('#');
    if (rawPath.startsWith('/')) {
      console.warn(`sync-docs: ignoring root-absolute link target ${href} in ${srcPath}`);
      return all;
    }
    const target = posix.normalize(posix.join(srcDir, rawPath));
    if (target === '..' || target.startsWith('../') || target.startsWith('/')) {
      console.warn(`sync-docs: ignoring repo-escaping link target ${href} in ${srcPath}`);
      return all;
    }
    if (!bang && DOC_SLUG_BY_SRC[target]) {
      return `[${text}](${SITE_BASE_SLASH}docs/${DOC_SLUG_BY_SRC[target]}/${hash ? `#${hash}` : ''}${ttl})`;
    }
    if (!bang && /^docs\/[^/]+\.md$/.test(target) && target !== 'docs/README.md') {
      throw new Error(`sync-docs: link ${href} -> ${target} in ${srcPath} is not registered in DOC_PAGES`);
    }
    if (bang && target.startsWith('docs/images/')) {
      const baseName = posix.basename(target);
      const prev = imageBasenames.get(baseName);
      if (prev && prev !== target) {
        throw new Error(`sync-docs: image basename collision ${baseName} (${prev} vs ${target})`);
      }
      imageBasenames.set(baseName, target);
      return `![${text}](${SITE_BASE_SLASH}media/${baseName}${ttl})`;
    }
    return `${bang}[${text}](${REPO_BLOB_MAIN}${target}${bang ? '?raw=true' : ''}${hash ? `#${hash}` : ''}${ttl})`;
  });
}

rmSync(outDir, { recursive: true, force: true });
mkdirSync(outDir, { recursive: true });

const written = [];
for (const p of PAGES) {
  const full = join(repo, p.src);
  const srcDir = posix.dirname(p.src);
  const lines = readFileSync(full, 'utf8').replace(/\r\n/g, '\n').split('\n');
  const h1 = findH1OutsideFences(lines);
  const title = (h1 >= 0 ? lines[h1].slice(2).trim() : p.nav).slice(0, 160);
  const body = h1 >= 0 ? lines.slice(h1 + 1) : lines;
  let openFence = null;
  const out = body.map((l) => {
    if (openFence) {
      if (isFenceClose(l, openFence)) openFence = null;
      return l;
    }
    const opened = matchFenceOpen(l);
    if (opened) {
      openFence = opened;
      return l;
    }
    return relink(l, srcDir, p.src);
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
