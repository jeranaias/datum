import { existsSync, readdirSync, readFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const WEB = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const NODE_MODULES = join(WEB, "node_modules");

const ALLOWED = new Set([
  "MIT",
  "Apache-2.0",
  "BSD-2-Clause",
  "BSD-3-Clause",
  "ISC",
  "0BSD",
  "CC0-1.0",
  "Python-2.0",
  "BlueOak-1.0.0",
  "CC-BY-3.0",
  "CC-BY-4.0",
  "Unlicense",
  "WTFPL",
]);

function isAllowedExpression(raw) {
  if (typeof raw !== "string" || !raw.trim()) return false;
  const tokens = raw
    .replace(/[()]/g, " ")
    .split(/\s+(?:OR|WITH)\s+/i)
    .map((t) => t.trim())
    .filter(Boolean);
  if (tokens.some((t) => /\bAND\b/i.test(t))) {
    return tokens.flatMap((t) => t.split(/\s+AND\s+/i).map((x) => x.trim())).every((t) => ALLOWED.has(t));
  }
  return tokens.some((t) => ALLOWED.has(t));
}

function* walkPackages(dir) {
  if (!existsSync(dir)) return;
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    if (entry.name.startsWith(".")) continue;
    const full = join(dir, entry.name);
    if (entry.name.startsWith("@")) {
      yield* walkPackages(full);
      continue;
    }
    const pkgPath = join(full, "package.json");
    if (existsSync(pkgPath)) yield pkgPath;
    const nested = join(full, "node_modules");
    if (existsSync(nested)) yield* walkPackages(nested);
  }
}

if (!existsSync(NODE_MODULES)) {
  console.error("node_modules not found; run `npm ci` first.");
  process.exit(1);
}

const bad = [];
let count = 0;
for (const pkgPath of walkPackages(NODE_MODULES)) {
  count += 1;
  const pkg = JSON.parse(readFileSync(pkgPath, "utf8"));
  const lic = typeof pkg.license === "string"
    ? pkg.license
    : typeof pkg.license?.type === "string"
      ? pkg.license.type
      : "";
  if (!isAllowedExpression(lic)) {
    bad.push(`${pkg.name ?? pkgPath}@${pkg.version ?? "?"}: ${lic || "UNKNOWN"}`);
  }
}

if (bad.length > 0) {
  console.error(`Disallowed dependency licenses (${bad.length}):\n${bad.join("\n")}`);
  process.exit(1);
}

console.log(`audit:licenses passed (${count} packages checked against clean-room allowlist)`);
