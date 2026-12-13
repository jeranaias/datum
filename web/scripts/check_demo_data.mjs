import { existsSync, readFileSync, statSync } from "node:fs";
import { execFileSync } from "node:child_process";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const WEB = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const REPO = resolve(WEB, "..");
const DEMO_JSON = resolve(WEB, "src", "demoData.json");
const SEED_PY = resolve(REPO, "examples", "delta_uav", "seed.py");
const EXPORT_PY = resolve(WEB, "scripts", "export_demo_data.py");

function runExport() {
  for (const py of ["python3", "python"]) {
    try {
      execFileSync(py, [EXPORT_PY], { cwd: WEB, stdio: "inherit" });
      return;
    } catch (err) {
      if (err && typeof err === "object" && "code" in err && err.code === "ENOENT") continue;
      throw err;
    }
  }
  throw new Error("Python interpreter not found to regenerate src/demoData.json");
}

const mode = process.argv[2] ?? "prebuild";

if (mode === "postbuild") {
  const distHtml = resolve(WEB, "dist", "index.html");
  if (!existsSync(distHtml)) throw new Error(`Missing built demo HTML: ${distHtml}`);
  const html = readFileSync(distHtml, "utf8");
  const expectedBase = process.env.DATUM_DEMO_BASE ?? "./";
  const refs = [...html.matchAll(/(?:src|href)="([^"]+)"/g)].map((m) => m[1]);
  const assetRefs = refs.filter((r) => r.includes("assets/"));
  if (assetRefs.length === 0) {
    throw new Error("Built demo dist/index.html contains no asset references");
  }
  for (const ref of assetRefs) {
    if (expectedBase === "./" && ref.startsWith("/")) {
      throw new Error(`Demo asset ref ${ref} must be relative under base "./"`);
    }
    if (expectedBase !== "./" && !ref.startsWith(expectedBase)) {
      throw new Error(`Demo asset ref ${ref} does not start with expected base ${expectedBase}`);
    }
  }
  console.log(`demo:verified dist/index.html (${assetRefs.length} asset refs under base ${expectedBase})`);
  process.exit(0);
}

if (!existsSync(DEMO_JSON) || process.env.DATUM_REFRESH_DEMO === "1") {
  if (!existsSync(SEED_PY)) {
    throw new Error(`Missing ${DEMO_JSON} and cannot export without ${SEED_PY}`);
  }
  runExport();
}

const parsed = JSON.parse(readFileSync(DEMO_JSON, "utf8"));
for (const requiredRoute of ["/summary", "/readiness", "/stale", "/rerun/plan"]) {
  if (!(requiredRoute in parsed)) {
    throw new Error(`src/demoData.json is missing required route key ${requiredRoute}`);
  }
}

if (existsSync(SEED_PY)) {
  const demoMtime = statSync(DEMO_JSON).mtimeMs;
  const seedMtime = Math.max(statSync(SEED_PY).mtimeMs, statSync(EXPORT_PY).mtimeMs);
  if (seedMtime - demoMtime > 60_000) {
    console.warn("warning: src/demoData.json is older than seed.py/export_demo_data.py; run `npm run demo:data` to refresh");
  }
}
