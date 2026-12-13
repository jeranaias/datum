import type { Value } from "./types";

export function isNum(v: unknown): v is number {
  return typeof v === "number" && Number.isFinite(v);
}

const STRICT_NUM_RE = /^[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?$/;

/** Parse a finite decimal/scientific string; returns null for NaN, Infinity, hex, or blank strings. */
export function parseStrictNumber(raw: string): number | null {
  const s = raw.trim();
  if (!s || !STRICT_NUM_RE.test(s)) return null;
  const n = Number(s);
  return Number.isFinite(n) ? n : null;
}

/** True when a user entered an explicit non-finite literal like Infinity, -Infinity, NaN, or overflowing exponent. */
export function isNonFiniteLiteral(raw: string): boolean {
  const s = raw.trim();
  if (!s) return false;
  if (/^[+-]?infinity$/i.test(s) || /^nan$/i.test(s)) return true;
  if (STRICT_NUM_RE.test(s) && !Number.isFinite(Number(s))) return true;
  return false;
}

/** Parse form input into a finite number when strictly numeric, otherwise keep the trimmed/raw string. */
export function parseInputValue(raw: string): Value {
  const n = parseStrictNumber(raw);
  return n !== null ? n : raw;
}

/** Compact engineering formatting: 4 significant figures, no trailing noise. */
export function fmt(v: Value | undefined, digits = 4): string {
  if (v === null || v === undefined) return "–";
  if (typeof v === "boolean") return v ? "true" : "false";
  if (typeof v === "number") {
    if (!Number.isFinite(v)) return "–";
    if (Number.isInteger(v)) return Math.abs(v) >= 1e6 ? v.toExponential(3) : v.toLocaleString("en-US");
    const a = Math.abs(v);
    if (a !== 0 && (a < 1e-3 || a >= 1e6)) return v.toExponential(3);
    const d = Math.min(100, Math.max(1, Math.trunc(Number.isFinite(digits) && digits >= 1 ? digits : 4)));
    const s = v.toPrecision(d);
    return String(Number(s)).length < s.length ? String(Number(s)) : s;
  }
  if (typeof v === "string") return v;
  return JSON.stringify(v);
}

export function signed(v: number | null | undefined, digits = 3): string {
  if (!isNum(v)) return "–";
  if (v === 0) return "0";
  return (v > 0 ? "+" : "−") + fmt(Math.abs(v), digits);
}

export function shortHash(h: string | null | undefined, n = 10): string {
  if (!h) return "–";
  const count = Math.max(0, Math.trunc(Number.isFinite(n) ? n : 10));
  return h.replace(/^sha256:/, "").slice(0, count);
}

const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const NAIVE_ISO_RE = /^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?$/;

/** Parse an ISO timestamp deterministically as UTC when the backend omits a timezone suffix. */
export function parseIsoUtcMs(iso: string | null | undefined): number {
  if (!iso || typeof iso !== "string") return NaN;
  const s = iso.trim();
  if (!s) return NaN;
  if (NAIVE_ISO_RE.test(s)) {
    return Date.parse(`${s.replace(" ", "T")}Z`);
  }
  return Date.parse(s);
}

export function date(iso: string | null | undefined, withTime = true): string {
  const ms = parseIsoUtcMs(iso);
  if (Number.isNaN(ms)) return "–";
  const d = new Date(ms);
  const s = `${d.getUTCDate()} ${MON[d.getUTCMonth()]} ${d.getUTCFullYear()}`;
  if (!withTime) return s;
  return `${s} ${String(d.getUTCHours()).padStart(2, "0")}:${String(d.getUTCMinutes()).padStart(2, "0")}`;
}

/** "3 d ago" relative to the newest timestamp in view (the seeded history is in the past). */
export function ago(iso: string | null | undefined, now: number = Date.now()): string {
  if (!iso || !Number.isFinite(now)) return "–";
  const t = parseIsoUtcMs(iso);
  if (Number.isNaN(t)) return "–";
  if (t > now) {
    const f = (t - now) / 1000;
    if (f < 60) return "in <1 min";
    if (f < 3600) return `in ${Math.floor(f / 60)} min`;
    if (f < 86400) return `in ${Math.floor(f / 3600)} h`;
    return date(iso, false);
  }
  const s = (now - t) / 1000;
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  if (s < 86400 * 45) return `${Math.floor(s / 86400)} d ago`;
  return date(iso, false);
}

export function duration(s: number | null | undefined): string {
  if (!isNum(s) || s < 0) return "–";
  if (s < 0.9995) return `${Math.round(s * 1000)} ms`;
  if (s < 59.95) return `${s.toFixed(1)} s`;
  const total = Math.round(s);
  return `${Math.floor(total / 60)} min ${total % 60} s`;
}

export function plural(n: number, word: string, many?: string): string {
  const safe = isNum(n) ? n : 0;
  return `${safe} ${safe === 1 ? word : many ?? word + "s"}`;
}

/** Compute positive numeric tolerance band only when `value` is strictly finite numeric (never NaN). */
export function toleranceBand(
  tol: { abs?: number | null; rel?: number | null } | null | undefined,
  value: Value,
): number | null {
  if (!tol || !isNum(value)) return null;
  const abs = isNum(tol.abs) && tol.abs >= 0 ? tol.abs : 0;
  const rel = isNum(tol.rel) && tol.rel >= 0 ? tol.rel * Math.abs(value) : 0;
  const band = Math.max(abs, rel);
  return Number.isFinite(band) && band > 0 ? band : null;
}

// Multi-char unambiguous physical unit suffixes safe to trim even without declared unit metadata.
// Deliberately excludes `"ms"` (collides with acronyms like mission success "MS") and single letters.
const SAFE_UNIT_TOKENS = new Set([
  "kg", "mm", "cm", "km", "m2", "cm2", "mps", "kmh", "kn", "pct", "usd", "aud", "deg", "rad", "wh", "min",
]);
const ACRO = new Set(["cfd", "cg", "bom", "fea", "mac", "np", "sm", "ms", "uav"]);

/** 'battery_mass_kg' -> 'Battery mass'. Keeps acronym tokens like 'ms' unless declaredUnit matches. */
export function humaniseId(id: string, declaredUnit?: string): string {
  const w = id.split(/[_\-.\s]+/).filter(Boolean);
  const unitLower = declaredUnit?.trim().toLowerCase();
  while (w.length > 1) {
    const tail = w[w.length - 1].toLowerCase();
    if (SAFE_UNIT_TOKENS.has(tail) || (unitLower && tail === unitLower)) {
      w.pop();
    } else {
      break;
    }
  }
  const s =
    w
      .map((x) => ((x === x.toUpperCase() && /[A-Z]/.test(x)) || ACRO.has(x.toLowerCase()) ? x.toUpperCase() : x.toLowerCase()))
      .join(" ") || id;
  return s.charAt(0).toUpperCase() + s.slice(1);
}

/** Disambiguate file labels so sibling directories sharing a basename (out/cost.csv vs data/cost.csv) stay distinct. */
export function disambiguateFileLabel(
  path: string,
  labeledFiles?: Record<string, string>,
  allPaths?: readonly string[],
): string {
  if (!path) return "";
  const explicit = labeledFiles?.[path];
  if (explicit) return explicit;
  const norm = path.replace(/\\/g, "/");
  const parts = norm.split("/").filter(Boolean);
  if (parts.length <= 1) return norm;
  const candidatePool = allPaths && allPaths.length > 0 ? allPaths : Object.keys(labeledFiles ?? {});
  const normalizedPool = candidatePool.map((p) => p.replace(/\\/g, "/"));
  if (normalizedPool.length > 0) {
    for (let take = 1; take <= parts.length; take++) {
      const suffix = parts.slice(-take).join("/");
      const collisions = normalizedPool.filter((other) => other !== norm && (other === suffix || other.endsWith(`/${suffix}`)));
      if (collisions.length === 0) return suffix;
    }
    return norm;
  }
  // Without a known unique file set, retain parent/basename rather than collapsing directory provenance.
  return parts.slice(-2).join("/");
}

const CURRENCY: Record<string, string> = {
  "a$": "A$", aud: "A$", $: "$", usd: "US$", "us$": "US$", eur: "€", "€": "€", gbp: "£", "£": "£", nzd: "NZ$", cad: "C$",
};

function formatEngNumber(v: number, nearThreshold = false): string {
  if (v === 0) return "0";
  const a = Math.abs(v);
  if (a >= 1e6 || a < 1e-3) return v.toPrecision(nearThreshold ? 5 : 3);
  if (Number.isInteger(v)) return v.toLocaleString("en-US");
  if (a >= 100) {
    const maxFrac = nearThreshold ? 4 : a >= 1000 ? 3 : 2;
    return v.toLocaleString("en-US", { minimumFractionDigits: 0, maximumFractionDigits: maxFrac });
  }
  const s = v.toPrecision(nearThreshold ? 6 : 4);
  return String(Number(s)).length < s.length ? String(Number(s)) : s;
}

function formatPct(pct: number, nearThreshold: boolean): string {
  if (!nearThreshold && Math.abs(pct * 10 - Math.round(pct * 10)) < 1e-7) {
    return `${pct.toFixed(1)} %`;
  }
  const rounded4 = Number(pct.toFixed(4));
  const rounded2 = Number(pct.toFixed(2));
  const val = nearThreshold || Math.abs(pct - rounded2) > 1e-6 ? rounded4 : rounded2;
  return `${val} %`;
}

export interface QuantityFormatOpts {
  threshold?: number | null;
  band?: number | null;
}

/** 4.1 %, A$12,346, 14.3 kg, 1,000.4 m — preserves margin-deciding decimals near thresholds. */
export function formatQuantity(v: Value | undefined, unit = "", opts?: QuantityFormatOpts): string {
  if (v === null || v === undefined) return "–";
  if (typeof v === "boolean") return v ? "yes" : "no";
  if (!isNum(v)) return typeof v === "string" ? v : fmt(v);
  const thr = opts?.threshold;
  const band = opts?.band;
  const nearThreshold =
    isNum(thr) &&
    (isNum(band) && band > 0
      ? Math.abs(v - thr) <= band * 1.5
      : Math.abs(v - thr) <= Math.max(1e-6, Math.abs(thr) * 0.02));
  const u = (unit || "").trim();
  const ul = u.toLowerCase();
  if ((ul === "fraction" || ul === "ratio") && Math.abs(v) < 10) return formatPct(v * 100, nearThreshold);
  if (ul === "%" || ul === "percent" || ul === "pct") return formatPct(v, nearThreshold);
  if (Object.prototype.hasOwnProperty.call(CURRENCY, ul)) {
    const a = Math.abs(v);
    const body =
      Number.isInteger(v) && !nearThreshold
        ? a.toLocaleString("en-US")
        : a.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: nearThreshold ? 4 : 2 });
    return `${v < 0 ? "−" : ""}${CURRENCY[ul]}${body}`;
  }
  if (ul === "" || ul === "-" || ul === "text") return formatEngNumber(v, nearThreshold);
  return `${formatEngNumber(v, nearThreshold)} ${u}`;
}
