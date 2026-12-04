import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { Link } from "../router";
import { fmt, shortHash } from "../format";
import type { Actor, Value } from "../types";

// ---------------------------------------------------------------- status chips
const TONE: Record<string, string> = {
  ok: "ok", pass: "ok", approved: "ok", current: "ok",
  marginal: "warn", stale: "warn", upstream: "warn", proposed: "warn", order: "warn",
  fail: "err", rejected: "err", missing: "err",
  never_run: "neutral", unverified: "neutral", superseded: "neutral", unknown: "neutral", file: "neutral", baseline: "neutral",
  input: "accent", output: "accent",
};
const LABEL: Record<string, string> = {
  never_run: "Never run", upstream: "Waiting on an earlier re-run", ok: "Up to date", pass: "Met", fail: "Not met",
  marginal: "Met, little margin", stale: "Out of date", unverified: "Unknown", proposed: "Waiting on a person",
  approved: "Approved", rejected: "Rejected", superseded: "Older result", unknown: "Not recorded", input: "Design input",
  missing: "Missing", baseline: "Kept as a baseline", current: "Up to date", order: "Changed after the run",
};
const TIP: Record<string, string> = {
  ok: "Its last run used the current values and files.", pass: "Met on up-to-date evidence, with margin.",
  marginal: "Met, but inside the margin band.", fail: "Not met on up-to-date evidence.",
  stale: "Something it depends on changed since the last run.", upstream: "An analysis it depends on needs a re-run first.",
  never_run: "No result recorded yet.", unverified: "No value or evidence yet (or inputs that can't be confirmed).",
  baseline: "Out of date on purpose; not counted.", unknown: "The run did not record which value it used.",
  proposed: "Only a person can approve or reject it.", superseded: "A newer result exists.",
};

export function tone(status: string): string { return TONE[status] ?? "neutral"; }
export function statusLabel(status: string): string { return LABEL[status] ?? status.replace(/_/g, " "); }

export function Chip({ status, label, small, title }: { status: string; label?: string; small?: boolean; title?: string }) {
  return (
    <span className={`chip status ${tone(status)}${small ? " small" : ""}`} title={title ?? TIP[status]}>
      <span className="dot" />{label ?? statusLabel(status)}
    </span>
  );
}

export function Tag({ children, tone: t = "neutral", title }: { children: ReactNode; tone?: string; title?: string }) {
  return <span className={`tag ${t}`} title={title}>{children}</span>;
}

export function ActorTag({ actor, compact }: { actor: Actor | null | undefined; compact?: boolean }) {
  if (!actor) return <span className="faint">–</span>;
  const agent = actor.kind === "agent";
  return (
    <span className={`actor ${agent ? "agent" : "person"}`} title={actor.label}>
      <span className="av" aria-hidden="true">
        {agent ? (
          <svg width="12" height="12" viewBox="0 0 12 12"><rect x="2" y="3.5" width="8" height="6" rx="1.6" fill="none" stroke="currentColor" strokeWidth="1.2" /><path d="M6 1.4v2M4.4 6.4h.01M7.6 6.4h.01" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" /></svg>
        ) : (
          <svg width="12" height="12" viewBox="0 0 12 12"><circle cx="6" cy="4.2" r="2.2" fill="none" stroke="currentColor" strokeWidth="1.2" /><path d="M2 10.6c.6-2 2.1-3 4-3s3.4 1 4 3" fill="none" stroke="currentColor" strokeWidth="1.2" strokeLinecap="round" /></svg>
        )}
      </span>
      <span className="an">{actor.name}</span>
      {!compact && agent && actor.model && <span className="am">{actor.model}</span>}
    </span>
  );
}

export function Hash({ value, n = 10 }: { value: string | null | undefined; n?: number }) {
  const [copied, setCopied] = useState(false);
  if (!value) return <span className="faint">–</span>;
  return (
    <button className="hash num" title={`${value} (click to copy)`} onClick={() => {
      void navigator.clipboard?.writeText(value).then(() => { setCopied(true); setTimeout(() => setCopied(false), 1200); });
    }}>{copied ? "copied" : shortHash(value, n)}</button>
  );
}

export function Val({ v, unit, strong }: { v: Value | undefined; unit?: string; strong?: boolean }) {
  return <span className={`num${strong ? " strong" : ""}`}>{fmt(v)}{unit ? <span className="unit"> {unit}</span> : null}</span>;
}

// ---------------------------------------------------------------- layout pieces
export function PageHead({ title, sub, crumbs, right, children }: {
  title: ReactNode; sub?: ReactNode; crumbs?: { label: string; to: string }[]; right?: ReactNode; children?: ReactNode;
}) {
  return (
    <div className="page-head">
      <div className="ph-title">
        {crumbs && crumbs.length > 0 && (
          <div className="ph-crumbs">
            {crumbs.map((c) => <span key={c.to}><Link to={c.to}>{c.label}</Link><span className="sep">/</span></span>)}
          </div>
        )}
        <h1>{title}</h1>
        {sub && <div className="muted">{sub}</div>}
        {children}
      </div>
      {right}
    </div>
  );
}

export interface StatItem { v: ReactNode; l: string; tone?: string; to?: string; title?: string }

export function Stats({ items }: { items: StatItem[] }) {
  return (
    <div className="stats">
      {items.map((s) => {
        const inner = <><span className="v num">{s.v}</span><span className="l">{s.l}</span></>;
        return s.to
          ? <Link key={s.l} to={s.to} className={`stat ${s.tone ?? ""}`} title={s.title}>{inner}</Link>
          : <div key={s.l} className={`stat ${s.tone ?? ""}`} title={s.title}>{inner}</div>;
      })}
    </div>
  );
}

export function Panel({ title, right, children, className, pad = true, id }: {
  title?: ReactNode; right?: ReactNode; children: ReactNode; className?: string; pad?: boolean; id?: string;
}) {
  return (
    <section className={`panel${className ? " " + className : ""}`} id={id}>
      {(title || right) && <header className="panel-h"><h2>{title}</h2><div className="spacer" />{right}</header>}
      <div className={pad ? "panel-b" : "panel-b flush"}>{children}</div>
    </section>
  );
}

export function KV({ rows }: { rows: [ReactNode, ReactNode][] }) {
  return (
    <dl className="kv">
      {rows.map(([k, v], i) => <div key={i}><dt>{k}</dt><dd>{v}</dd></div>)}
    </dl>
  );
}

export function Empty({ title, children, icon = "empty" }: { title: string; children?: ReactNode; icon?: "empty" | "ok" }) {
  return (
    <div className="empty">
      {icon === "ok" ? (
        <svg width="34" height="34" viewBox="0 0 34 34" aria-hidden="true"><circle cx="17" cy="17" r="15" fill="none" stroke="var(--ok)" strokeWidth="1.5" opacity=".5" /><path d="M11 17.5l4 4 8-9" fill="none" stroke="var(--ok)" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" /></svg>
      ) : (
        <svg width="34" height="34" viewBox="0 0 34 34" aria-hidden="true"><rect x="5" y="7" width="24" height="20" rx="4" fill="none" stroke="var(--text-3)" strokeWidth="1.5" /><path d="M10 14h14M10 19h9" stroke="var(--text-3)" strokeWidth="1.5" strokeLinecap="round" /></svg>
      )}
      <b>{title}</b>
      {children && <div className="muted">{children}</div>}
    </div>
  );
}

export function Skeleton({ rows = 6 }: { rows?: number }) {
  return (
    <div className="skel" aria-busy="true">
      <div className="sk sk-title" />
      {Array.from({ length: rows }, (_, i) => <div key={i} className="sk-row"><i /><i /><i /><i /></div>)}
    </div>
  );
}

export function ErrorBox({ error }: { error: string }) {
  return <div className="banner err"><b>Could not load:</b> {error}</div>;
}

export function Seg<T extends string>({ value, options, onChange, small }: {
  value: T; options: { v: T; l: ReactNode; n?: number }[]; onChange: (v: T) => void; small?: boolean;
}) {
  return (
    <div className={`seg${small ? " small" : ""}`} role="tablist">
      {options.map((o) => (
        <button key={o.v} role="tab" aria-selected={o.v === value} className={o.v === value ? "on" : ""} onClick={() => onChange(o.v)}>
          {o.l}{o.n !== undefined && <span className="n num">{o.n}</span>}
        </button>
      ))}
    </div>
  );
}

export function Tabs<T extends string>({ value, tabs, onChange }: {
  value: T; tabs: { v: T; l: string; count?: number; warn?: boolean }[]; onChange: (v: T) => void;
}) {
  return (
    <div className="tabs" role="tablist">
      {tabs.map((t) => (
        <button key={t.v} role="tab" aria-selected={t.v === value} className={`tab${t.v === value ? " active" : ""}`} onClick={() => onChange(t.v)}>
          {t.l}{t.count !== undefined && <span className={`count${t.warn ? " warn" : ""}`}>{t.count}</span>}
        </button>
      ))}
    </div>
  );
}

export function SearchBox({ value, onChange, placeholder }: { value: string; onChange: (v: string) => void; placeholder: string }) {
  return (
    <label className="searchbox">
      <svg width="13" height="13" viewBox="0 0 13 13" aria-hidden="true"><circle cx="5.6" cy="5.6" r="4.2" fill="none" stroke="currentColor" strokeWidth="1.3" /><path d="M8.8 8.8l3 3" stroke="currentColor" strokeWidth="1.3" strokeLinecap="round" /></svg>
      <input value={value} placeholder={placeholder} onChange={(e) => onChange(e.target.value)} />
      {value && <button className="clear" onClick={() => onChange("")} aria-label="Clear">×</button>}
    </label>
  );
}

// ---------------------------------------------------------------- dialog + toast
export function Dialog({ title, onClose, children, footer, wide }: {
  title: string; onClose: () => void; children: ReactNode; footer?: ReactNode; wide?: boolean;
}) {
  useEffect(() => {
    const on = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", on);
    return () => window.removeEventListener("keydown", on);
  }, [onClose]);
  return (
    <div className="scrim" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className={`dialog${wide ? " wide" : ""}`} role="dialog" aria-modal="true" aria-label={title}>
        <header><h2>{title}</h2><button className="btn ghost small icon" onClick={onClose} aria-label="Close">×</button></header>
        <div className="body">{children}</div>
        {footer && <footer>{footer}</footer>}
      </div>
    </div>
  );
}

type ToastFn = (msg: string, err?: boolean) => void;
export const ToastContext = createContext<ToastFn>(() => {});
export const useToast = () => useContext(ToastContext);

export interface ActingCtx { name: string; label: string; human: boolean; problem: string | null }
export const ActingContext = createContext<ActingCtx>({ name: "engineer", label: "person:engineer", human: true, problem: null });
export const useActing = () => useContext(ActingContext);

/** Shown next to human-only actions. */
export function HumanOnlyNote({ action }: { action: string }) {
  const a = useActing();
  if (a.human && !a.problem) {
    return <div className="note ok"><b>Human-only.</b> {action} is recorded under <b>{a.name}</b>. Agents can propose changes and run analyses, never approve decisions or freeze issues.</div>;
  }
  return (
    <div className="note err">
      <b>Human-only.</b> {action} needs a person. {a.problem ? `The Name box is refused: ${a.problem}.` : `You are acting as an agent (${a.label}); the server will refuse it.`}
    </div>
  );
}
