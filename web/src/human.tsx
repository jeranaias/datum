// The human layer: display labels for ids, values formatted the way people read them, plain status
// words with explanations, a glossary and a first-visit intro.
import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { DEMO_MODE } from "./api";
import { Link, enc, navigate, useLocation } from "./router";
import { fmt, isNum } from "./format";
import type { Value } from "./types";
import { Dialog, useModalFocusTrap } from "./components/ui";

export interface Labels {
  params: Record<string, { label: string; unit: string; owner: string }>;
  analyses: Record<string, { label: string; owner: string; baseline: string | null }>;
  requirements: Record<string, { label: string; provisional: string }>;
  files?: Record<string, string>;
}
export const LabelsContext = createContext<Labels | null>(null);
export function useLabels(): Labels | null { return useContext(LabelsContext); }

const UNIT_TOKENS = new Set(["kg", "g", "m", "mm", "cm", "km", "m2", "cm2", "mps", "ms", "kmh", "kn", "h", "s", "min", "l",
  "pct", "usd", "aud", "deg", "rad", "n", "pa", "w", "wh", "per"]);
const ACRO = new Set(["cfd", "cg", "bom", "fea", "mac", "np", "sm", "ms", "uav"]);

/** 'battery_mass_kg' -> 'Battery mass'. Used only when the project gives no label. */
export function humanise(id: string): string {
  const w = id.split(/[_\-.\s]+/).filter(Boolean);
  while (w.length > 1 && UNIT_TOKENS.has(w[w.length - 1].toLowerCase())) w.pop();
  const s = w.map((x) => (x === x.toUpperCase() && /[A-Z]/.test(x)) || ACRO.has(x.toLowerCase()) ? x.toUpperCase() : x.toLowerCase()).join(" ") || id;
  return s.charAt(0).toUpperCase() + s.slice(1);
}

export function pLabel(L: Labels | null, id: string): string { return L?.params[id]?.label ?? humanise(id); }
export function aLabel(L: Labels | null, id: string): string { return L?.analyses[id]?.label ?? humanise(id); }
export function rLabel(L: Labels | null, id: string): string { return L?.requirements[id]?.label ?? id; }
/** A file's description ("aerodynamic model"); the file name only when nobody labelled it. */
export function fLabel(L: Labels | null, path: string): string { return (L?.files?.[path] ?? path.split("/").pop()) || path; }

/** A name for an id: the label first, the id small beside it (or only in the tooltip with `quiet`). */
export function Name({ kind, id, quiet, link = true }: { kind: "p" | "a" | "r"; id: string; quiet?: boolean; link?: boolean }) {
  const L = useLabels();
  const label = kind === "p" ? pLabel(L, id) : kind === "a" ? aLabel(L, id) : rLabel(L, id);
  const to = kind === "p" ? `/parameters/${enc(id)}` : kind === "a" ? `/analyses/${enc(id)}` : `/requirements/${enc(id)}`;
  const body = (
    <>
      <span className="nm-l">{label}</span>
      {!quiet && label !== id && <span className="nm-id num">{id}</span>}
    </>
  );
  return link ? <Link to={to} className="nm" title={id}>{body}</Link> : <span className="nm" title={id}>{body}</span>;
}

const CURRENCY: Record<string, string> = { "a$": "A$", aud: "A$", $: "$", usd: "US$", "us$": "US$", eur: "€", "€": "€",
  gbp: "£", "£": "£", nzd: "NZ$", cad: "C$" };

function num(v: number): string {
  if (v === 0) return "0";
  const a = Math.abs(v);
  if (a >= 1e6 || a < 1e-3) return v.toPrecision(3);
  if (Number.isInteger(v) || a >= 1000) return Math.round(v).toLocaleString("en-US");
  return String(Number(v.toPrecision(4)));
}

/** 4.1 %, A$12,346, 14.3 kg, 13.03 m/s. */
export function fmtQ(v: Value | undefined, unit = ""): string {
  if (v === null || v === undefined) return "–";
  if (typeof v === "boolean") return v ? "yes" : "no";
  if (!isNum(v)) return typeof v === "string" ? v : fmt(v);
  const u = (unit || "").trim(), ul = u.toLowerCase();
  if ((ul === "fraction" || ul === "ratio") && Math.abs(v) < 10) return `${(v * 100).toFixed(1)} %`;
  if (ul === "%" || ul === "percent" || ul === "pct") return `${v.toFixed(1)} %`;
  if (ul in CURRENCY) {
    const body = Math.abs(v) >= 100 ? Math.round(Math.abs(v)).toLocaleString("en-US") : Math.abs(v).toFixed(2);
    return `${v < 0 ? "−" : ""}${CURRENCY[ul]}${body}`;
  }
  if (ul === "" || ul === "-" || ul === "text") return num(v);
  return `${num(v)} ${u}`;
}

// ---------------------------------------------------------------- plain status words
export const REQ_WORD: Record<string, [string, string]> = {
  pass: ["Met", "The latest up-to-date evidence meets the requirement with margin to spare."],
  marginal: ["Met, little margin", "Met, but inside the margin band: a small change could tip it."],
  fail: ["Not met", "The latest up-to-date evidence does not meet the requirement."],
  stale: ["Evidence out of date", "The value comes from an analysis that needs a re-run, so it can't be trusted yet."],
  unverified: ["Unknown", "There is no value or evidence for this requirement yet."],
};
export const ANALYSIS_WORD: Record<string, [string, string]> = {
  ok: ["Up to date", "Its last run used the current values and files."],
  stale: ["Needs re-run", "Something it used has changed since its last run."],
  upstream: ["Waiting on an earlier re-run", "Its own inputs match, but an analysis it depends on needs a re-run first."],
  never_run: ["Never run", "No result has been recorded yet."],
  baseline: ["Kept as a baseline", "Out of date on purpose (for comparison); not counted as needing a re-run."],
  unverified: ["Inputs unconfirmed", "Its run did not record some values that were entered later; there is no sign they changed, but nothing proves it."],
  superseded: ["Older result", "A newer result of the same analysis exists."],
};
export const CHECK_WORD: Record<string, [string, string]> = {
  ok: ["Matches", "The value this run used is the current one (within tolerance)."],
  stale: ["Changed", "The value or file changed after this run used it."],
  unknown: ["Not recorded", "The run did not say which value it used."],
  unverified: ["Unconfirmed", "Not recorded by the run, and first entered after it ran."],
  missing: ["Missing", "The file is not there."],
};

const WORD_TONE: Record<string, string> = {
  pass: "ok", ok: "ok", marginal: "warn", stale: "warn", upstream: "warn", fail: "err", missing: "err",
};

const hasOwn = (o: object, k: string) => Object.prototype.hasOwnProperty.call(o, k);

export function Word({ of, status, small }: { of: "req" | "analysis" | "check"; status: string; small?: boolean }) {
  const safeStatus = typeof status === "string" && status.trim() ? status.trim() : "unknown";
  const map = of === "req" ? REQ_WORD : of === "analysis" ? ANALYSIS_WORD : CHECK_WORD;
  const entry = hasOwn(map, safeStatus) ? map[safeStatus] : undefined;
  const [label, tip] = entry ?? [safeStatus.replace(/_/g, " "), ""];
  const tone = hasOwn(WORD_TONE, safeStatus) ? WORD_TONE[safeStatus] : "neutral";
  return <span className={`chip status ${tone}${small ? " small" : ""}`} title={tip}><span className="dot" />{label}</span>;
}

// ---------------------------------------------------------------- glossary and first-visit intro
export const GLOSSARY: [string, string][] = [
  ["Key number (parameter)", "A value the design depends on, such as take-off mass. Each has an owner: a person for design inputs, or the analysis that calculates it."],
  ["Analysis", "Anything that turns inputs into results: a script, a simulation, a spreadsheet, a hand check. Each result it produces is recorded as a run."],
  ["Needs re-run", "Something the analysis used has changed since its last run, so its results may be out of date."],
  ["Waiting on an earlier re-run", "This analysis used the right numbers, but one of its inputs comes from an analysis that needs a re-run first."],
  ["Inputs unconfirmed", "The run did not record a value it used, and that value was entered later. There is no sign it changed, but nothing proves it."],
  ["Kept as a baseline", "Deliberately left out of date (for example an early sizing kept for comparison). Shown, but not counted."],
  ["Requirement", "A threshold a number must meet (take-off mass at most 32 kg), or a test or inspection that must pass."],
  ["Evidence out of date", "The requirement's value comes from an analysis that needs a re-run, so you can't call it met or not met yet."],
  ["Margin band", "A zone next to the threshold. Inside it the requirement is met, but only just."],
  ["Assumed threshold", "A threshold someone has proposed but the owner has not yet confirmed."],
  ["Decision", "A proposed change with its reasons and evidence. Anyone can propose; only a person can approve or reject."],
  ["Issue", "A frozen, signed-off configuration: every value, result and file hash at that moment. An imported issue mirrors one made outside Datum."],
  ["Accepted with a known gap", "An issue signed off even though something was out of date or not met, with the reason written down."],
];

export function GlossaryButton() {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button type="button" className="theme-btn help-btn" onClick={() => setOpen(true)} aria-label="Glossary" title="What do these words mean?">?</button>
      {open && (
        <Dialog title="What the words mean" onClose={() => setOpen(false)} wide
          footer={<button type="button" className="btn primary" onClick={() => setOpen(false)}>Close</button>}>
          <dl className="glossary">
            {GLOSSARY.map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}
          </dl>
          <p className="muted small">
            Want the tour again?{" "}
            <button
              type="button"
              className="link-btn"
              onClick={() => {
                try { localStorage.removeItem(INTRO_KEY); } catch { /* blocked */ }
                setOpen(false);
                navigate("/");
                window.dispatchEvent(new Event("datum:show-intro"));
              }}
            >
              Show the intro
            </button>
          </p>
        </Dialog>
      )}
    </>
  );
}

const INTRO_KEY = "datum.intro.v1";
const STEPS: { t: string; d: string; to: string; cta: string }[] = [
  { t: "Key numbers", d: "Every value the design depends on lives in one register, with an owner, a unit and a history. Change one and Datum works out what it affects.", to: "/parameters", cta: "See the key numbers" },
  { t: "Analyses", d: "Each analysis records exactly which values and files it used. When one of them changes, the analysis is flagged “Needs re-run”, and so is anything that depends on it.", to: "/stale", cta: "See what needs a re-run" },
  { t: "Requirements", d: "Requirements are checked against the latest up-to-date results: Met, Not met, or Evidence out of date when the result can't be trusted yet.", to: "/requirements", cta: "See the requirements" },
  { t: "Issue", d: "When everything is met on fresh evidence, a person signs off an issue: a frozen record of every value, result and file. The home page tells you what stands in the way.", to: "/", cta: "Back to what to do next" },
];

export function Intro() {
  const { path, query } = useLocation();
  const [step, setStep] = useState<number | null>(null);
  const cardRef = useRef<HTMLDivElement>(null);
  const close = useCallback(() => {
    try { localStorage.setItem(INTRO_KEY, "1"); } catch { /* ignore */ }
    setStep(null);
  }, []);

  useEffect(() => {
    try {
      if (DEMO_MODE) return;
      const onHome = path === "/";
      const skip = query.has("nointro");
      if (onHome && !skip && !localStorage.getItem(INTRO_KEY)) setStep(0);
    } catch { /* no storage */ }
  }, [path, query]);

  useEffect(() => {
    const show = () => setStep(0);
    window.addEventListener("datum:show-intro", show);
    return () => window.removeEventListener("datum:show-intro", show);
  }, []);

  useModalFocusTrap(step !== null, cardRef, close);

  if (step === null) return null;
  const s = STEPS[step];
  return (
    <div className="intro" onMouseDown={(e) => { if (e.target === e.currentTarget) close(); }}>
      <div
        ref={cardRef}
        className="intro-card"
        role="dialog"
        aria-modal="true"
        aria-label="How Datum works"
        tabIndex={-1}
      >
        <div className="intro-head">
          <span className="intro-k">How Datum works · {step + 1} of {STEPS.length}</span>
          <button type="button" className="link-btn" onClick={close}>Skip</button>
        </div>
        <div className="intro-steps">{STEPS.map((x, i) => <span key={x.t} className={`intro-dot${i === step ? " on" : i < step ? " done" : ""}`}>{i + 1}. {x.t}</span>)}</div>
        <h3>{s.t}</h3>
        <p>{s.d}</p>
        <div className="btn-row">
          {step > 0 && <button type="button" className="btn" onClick={() => setStep(step - 1)}>Back</button>}
          {step < STEPS.length - 1
            ? <button type="button" className="btn primary" onClick={() => setStep(step + 1)}>Next</button>
            : <button type="button" className="btn primary" onClick={close}>Got it</button>}
          <Link to={s.to} className="link-btn" onClick={close}>{s.cta}</Link>
        </div>
      </div>
    </div>
  );
}

export function Help({ children, tip }: { children: ReactNode; tip: string }) {
  return <span className="help" title={tip}>{children}</span>;
}
