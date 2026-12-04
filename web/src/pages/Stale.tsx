import { useState } from "react";
import { changed, post, useApi } from "../api";
import { Link, enc } from "../router";
import { fmt, plural } from "../format";
import type { PlanItem, RunSummary, StaleData } from "../types";
import { Chip, Dialog, Empty, ErrorBox, PageHead, Panel, Skeleton, Stats, Tabs, Tag, useActing, useToast } from "../components/ui";
import { ActionCard } from "../components/Actions";
import { ANALYSIS_WORD, aLabel, fLabel, pLabel, useLabels, Word } from "../human";
import type { Home } from "./Dashboard";

export function RerunButton({ analysis, label = "Plan re-run of stale analyses" }: { analysis?: string; label?: string }) {
  const toast = useToast();
  const acting = useActing();
  const [plan, setPlan] = useState<PlanItem[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState<RunSummary[] | null>(null);
  const open = async () => {
    setDone(null);
    try { const r = await post<{ plan: PlanItem[] }>("/rerun", { yes: false }); setPlan(r.plan); } catch (e) { toast((e as Error).message, true); }
  };
  const runAll = async () => {
    setBusy(true);
    try {
      const r = await post<{ runs: RunSummary[] }>("/rerun", { yes: true });
      setDone(r.runs); toast(`Re-ran ${plural(r.runs.length, "analysis", "analyses")}`); changed();
    } catch (e) { toast((e as Error).message, true); } finally { setBusy(false); }
  };
  const runOne = async () => {
    if (!analysis) return;
    setBusy(true);
    try { const r = await post<{ run: RunSummary }>(`/analyses/${enc(analysis)}/run`); toast(`Recorded ${r.run.id}`); changed(); }
    catch (e) { toast((e as Error).message, true); } finally { setBusy(false); }
  };
  return (
    <>
      <div className="btn-row">
        <button className="btn primary" onClick={open}>
          <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true"><path d="M2.2 6a3.8 3.8 0 1 0 1.2-2.8M2.2 1.8v2.4h2.4" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" /></svg>
          {label}
        </button>
        {analysis && <button className="btn" disabled={busy} onClick={runOne}>Run {analysis} only</button>}
      </div>
      {plan && (
        <Dialog title={done ? "Re-run finished" : "Re-run plan (dry run)"} onClose={() => setPlan(null)} wide
          footer={done ? <button className="btn primary" onClick={() => setPlan(null)}>Close</button> : (
            <>
              <span className="faint small foot-note">Runs as <b>{acting.label}</b>, low CPU priority, capped threads.</span>
              <button className="btn" onClick={() => setPlan(null)}>Cancel</button>
              <button className="btn primary" disabled={busy || plan.filter((p) => !p.manual).length === 0} onClick={runAll}>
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
                  <span className="ps-why">{Object.entries(r.outputs).slice(0, 3).map(([k, v]) => `${k} ${fmt(v)}`).join(" · ")}</span>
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
                    {p.why.length > 0 && <div className="ps-why faint">{p.why.join(" · ")}</div>}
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

export function Stale() {
  const { data, error } = useApi<StaleData>("/stale");
  const home = useApi<Home>("/home");
  const L = useLabels();
  const [hover, setHover] = useState<string | null>(null);
  const [tab, setTab] = useState<"why" | "matrix">("why");
  if (error && !data) return <div className="page"><ErrorBox error={error} /></div>;
  if (!data || !home.data) return <div className="page"><Skeleton /></div>;
  const n = (s: string) => data.rows.filter((r) => r.status === s).length;
  const cards = home.data.actions.filter((a) => a.group === "rerun");
  const why = (
    <>
      {cards.length === 0 ? <Empty title="Nothing needs a re-run" icon="ok">Every analysis used the current values and files.</Empty>
        : cards.map((c, i) => <ActionCard key={c.id} c={c} n={i + 1} />)}
      <Panel title="Every analysis" pad={false}>
        <table className="grid">
          <thead><tr><th>Analysis</th><th>State</th><th>Why</th></tr></thead>
          <tbody>
            {data.rows.map((r) => (
              <tr key={r.name}>
                <td><Link to={`/analyses/${enc(r.name)}`} className="strong plain">{aLabel(L, r.name)}</Link> <span className="nm-id num">{r.name}</span></td>
                <td><Word of="analysis" status={r.status} /></td>
                <td className="muted">{r.status === "upstream" ? `Waiting on ${r.causes.map((c) => lowerFirst(aLabel(L, c))).join(", ")}.`
                  : r.status === "baseline" ? (L?.analyses[r.name]?.baseline ?? ANALYSIS_WORD.baseline[1])
                  : r.status === "stale" ? data.details.filter((d) => d.analysis === r.name && d.kind !== "upstream").slice(0, 2).map((d) => (d.kind === "order" ? `${d.name.split("/").pop()}: ${d.detail}` : d.kind === "file" ? `the ${fLabel(L, d.name)} changed` : `${pLabel(L, d.name)}: ${d.detail}`)).join("; ")
                  : ANALYSIS_WORD[r.status]?.[1] ?? ""}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Panel>
    </>
  );
  return (
    <div className="page">
      <PageHead title="What needs a re-run" sub="Analyses whose results are out of date, and why, in plain words. The full input-by-input grid is under Advanced."
        right={<Stats items={[
          { v: n("ok"), l: "Up to date", tone: "ok" }, { v: n("stale"), l: "Needs re-run", tone: n("stale") ? "warn" : "" },
          { v: n("upstream"), l: "Waiting on others", tone: n("upstream") ? "warn" : "" },
          ...(n("baseline") ? [{ v: n("baseline"), l: "Baseline" }] : []), ...(n("unverified") ? [{ v: n("unverified"), l: "Inputs unconfirmed" }] : []),
          { v: data.affected_requirements.length, l: "Requirements affected", tone: data.affected_requirements.length ? "warn" : "" },
        ]} />} />
      <Tabs value={tab} onChange={setTab} tabs={[{ v: "why", l: "Why" }, { v: "matrix", l: "Advanced: input matrix" }]} />
      {tab === "why" ? why : <>
      <Panel title="Analysis × input" pad={false} right={<span className="mx-legend"><span className="c ok">●</span> matches <span className="c stale">●</span> changed <span className="c unknown">?</span> not recorded <span className="c none">·</span> not used</span>}>
        <div className="mx-wrap">
          <table className="mx">
            <thead>
              <tr>
                <th className="mx-corner">analysis</th>
                {data.cols.map((c) => (
                  <th key={c.id} className={`mx-col k-${c.kind}${hover?.endsWith("|" + c.id) ? " hl" : ""}`} title={`${c.id}${c.owner && c.owner !== "input" ? ` (from ${c.owner})` : ""}`}>
                    <div><Link to={c.kind === "param" ? `/parameters/${enc(c.id)}` : "#"} className="num">{c.kind === "file" ? c.id.split("/").pop() : c.id}</Link></div>
                  </th>
                ))}
                <th className="mx-st">status</th>
              </tr>
            </thead>
            <tbody>
              {data.rows.map((r) => (
                <tr key={r.name} className={hover?.startsWith(r.name + "|") ? "hl" : ""}>
                  <th className="mx-row"><Link to={`/analyses/${enc(r.name)}`} className="num">{r.name}</Link><span className="faint num">{r.run ?? "never run"}</span></th>
                  {data.cols.map((c) => {
                    const key = `${r.name}|${c.id}`;
                    const cell = data.cells[key];
                    if (!cell) return <td key={c.id} className="c none">·</td>;
                    return (
                      <td key={c.id} className={`c ${cell.status}`} onMouseEnter={() => setHover(key)} onMouseLeave={() => setHover(null)}>
                        {cell.status === "stale" ? (
                          <span className="cell-diff num" title={cell.detail}>{c.kind === "param" && cell.used !== null ? <><s>{fmt(cell.used)}</s><b>{fmt(cell.current)}</b></> : "changed"}</span>
                        ) : cell.status === "ok" ? <span className="tick" title={cell.detail}>●</span> : <span title={cell.detail}>?</span>}
                        {hover === key && (
                          <div className="cell-tip">
                            <b className="num">{c.id}</b>
                            <span>{cell.detail}</span>
                            {cell.tolerance && <span className="faint">tolerance {cell.tolerance}</span>}
                          </div>
                        )}
                      </td>
                    );
                  })}
                  <td className="mx-st"><Chip status={r.status} small title={r.causes.length ? `upstream: ${r.causes.join(", ")}` : undefined} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>
      <div className="detail-grid">
        <Panel title="Why each analysis is stale" pad={false}>
          {data.details.length === 0 ? <Empty title="Nothing is stale" icon="ok">Every analysis used the current values and file hashes.</Empty> : (
            <table className="grid">
              <thead><tr><th>Analysis</th><th>Kind</th><th>Input</th><th>Detail</th><th>Tolerance</th></tr></thead>
              <tbody>
                {data.details.map((d, i) => (
                  <tr key={i}>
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
