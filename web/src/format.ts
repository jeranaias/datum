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

export function date(iso: string | null | undefined, withTime = true): string {
  if (!iso) return "–";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "–";
  const s = `${d.getUTCDate()} ${MON[d.getUTCMonth()]} ${d.getUTCFullYear()}`;
  if (!withTime) return s;
  return `${s} ${String(d.getUTCHours()).padStart(2, "0")}:${String(d.getUTCMinutes()).padStart(2, "0")}`;
}

/** "3 d ago" relative to the newest timestamp in view (the seeded history is in the past). */
export function ago(iso: string | null | undefined, now: number = Date.now()): string {
  if (!iso || !Number.isFinite(now)) return "–";
  const t = new Date(iso).getTime();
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
