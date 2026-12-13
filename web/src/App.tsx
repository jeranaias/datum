import { Component, type ErrorInfo, type ReactNode, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { DEMO_MODE, setActor, useApi } from "./api";
import { Link, navigate, useLocation } from "./router";
import { decodeSegment, isSafeInternalHref } from "./graphLogic";
import type { Summary } from "./types";
import { ActingContext, ErrorBox, ToastContext, type ActingCtx } from "./components/ui";
import { GlossaryButton, Intro, LabelsContext } from "./human";
import { Dashboard } from "./pages/Dashboard";
import { Readiness } from "./pages/Readiness";
import { Requirements, RequirementDetail } from "./pages/Requirements";
import { GraphPage } from "./pages/GraphPage";
import { Parameters, ParameterDetail } from "./pages/Parameters";
import { Analyses, AnalysisDetail } from "./pages/Analyses";
import { Runs, RunDetail } from "./pages/Runs";
import { Stale } from "./pages/Stale";
import { Decisions, DecisionDetail, NewDecision } from "./pages/Decisions";
import { Issues, IssueDetail, Freeze } from "./pages/Issues";
import { TradePage } from "./pages/Trade";
import { NotFound } from "./pages/NotFound";

const NAME_KEY = "datum.name", KIND_KEY = "datum.kind", THEME_KEY = "datum.theme";
type Theme = "system" | "light" | "dark";

function urlTheme(): Theme | null {
  try {
    const q = new URLSearchParams(window.location.search).get("theme");
    if (q === "light" || q === "dark" || q === "system") return q;
  } catch { /* ignore */ }
  return null;
}
function loadStoredTheme(): Theme {
  try {
    const t = localStorage.getItem(THEME_KEY);
    return t === "light" || t === "system" ? t : "dark";
  } catch {
    return "dark";
  }
}
function loadTheme(): { theme: Theme; fromUrl: boolean } {
  const forced = urlTheme();
  if (forced) return { theme: forced, fromUrl: true };
  return { theme: loadStoredTheme(), fromUrl: false };
}
function applyTheme(t: Theme) {
  if (t === "system") delete document.documentElement.dataset.theme;
  else document.documentElement.dataset.theme = t;
}
{ applyTheme(loadTheme().theme); }

const NAME_RE = /^[\p{L}\p{N}][\p{L}\p{N}\p{M}_ .,'@()-]*$/u;
function nameProblem(n: string): string | null {
  const s = n.trim();
  if (!s) return "a name is required";
  if (s.length > 80) return "a name is at most 80 characters";
  if (!NAME_RE.test(s)) return "use letters, digits, spaces and . , ' - _ @ ( )";
  if (!/\p{L}/u.test(s)) return "a name needs at least one letter";
  return null;
}

function readStoredName(): string {
  try { return localStorage.getItem(NAME_KEY) || "engineer"; } catch { return "engineer"; }
}
function readStoredKind(): "person" | "agent" {
  try { return localStorage.getItem(KIND_KEY) === "agent" ? "agent" : "person"; } catch { return "person"; }
}
function buildActorState(kind: "person" | "agent", rawName: string): { acting: ActingCtx; headerLabel: string } {
  const trimmed = rawName.trim();
  const problem = nameProblem(rawName);
  const label = `${kind}:${trimmed || "engineer"}${kind === "agent" ? ":web-ui" : ""}`;
  const headerLabel = problem ? `${kind}:${trimmed || "invalid"}${kind === "agent" ? ":web-ui" : ""}` : label;
  return {
    acting: { name: trimmed, label, human: kind === "person", problem },
    headerLabel,
  };
}
// Initialize X-Datum-Actor before first mount effects run so initial child fetches use stored actor.
{
  const initial = buildActorState(readStoredKind(), readStoredName());
  setActor(initial.headerLabel);
}

class ErrorBoundary extends Component<
  { resetKey: string; children: ReactNode },
  { error: Error | null }
> {
  constructor(props: { resetKey: string; children: ReactNode }) {
    super(props);
    this.state = { error: null };
  }
  static getDerivedStateFromError(error: Error) {
    return { error };
  }
  componentDidUpdate(prevProps: { resetKey: string }) {
    if (prevProps.resetKey !== this.props.resetKey && this.state.error) {
      this.setState({ error: null });
    }
  }
  componentDidCatch(_err: Error, _info: ErrorInfo) {
    // Error is rendered in fallback UI below.
  }
  render() {
    if (this.state.error) {
      return (
        <div className="page">
          <ErrorBox error={this.state.error.message || "Unexpected rendering error"} />
          <div className="btn-row">
            <button type="button" className="btn primary" onClick={() => this.setState({ error: null })}>Retry view</button>
            <Link to="/" className="btn" onClick={() => this.setState({ error: null })}>Back to dashboard</Link>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}

const NAV: { to: string; label: string; key: string }[] = [
  { to: "/readiness", label: "Readiness", key: "readiness" },
  { to: "/", label: "Next actions", key: "" },
  { to: "/requirements", label: "Requirements", key: "requirements" },
  { to: "/stale", label: "Needs re-run", key: "stale" },
  { to: "/decisions", label: "Decisions", key: "decisions" },
  { to: "/issues", label: "Issues", key: "issues" },
  { to: "/parameters", label: "Key numbers", key: "parameters" },
  { to: "/analyses", label: "Analyses", key: "analyses" },
  { to: "/runs", label: "Results", key: "runs" },
  { to: "/graph", label: "Graph", key: "graph" },
  { to: "/trade", label: "Compare", key: "trade" },
];

export function App() {
  const { path, query } = useLocation();
  const seg = useMemo(() => path.split("/").filter(Boolean).map(decodeSegment), [path]);
  const section = seg[0] ?? "";

  const initialTheme = useMemo(loadTheme, []);
  const [theme, setTheme] = useState<Theme>(initialTheme.theme);
  const persistThemeRef = useRef(!initialTheme.fromUrl);

  useEffect(() => {
    applyTheme(theme);
    if (!persistThemeRef.current) return;
    try { localStorage.setItem(THEME_KEY, theme); } catch { /* storage blocked */ }
  }, [theme]);

  useEffect(() => {
    const onMsg = (e: MessageEvent) => {
      if (e.origin !== window.location.origin) return;
      const d = e.data as { type?: string; theme?: string } | null;
      if (d?.type === "datum-theme" && (d.theme === "light" || d.theme === "dark" || d.theme === "system")) {
        persistThemeRef.current = true;
        setTheme(d.theme);
      }
    };
    window.addEventListener("message", onMsg);
    return () => window.removeEventListener("message", onMsg);
  }, []);

  const [name, setName] = useState(readStoredName);
  const [kind, setKind] = useState<"person" | "agent">(readStoredKind);
  const { acting, headerLabel } = useMemo(() => buildActorState(kind, name), [kind, name]);
  useEffect(() => { setActor(headerLabel); }, [headerLabel]);

  const summary = useApi<Summary>("/summary");
  const counts = summary.data?.counts;
  const project = summary.data?.project;

  const [toast, setToast] = useState<{ msg: string; err: boolean } | null>(null);
  const timer = useRef<number | undefined>(undefined);
  const show = useCallback((msg: string, err = false) => {
    setToast({ msg, err });
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setToast(null), err ? 6500 : 2600);
  }, []);
  useEffect(() => () => { window.clearTimeout(timer.current); }, []);

  const [menu, setMenu] = useState(false);
  useEffect(() => setMenu(false), [path]);

  useEffect(() => {
    const t = project ? `${project.name}` : "Datum";
    const sec = NAV.find((n) => n.key === section)?.label;
    document.title = `${seg[1] ? seg[1] + " · " : ""}${sec && section ? sec + " · " : ""}${t} · Datum`;
  }, [project, section, seg]);

  const staleN = counts ? (counts.analyses?.stale ?? 0) + (counts.analyses?.upstream ?? 0) : 0;
  const blockUnvDefault = project?.policy?.block_unverified_requirements ?? false;
  const reqRows = summary.data?.requirements ?? [];
  const blockedReqsN = reqRows.length > 0
    ? reqRows.filter((r) =>
        (r.gate ?? "block") === "block" && (
          r.status === "fail"
          || r.status === "stale"
          || (r.status === "unverified" && (r.block_unverified ?? blockUnvDefault))
        )).length
    : (counts
        ? (counts.requirements?.fail ?? 0)
          + (counts.requirements?.stale ?? 0)
          + (blockUnvDefault ? (counts.requirements?.unverified ?? 0) : 0)
        : 0);
  const failReqsN = reqRows.length > 0
    ? reqRows.filter((r) => (r.gate ?? "block") === "block" && r.status === "fail").length
    : (counts?.requirements?.fail ?? 0);

  const badge = (key: string) => {
    if (key === "readiness" && (blockedReqsN > 0 || staleN > 0)) {
      return <span className={`nav-count ${failReqsN > 0 ? "err" : "warn"} num`}>{blockedReqsN || staleN}</span>;
    }
    if (key === "stale" && staleN > 0) return <span className="nav-count warn num">{staleN}</span>;
    if (key === "decisions" && (counts?.decisions_pending ?? 0) > 0) return <span className="nav-count num">{counts!.decisions_pending}</span>;
    return null;
  };

  let page;
  if (section === "") page = <Dashboard />;
  else if (section === "readiness") page = <Readiness />;
  else if (section === "requirements") page = seg[1] ? <RequirementDetail key={seg[1]} id={seg[1]} /> : <Requirements />;
  else if (section === "graph") page = <GraphPage focus={query.get("node")} />;
  else if (section === "parameters") page = seg[1] ? <ParameterDetail key={seg[1]} id={seg[1]} /> : <Parameters />;
  else if (section === "analyses") page = seg[1] ? <AnalysisDetail key={seg[1]} name={seg[1]} /> : <Analyses />;
  else if (section === "runs") page = seg[1] ? <RunDetail key={seg[1]} id={seg[1]} /> : <Runs />;
  else if (section === "stale") page = <Stale />;
  else if (section === "decisions") page = seg[1] === "new" ? <NewDecision key={query.toString()} /> : seg[1] ? <DecisionDetail key={seg[1]} id={seg[1]} /> : <Decisions />;
  else if (section === "issues") page = seg[1] === "freeze" ? <Freeze /> : seg[1] ? <IssueDetail key={seg[1]} name={seg[1]} /> : <Issues />;
  else if (section === "trade") page = <TradePage />;
  else page = <NotFound />;

  return (
    <ToastContext.Provider value={show}>
      <ActingContext.Provider value={acting}>
      <LabelsContext.Provider value={summary.data?.labels ?? null}>
        <div className="app">
          <a href="#main-content" className="skip-link">Skip to main content</a>
          <header className="appbar">
            <Link to="/" className="brand" title="Next actions">
              <svg width="18" height="18" viewBox="0 0 18 18" aria-hidden="true">
                <rect x="1.5" y="1.5" width="15" height="15" rx="3.5" fill="none" stroke="currentColor" strokeWidth="1.3" opacity="0.5" />
                <path d="M4.5 9h9" stroke="var(--brand-accent)" strokeWidth="1.7" strokeLinecap="round" />
                <path d="M9 4.5v9" stroke="var(--brand-accent)" strokeWidth="1.7" strokeLinecap="round" opacity=".55" />
                <circle cx="9" cy="9" r="2.1" fill="var(--appbar)" stroke="var(--brand-accent)" strokeWidth="1.4" />
              </svg>
              Datum
            </Link>
            <button type="button" className={`menu-btn${menu ? " on" : ""}`} aria-label="Sections" aria-expanded={menu} onClick={() => setMenu((m) => !m)}>
              <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true"><path d="M2.5 4.5h11M2.5 8h11M2.5 11.5h11" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" /></svg>
            </button>
            <nav className={`appnav${menu ? " open" : ""}`} aria-label="Sections">
              {NAV.map((n) => (
                <Link key={n.key} to={n.to} className={section === n.key ? "cur" : ""} aria-current={section === n.key ? "page" : undefined}>
                  {n.label}{badge(n.key)}
                </Link>
              ))}
            </nav>
            <div className="spacer" />
            {project && (
              <span className="proj" title={project.description}>
                <span className="proj-n">{project.name}</span>
                {project.current_issue && <span className="proj-i num">{project.current_issue}</span>}
                <span className="proj-v">{project.active_variant}</span>
              </span>
            )}
            <GlossaryButton />
            <button type="button" className="theme-toggle" title={`Theme: ${theme}`} aria-label={`Theme: ${theme}`}
              onClick={() => {
                persistThemeRef.current = true;
                setTheme((t) => (t === "dark" ? "light" : t === "light" ? "system" : "dark"));
              }}>
              {theme === "light" ? (
                <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true"><circle cx="7" cy="7" r="2.8" fill="currentColor" /><path d="M7 .8v1.6M7 11.6v1.6M.8 7h1.6M11.6 7h1.6M2.6 2.6l1.1 1.1M10.3 10.3l1.1 1.1M2.6 11.4l1.1-1.1M10.3 3.7l1.1-1.1" stroke="currentColor" strokeWidth="1.2" strokeLinecap="round" /></svg>
              ) : theme === "dark" ? (
                <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true"><path d="M11.8 8.6A5.2 5.2 0 0 1 5.4 2.2a5.2 5.2 0 1 0 6.4 6.4z" fill="currentColor" /></svg>
              ) : (
                <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true"><circle cx="7" cy="7" r="5.4" fill="none" stroke="currentColor" strokeWidth="1.2" /><path d="M7 1.6a5.4 5.4 0 0 1 0 10.8z" fill="currentColor" /></svg>
              )}
              <span className="theme-l">{theme === "system" ? "Auto" : theme === "light" ? "Light" : "Dark"}</span>
            </button>
            <label className={`who${acting.problem ? " bad" : ""}${kind === "agent" ? " agent" : ""}`}
              title={DEMO_MODE ? "Read-only demo: explore as Person or Agent to see human-only gates. Run `datum serve` locally to write changes." : acting.problem ? `Refused: ${acting.problem}` : "Local mode: no sign-in. Every action is recorded under this name."}>
              <span className="mode">{DEMO_MODE ? "Read-only demo" : "Local mode"}</span>
              <select className="who-k" value={kind} aria-label="Acting as" onChange={(e) => {
                const k = e.target.value === "agent" ? "agent" : "person";
                setKind(k);
                setActor(buildActorState(k, name).headerLabel);
                try { localStorage.setItem(KIND_KEY, k); } catch { /* blocked */ }
              }}>
                <option value="person">Person</option>
                <option value="agent">Agent</option>
              </select>
              <input value={name} aria-label="Name" aria-invalid={!!acting.problem}
                onChange={(e) => {
                  const v = e.target.value;
                  setName(v);
                  setActor(buildActorState(kind, v).headerLabel);
                  try { localStorage.setItem(NAME_KEY, v); } catch { /* blocked */ }
                }}
                onKeyDown={(e) => { if (e.key === "Enter" || e.key === "Escape") (e.target as HTMLInputElement).blur(); }} />
              </label>
          </header>
          {summary.error && !summary.data && (
            <div className="banner err" role="alert">The Datum API is not reachable ({summary.error}). Start it with <code>datum serve</code>.</div>
          )}
          {summary.error && summary.data && (
            <div className="banner err" role="alert">Live summary refresh failed ({summary.error}). Displayed badges may be stale.</div>
          )}
          <main id="main-content" className="main" onClick={(e) => {
            // plain <a href="/..."> inside rendered text: keep it in the app
            const a = (e.target as HTMLElement).closest("a");
            const href = a?.getAttribute("href");
            if (a && isSafeInternalHref(href) && !a.hasAttribute("download") && !a.target && !e.defaultPrevented && e.button === 0 && !e.metaKey && !e.ctrlKey && !e.shiftKey && !e.altKey) {
              e.preventDefault();
              navigate(href);
            }
          }}>
            <ErrorBoundary resetKey={path}>{page}</ErrorBoundary>
          </main>
          {toast && <div className={`toast${toast.err ? " err" : ""}`} role={toast.err ? "alert" : "status"} aria-live={toast.err ? "assertive" : "polite"}>{toast.msg}</div>}
          <Intro />
        </div>
      </LabelsContext.Provider>
      </ActingContext.Provider>
    </ToastContext.Provider>
  );
}
