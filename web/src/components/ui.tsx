import { createContext, useContext, useEffect, useId, useRef, useState, type KeyboardEvent as ReactKeyboardEvent, type ReactNode, type RefObject } from "react";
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
  output: "Analysis output", file: "Input file",
  missing: "Missing", baseline: "Kept as a baseline", current: "Up to date", order: "Changed after the run",
};
const TIP: Record<string, string> = {
  ok: "Its last run used the current values and files.", pass: "Met on up-to-date evidence, with margin.",
  marginal: "Met, but inside the margin band.", fail: "Not met on up-to-date evidence.",
  stale: "Something it depends on changed since the last run.", upstream: "An analysis it depends on needs a re-run first.",
  never_run: "No result recorded yet.", unverified: "No value or evidence yet (or inputs that can't be confirmed).",
  baseline: "Out of date on purpose; not counted.", unknown: "The run did not record which value it used.",
  proposed: "Only a person can approve or reject it.", approved: "Approved by a person.",
  rejected: "Rejected by a person.", superseded: "A newer result exists.",
  current: "Matches the current design value or file hash.", order: "Input file or artefact timestamp is newer than its run.",
  missing: "Declared input file was not found on disk.", input: "Design input controlled by the team.",
  output: "Value produced by an analysis.", file: "Hashed input file.",
};

const hasOwn = (o: object, k: string) => Object.prototype.hasOwnProperty.call(o, k);

function safeStatusKey(status: unknown): string {
  return typeof status === "string" && status.trim() ? status.trim() : "unknown";
}

export function tone(status: unknown): string {
  const s = safeStatusKey(status);
  return hasOwn(TONE, s) ? TONE[s] : "neutral";
}

export function statusLabel(status: unknown): string {
  const s = safeStatusKey(status);
  return hasOwn(LABEL, s) ? LABEL[s] : s.replace(/_/g, " ");
}

export function Chip({ status, label, small, title }: { status: string; label?: string; small?: boolean; title?: string }) {
  const s = safeStatusKey(status);
  const tip = title ?? (hasOwn(TIP, s) ? TIP[s] : undefined);
  return (
    <span className={`chip status ${tone(s)}${small ? " small" : ""}`} title={tip}>
      <span className="dot" />{label ?? statusLabel(s)}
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
  const timerRef = useRef<number | undefined>(undefined);
  useEffect(() => () => { window.clearTimeout(timerRef.current); }, []);
  if (!value) return <span className="faint">–</span>;
  return (
    <button
      type="button"
      className="hash num"
      aria-label={`Copy hash ${shortHash(value, n)}`}
      title={`${value} (click to copy)`}
      onClick={() => {
        if (!navigator.clipboard?.writeText) return;
        void navigator.clipboard.writeText(value).then(() => {
          setCopied(true);
          window.clearTimeout(timerRef.current);
          timerRef.current = window.setTimeout(() => setCopied(false), 1200);
        }).catch(() => { /* clipboard unavailable */ });
      }}
    >
      {copied ? "copied" : shortHash(value, n)}
    </button>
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
          <nav className="ph-crumbs" aria-label="Breadcrumb">
            {crumbs.map((c, i) => <span key={`${c.to}:${i}`}><Link to={c.to}>{c.label}</Link><span className="sep" aria-hidden="true">/</span></span>)}
          </nav>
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
      {items.map((s, i) => {
        const inner = <><span className="v num">{s.v}</span><span className="l">{s.l}</span></>;
        return s.to
          ? <Link key={`${s.l}:${i}`} to={s.to} className={`stat ${s.tone ?? ""}`} title={s.title}>{inner}</Link>
          : <div key={`${s.l}:${i}`} className={`stat ${s.tone ?? ""}`} title={s.title}>{inner}</div>;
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
  return <div className="banner err" role="alert"><b>Could not load:</b> {error}</div>;
}

export function Seg<T extends string>({ value, options, onChange, small, label }: {
  value: T; options: { v: T; l: ReactNode; n?: number }[]; onChange: (v: T) => void; small?: boolean; label?: string;
}) {
  return (
    <div className={`seg${small ? " small" : ""}`} role="group" aria-label={label ?? "Filter options"}>
      {options.map((o) => (
        <button key={o.v} type="button" aria-pressed={o.v === value} className={o.v === value ? "on" : ""} onClick={() => onChange(o.v)}>
          {o.l}{o.n !== undefined && <span className="n num">{o.n}</span>}
        </button>
      ))}
    </div>
  );
}

export function Tabs<T extends string>({ value, tabs, onChange, label }: {
  value: T; tabs: { v: T; l: string; count?: number; warn?: boolean }[]; onChange: (v: T) => void; label?: string;
}) {
  const tabRefs = useRef<(HTMLButtonElement | null)[]>([]);
  const onKeyDown = (e: ReactKeyboardEvent<HTMLDivElement>) => {
    if (tabs.length === 0) return;
    const idx = tabs.findIndex((t) => t.v === value);
    let nextIdx = -1;
    if (e.key === "ArrowRight") nextIdx = (idx + 1) % tabs.length;
    else if (e.key === "ArrowLeft") nextIdx = (idx - 1 + tabs.length) % tabs.length;
    else if (e.key === "Home") nextIdx = 0;
    else if (e.key === "End") nextIdx = tabs.length - 1;
    if (nextIdx >= 0) {
      e.preventDefault();
      onChange(tabs[nextIdx].v);
      tabRefs.current[nextIdx]?.focus();
    }
  };
  return (
    <div className="tabs" role="tablist" aria-label={label ?? "View tabs"} onKeyDown={onKeyDown}>
      {tabs.map((t, i) => (
        <button
          key={t.v}
          ref={(el) => { tabRefs.current[i] = el; }}
          type="button"
          role="tab"
          aria-selected={t.v === value}
          tabIndex={t.v === value ? 0 : -1}
          className={`tab${t.v === value ? " active" : ""}`}
          onClick={() => onChange(t.v)}
        >
          {t.l}{t.count !== undefined && <span className={`count num${t.warn ? " warn" : ""}`}>{t.count}</span>}
        </button>
      ))}
    </div>
  );
}

export function SearchBox({ value, onChange, placeholder }: { value: string; onChange: (v: string) => void; placeholder: string }) {
  return (
    <label className="searchbox">
      <svg width="13" height="13" viewBox="0 0 13 13" aria-hidden="true"><circle cx="5.6" cy="5.6" r="4.2" fill="none" stroke="currentColor" strokeWidth="1.3" /><path d="M8.8 8.8l3 3" stroke="currentColor" strokeWidth="1.3" strokeLinecap="round" /></svg>
      <input value={value} placeholder={placeholder} aria-label={placeholder} onChange={(e) => onChange(e.target.value)} />
      {value && <button type="button" className="clear" onClick={() => onChange("")} aria-label="Clear search">×</button>}
    </label>
  );
}

// ---------------------------------------------------------------- shared modal focus trap + overlay stack
const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';
const overlayStack: symbol[] = [];

export function useModalFocusTrap(
  active: boolean,
  containerRef: RefObject<HTMLElement | null>,
  onClose: () => void,
) {
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;

  useEffect(() => {
    if (!active) return;
    const id = Symbol("modal");
    overlayStack.push(id);
    const prevFocus = document.activeElement as HTMLElement | null;
    const el = containerRef.current;
    const first = el?.querySelector<HTMLElement>(FOCUSABLE) ?? el;
    first?.focus();

    const onKey = (e: KeyboardEvent) => {
      if (overlayStack[overlayStack.length - 1] !== id) return;
      if (e.key === "Escape") {
        e.preventDefault();
        onCloseRef.current();
        return;
      }
      if (e.key === "Tab" && el) {
        const items = Array.from(el.querySelectorAll<HTMLElement>(FOCUSABLE));
        if (items.length === 0) return;
        const firstEl = items[0];
        const lastEl = items[items.length - 1];
        if (e.shiftKey && document.activeElement === firstEl) {
          e.preventDefault();
          lastEl.focus();
        } else if (!e.shiftKey && document.activeElement === lastEl) {
          e.preventDefault();
          firstEl.focus();
        }
      }
    };
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
      const idx = overlayStack.lastIndexOf(id);
      if (idx >= 0) overlayStack.splice(idx, 1);
      if (prevFocus && document.contains(prevFocus)) {
        prevFocus.focus();
      }
    };
  }, [active, containerRef]);
}

// ---------------------------------------------------------------- dialog + toast
export function Dialog({ title, onClose, children, footer, wide }: {
  title: string; onClose: () => void; children: ReactNode; footer?: ReactNode; wide?: boolean;
}) {
  const dialogRef = useRef<HTMLDivElement>(null);
  const titleId = useId();
  useModalFocusTrap(true, dialogRef, onClose);
  return (
    <div className="scrim" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div
        ref={dialogRef}
        className={`dialog${wide ? " wide" : ""}`}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
      >
        <header>
          <h2 id={titleId}>{title}</h2>
          <button type="button" className="btn ghost small icon" onClick={onClose} aria-label="Close">×</button>
        </header>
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
export const ActingContext = createContext<ActingCtx>({
  name: "",
  label: "unknown",
  human: false,
  problem: "actor identity not initialized",
});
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
