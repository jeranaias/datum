import { useState } from "react";
import { changed, executeVerifiedRerun, post, useApi } from "../api";
import { Link, enc } from "../router";
import { disambiguateFileLabel, fmt, plural } from "../format";
import type { PlanItem, RunSummary, StaleData } from "../types";
import { Chip, Dialog, Empty, ErrorBox, PageHead, Panel, Skeleton, Stats, Tabs, Tag, useActing, useToast } from "../components/ui";
import { ActionCard, RecordDialog } from "../components/Actions";
import { ANALYSIS_WORD, aLabel, fLabel, pLabel, useLabels, Word } from "../human";
import type { Home } from "./Dashboard";

export function RerunButton({ analysis, manual = false, label = "Plan re-run of stale analyses" }: { analysis?: string; manual?: boolean; label?: string }) {
  const toast = useToast();
  const acting = useActing();
  const [plan, setPlan] = useState<PlanItem[] | null>(null);
  const [confirmOne, setConfirmOne] = useState(false);
  const [recordOpen, setRecordOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState<RunSummary[] | null>(null);

  const open = async () => {
    setDone(null);
    setBusy(true);
    try {
      const r = await post<{ plan: PlanItem[] }>("/rerun", { yes: false });
      setPlan(r.plan ?? []);
    } catch (e) {
      toast((e as Error).message, true);
    } finally {
      setBusy(false);
    }
  };
  const runAll = async () => {
    const reviewed = (plan ?? []).filter((p) => !p.manual).map((p) => p.name);
    if (reviewed.length === 0) return;
    setBusy(true);
    try {
      const res = await executeVerifiedRerun(reviewed);
      if (res.drifted) {
        setPlan(res.plan);
        toast("Re-run plan changed since preview; review the updated plan before confirming.", true);
        return;
      }
      setDone(res.runs);
      toast(`Re-ran ${plural(res.runs.length, "analysis", "analyses")}`);
      changed();
    } catch (e) {
      toast((e as Error).message, true);
    } finally {
      setBusy(false);
    }
  };
  const runOne = async () => {
    if (!analysis) return;
    setBusy(true);
    try {
      const r = await post<{ run: RunSummary }>(`/analyses/${enc(analysis)}/run`);
      setConfirmOne(false);
      toast(`Recorded ${r.run.id}`);
      changed();
    } catch (e) {
      toast((e as Error).message, true);
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
      <div className="btn-row">
        <button type="button" className="btn primary" disabled={busy} onClick={open}>
          <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true"><path d="M2.2 6a3.8 3.8 0 1 0 1.2-2.8M2.2 1.8v2.4h2.4" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" /></svg>
          {label}
        </button>
        {analysis && !manual && <button type="button" className="btn" disabled={busy || !!acting.problem} onClick={() => setConfirmOne(true)}>Run {analysis} only</button>}
        {analysis && manual && <button type="button" className="btn" disabled={busy || !!acting.problem} onClick={() => setRecordOpen(true)}>Record result</button>}
      </div>
      {confirmOne && analysis && (
        <Dialog title={`Run ${analysis}?`} onClose={() => setConfirmOne(false)}
          footer={<>
            <button type="button" className="btn" onClick={() => setConfirmOne(false)}>Cancel</button>
            <button type="button" className="btn primary" disabled={busy || !!acting.problem} onClick={runOne}>{busy ? "Running…" : `Run ${analysis}`}</button>
          </>}>
          <p>Runs <code className="num">{analysis}</code> directly as <b>{acting.label}</b>. Upstream stale dependencies will not be re-run first unless you use the dependency-ordered plan.</p>
        </Dialog>
      )}
      {recordOpen && analysis && <RecordDialog analysis={analysis} onClose={() => setRecordOpen(false)} />}
      {plan && (
        <Dialog title={done ? "Re-run finished" : "Re-run plan (dry run)"} onClose={() => setPlan(null)} wide
          footer={done ? <button type="button" className="btn primary" onClick={() => setPlan(null)}>Close</button> : (
            <>
              <span className="faint small foot-note">Runs as <b>{acting.label}</b>, low CPU priority, capped threads.</span>
              <button type="button" className="btn" onClick={() => setPlan(null)}>Cancel</button>
              <button type="button" className="btn primary" disabled={busy || !!acting.problem || plan.filter((p) => !p.manual).length === 0} onClick={runAll}>
                {busy ? "Running…" : `Confirm: run ${plural(plan.filter((p) => !p.manual).length, "analysis", "analyses")}`}
              </button>
            </>
          )}>
          {done ? (
            <div className="plan">
              {done.map((r, i) => (
                <div key={r.id} className="plan-step done">
                  <span className="ps-n num">{i + 1}</span>
                  <Link to={`/runs/${enc(r.id)}`} className="num strong">{r.id}</Link>
                  <span className="ps-why">{Object.entries(r.outputs ?? {}).slice(0, 3).map(([k, v]) => `${k} ${fmt(v)}`).join(" · ")}</span>
                  <Chip status="ok" small />
                </div>
              ))}
              {done.length === 0 && <Empty title="Nothing ran" />}
            </div>
          ) : plan.length === 0 ? <Empty title="Nothing is stale" icon="ok">Every analysis is current.</Empty> : (
            <div className="plan">
              <p className="muted small">Dependency order: each step uses the outputs of the steps before it. Nothing has run yet.</p>
              {plan.map((p, i) => (
                <div key={p.name} className={`plan-step${p.manual ? " manual" : ""}`}>
                  <span className="ps-n num">{i + 1}</span>
                  <div className="ps-b">
                    <div>
                      <b className="num">{p.name}</b> <Chip status={p.status} small />{" "}
                      {p.collect && <Tag tone="accent">collect via {p.adapter ?? "adapter"}</Tag>}
                      {p.manual && <Tag tone="warn">manual: record by hand</Tag>}
                    </div>
                    {p.command && <code className="ps-cmd num">$ {p.command}</code>}
                    {(p.why?.length ?? 0) > 0 && <div className="ps-why faint">{p.why.join(" · ")}</div>}
                  </div>
                </div>
              ))}
            </div>
          )}
        </Dialog>
      )}
    </>
  );
}

function lowerFirst(s: string): string {
  if (!s || (s.length > 1 && s[1] === s[1].toUpperCase() && s[1] !== s[1].toLowerCase())) return s;
  return s[0].toLowerCase() + s.slice(1);
}

interface MatrixTip {
  row: string;
  col: string;
  id: string;
  detail: string;
  tolerance: string;
  x: number;
  y: number;
  below: boolean;
}

export function Stale() {
  const { data, error } = useApi<StaleData>("/stale");
  const home = useApi<Home>("/home");
  const L = useLabels();
  const [hover, setHover] = useState<MatrixTip | null>(null);
  const [tab, setTab] = useState<"why" | "matrix">("why");

  if (error && !data) return <div className="page"><ErrorBox error={error} /></div>;
  if (!data) return <div className="page"><Skeleton /></div>;

  const fileIds = data.cols.filter((c) => c.kind === "file").map((c) => c.id);
  const showTip = (el: HTMLElement, row: string, col: string, detail: string, tolerance: string) => {
    const rect = el.getBoundingClientRect();
    const below = rect.top < 110;
    const vw = typeof window !== "undefined" ? window.innerWidth : 1200;
    const x = Math.min(Math.max(rect.left + rect.width / 2, 120), vw - 120);
    const y = below ? rect.bottom + 8 : rect.top - 8;
    setHover({ row, col, id: col, detail, tolerance, x, y, below });
  };

  const n = (s: string) => data.rows.filter((r) => r.status === s).length;
  const cards = (home.data?.actions ?? []).filter((a) => a.group === "rerun");
  const why = (
    <>
      {home.error ? <ErrorBox error={`Could not load action guidance (${home.error})`} />
        : !home.data ? <Skeleton rows={3} />
        : cards.length === 0 ? <Empty title="Nothing needs a re-run" icon="ok">Every analysis used the current values and files.</Empty>
        : cards.map((c, i) => <ActionCard key={c.id} c={c} n={i + 1} />)}
      <Panel title="Every analysis" pad={false}>
        <table className="grid">
          <thead><tr><th>Analysis</th><th>State</th><th>Why</th></tr></thead>
          <tbody>
            {data.rows.map((r) => {
              const causes = r.causes ?? [];
              return (
                <tr key={r.name}>
                  <td><Link to={`/analyses/${enc(r.name)}`} className="strong plain">{aLabel(L, r.name)}</Link> <span className="nm-id num">{r.name}</span></td>
                  <td><Word of="analysis" status={r.status} /></td>
                  <td className="muted">{r.status === "upstream" ? `Waiting on ${causes.map((c) => lowerFirst(aLabel(L, c))).join(", ")}.`
                    : r.status === "baseline" ? (L?.analyses[r.name]?.baseline ?? ANALYSIS_WORD.baseline[1])
                    : r.status === "stale" ? data.details.filter((d) => d.analysis === r.name && d.kind !== "upstream").slice(0, 2).map((d) => (d.kind === "order" ? `${disambiguateFileLabel(d.name, undefined, fileIds)}: ${d.detail}` : d.kind === "file" ? `the ${fLabel(L, d.name, fileIds)} changed` : `${pLabel(L, d.name)}: ${d.detail}`)).join("; ")
                    : ANALYSIS_WORD[r.status]?.[1] ?? ""}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </Panel>
    </>
  );
  return (
    <div className="page">
      {error && <ErrorBox error={`Refresh failed (${error}) — showing cached staleness matrix.`} />}
      <PageHead title="What needs a re-run" sub="Analyses whose results are out of date, and why, in plain words. The full input-by-input grid is under Advanced."
        right={<Stats items={[
          { v: n("ok"), l: "Up to date", tone: "ok" }, { v: n("stale"), l: "Needs re-run", tone: n("stale") ? "warn" : "" },
          { v: n("upstream"), l: "Waiting on others", tone: n("upstream") ? "warn" : "" },
          ...(n("baseline") ? [{ v: n("baseline"), l: "Baseline" }] : []), ...(n("unverified") ? [{ v: n("unverified"), l: "Inputs unconfirmed" }] : []),
          { v: data.affected_requirements.length, l: "Requirements affected", tone: data.affected_requirements.length ? "warn" : "" },
        ]} />} />
      <Tabs label="Staleness views" value={tab} onChange={setTab} tabs={[{ v: "why", l: "Why" }, { v: "matrix", l: "Advanced: input matrix" }]} />
      {tab === "why" ? why : <>
      <Panel title="Analysis × input" pad={false} right={<span className="mx-legend"><span className="c ok">●</span> matches <span className="c stale">●</span> changed <span className="c unknown">?</span> not recorded <span className="c none">·</span> not used</span>}>
        <div className="mx-wrap" onScroll={() => setHover(null)}>
          <table className="mx">
            <thead>
              <tr>
                <th className="mx-corner">analysis</th>
                {data.cols.map((c) => (
                  <th key={c.id} className={`mx-col k-${c.kind}${hover?.col === c.id ? " hl" : ""}`} title={`${c.id}${c.owner && c.owner !== "input" ? ` (from ${c.owner})` : ""}`}>
                    <div>
                      {c.kind === "param"
                        ? <Link to={`/parameters/${enc(c.id)}`} className="num">{c.id}</Link>
                        : <span className="num">{disambiguateFileLabel(c.id, undefined, fileIds)}</span>}
                    </div>
                  </th>
                ))}
                <th className="mx-st">status</th>
              </tr>
            </thead>
            <tbody>
              {data.rows.map((r) => (
                <tr key={r.name} className={hover?.row === r.name ? "hl" : ""}>
                  <th className="mx-row"><Link to={`/analyses/${enc(r.name)}`} className="num">{r.name}</Link><span className="faint num">{r.run ?? "never run"}</span></th>
                  {data.cols.map((c) => {
                    const key = `${r.name}|${c.id}`;
                    const cell = data.cells[key];
                    if (!cell) return <td key={c.id} className="c none">·</td>;
                    const hasUsed = cell.used !== null && cell.used !== undefined;
                    return (
                      <td
                        key={c.id}
                        className={`c ${cell.status}`}
                        tabIndex={0}
                        onMouseEnter={(e) => showTip(e.currentTarget, r.name, c.id, cell.detail, cell.tolerance)}
                        onMouseLeave={() => setHover(null)}
                        onFocus={(e) => showTip(e.currentTarget, r.name, c.id, cell.detail, cell.tolerance)}
                        onBlur={() => setHover(null)}
                      >
                        {cell.status === "stale" ? (
                          <span className="cell-diff num" title={cell.detail}>{c.kind === "param" && hasUsed ? <><s>{fmt(cell.used)}</s><b>{fmt(cell.current)}</b></> : "changed"}</span>
                        ) : cell.status === "ok" ? <span className="tick" title={cell.detail}>●</span> : <span title={cell.detail}>?</span>}
                      </td>
                    );
                  })}
                  <td className="mx-st"><Chip status={r.status} small title={(r.causes?.length ?? 0) > 0 ? `upstream: ${r.causes.join(", ")}` : undefined} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {hover && (
          <div
            className={`cell-tip fixed${hover.below ? " below" : ""}`}
            style={{ left: hover.x, top: hover.y }}
            role="tooltip"
          >
            <b className="num">{hover.id}</b>
            <span>{hover.detail}</span>
            {hover.tolerance && <span className="faint">tolerance {hover.tolerance}</span>}
          </div>
        )}
      </Panel>
      <div className="detail-grid">
        <Panel title="Why each analysis is stale" pad={false}>
          {data.details.length === 0 ? <Empty title="Nothing is stale" icon="ok">Every analysis used the current values and file hashes.</Empty> : (
            <table className="grid">
              <thead><tr><th>Analysis</th><th>Kind</th><th>Input</th><th>Detail</th><th>Tolerance</th></tr></thead>
              <tbody>
                {data.details.map((d, i) => (
                  <tr key={`${d.analysis}:${d.kind}:${d.name}:${i}`}>
                    <td><Link to={`/analyses/${enc(d.analysis)}`} className="num strong">{d.analysis}</Link></td>
                    <td><Tag tone={d.kind === "upstream" ? "warn" : "neutral"}>{d.kind}</Tag></td>
                    <td className="num">{d.name}</td>
                    <td>{d.detail}</td>
                    <td className="num faint">{d.tolerance || "–"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Panel>
        <Panel title="Re-run">
          {data.plan.length === 0 ? <Empty title="No re-run needed" icon="ok" /> : (
            <>
              <ol className="plan-mini">
                {data.plan.map((p) => <li key={p.name}><span className="num strong">{p.name}</span> <Chip status={p.status} small /></li>)}
              </ol>
              <p className="muted small">Datum shows the plan first (a dry run). Nothing runs until you confirm.</p>
              <RerunButton />
            </>
          )}
          {data.affected_requirements.length > 0 && (
            <div className="affected">
              <span className="faint small">Requirements with stale evidence</span>
              <div className="chips">{data.affected_requirements.map((r) => <Link key={r} to={`/requirements/${enc(r)}`} className="chip status warn"><span className="dot" />{r}</Link>)}</div>
            </div>
          )}
        </Panel>
      </div>
      </>}
    </div>
  );
}
