import { useMemo, useState } from "react";
import { useApi } from "../api";
import { Link, enc, setQuery } from "../router";
import { date, fmt, plural } from "../format";
import { buildGraphIndex, changeCount, simulateRipple } from "../graphLogic";
import type { AnalysisDetail, Graph, GraphNode, ParamDetail, ReqDetail, Summary } from "../types";
import { ActorTag, Chip, Dialog, ErrorBox, KV, Skeleton, Tag } from "../components/ui";
import { RippleHero } from "../components/Ripple";
import { DepGraph } from "../components/Graph";
import { Gauge, Spark } from "../components/charts";
import { RerunButton } from "./Stale";
import { aLabel, pLabel, useLabels } from "../human";

export function GraphPage({ focus }: { focus: string | null }) {
  const { data, error } = useApi<Graph>("/graph");
  const sum = useApi<Summary>("/summary");
  const [explain, setExplain] = useState(false);
  const [q, setQ] = useState("");
  const graphIndex = useMemo(() => (data ? buildGraphIndex(data) : undefined), [data]);
  const selected = useMemo(() => (focus && graphIndex ? graphIndex.nodeMap.get(focus) ?? null : null), [focus, graphIndex]);
  const rippleDepth = useMemo(() => {
    if (!data || !graphIndex) return undefined;
    if (selected && (selected.kind === "input" || selected.kind === "file")) {
      return simulateRipple(data, selected.id, graphIndex, "preview")?.depth;
    }
    if (sum.data?.ripple?.state === "live") return sum.data.ripple.depth;
    return undefined;
  }, [data, graphIndex, selected, sum.data]);

  const hits = useMemo(() => {
    const needle = q.trim().toLowerCase();
    if (!needle || !data) return [];
    return data.nodes
      .filter((n) => `${n.label ?? ""} ${n.ref ?? ""} ${n.sub ?? ""}`.toLowerCase().includes(needle))
      .slice(0, 8);
  }, [data, q]);

  if (error && !data) return <div className="page"><ErrorBox error={error} /></div>;
  if (!data) return <div className="page"><Skeleton /></div>;
  const counts = data.nodes.reduce<Record<string, number>>((a, n) => { a[n.kind] = (a[n.kind] ?? 0) + 1; return a; }, {});
  const staleN = data.nodes.filter((n) => n.kind === "analysis" && n.status !== "ok" && n.status !== "baseline").length;
  return (
    <div className={`split graph-split${selected ? " has-side" : ""}`}>
      <div className="left viewport">
        {error && <div style={{ position: "relative", zIndex: 12, padding: 12 }}><ErrorBox error={`Refresh failed (${error}) — showing cached graph.`} /></div>}
        {explain && sum.data && (
          <Dialog title="How one change spreads" wide onClose={() => setExplain(false)}>
            <RippleHero r={sum.data.ripple} reqs={sum.data.requirements} graph={data} />
          </Dialog>
        )}
        <DepGraph graph={data} selected={selected?.id ?? null} ripple={rippleDepth} onSelect={(n) => setQuery("node", n ? n.id : null)} focusKey={String(data.nodes.length)} />
        <div className="viewer-hud">
          <div className="hud-row">
            <div className="hud-box">
              <b>Dependency graph</b>
              <span className="faint num">{plural(counts.input ?? 0, "input")} · {plural(counts.analysis ?? 0, "analysis", "analyses")} · {plural(counts.output ?? 0, "output")} · {plural(counts.requirement ?? 0, "requirement")}</span>
            </div>
            {sum.data && <button type="button" className="btn small" onClick={() => setExplain(true)}>How one change spreads</button>}
            <label className="searchbox hud-search">
              <svg width="13" height="13" viewBox="0 0 13 13" aria-hidden="true"><circle cx="5.6" cy="5.6" r="4.2" fill="none" stroke="currentColor" strokeWidth="1.3" /><path d="M8.8 8.8l3 3" stroke="currentColor" strokeWidth="1.3" strokeLinecap="round" /></svg>
              <input value={q} aria-label="Find a node in the dependency graph" onChange={(e) => setQ(e.target.value)} placeholder="Find a node" />
              {hits.length > 0 && (
                <div className="hud-hits">
                  {hits.map((h) => <button type="button" key={h.id} onClick={() => { setQuery("node", h.id); setQ(""); }}><span className={`kd k-${h.kind}`} />{h.label}<span className="faint">{h.kind}</span></button>)}
                </div>
              )}
            </label>
          </div>
          <div className="hud-legend">
            <span><i className="accent" />design input</span><span><i className="ok" />current</span>
            <span><i className="warn" />stale</span><span><i className="err" />failing</span><span><i className="neutral" />never run / unverified</span>
            {staleN > 0 && <span className="warn-text">{plural(staleN, "analysis", "analyses")} not current: amber edges show why</span>}
          </div>
        </div>
      </div>
      {selected && (
        <aside className="side">
          <SidePanel node={selected} onClose={() => setQuery("node", null)} />
        </aside>
      )}
    </div>
  );
}

function SidePanel({ node, onClose }: { node: GraphNode; onClose: () => void }) {
  return (
    <div className="side-in">
      <header className="side-h">
        <span className={`kd k-${node.kind}`} />
        <div className="side-t">
          <span className="faint small">{node.kind}</span>
          <b className="num">{node.label}</b>
        </div>
        <div className="spacer" />
        <button type="button" className="btn ghost small icon" onClick={onClose} aria-label="Close panel">×</button>
      </header>
      {node.kind === "analysis" && <AnalysisSide name={node.ref} />}
      {(node.kind === "input" || node.kind === "output") && <ParamSide id={node.ref} kind={node.kind} />}
      {node.kind === "requirement" && <ReqSide id={node.ref} />}
      {node.kind === "file" && (
        <div className="side-b">
          <KV rows={[["Path", <code className="num">{node.ref}</code>], ["Role", "hashed input file: a changed hash makes its consumers stale"]]} />
        </div>
      )}
    </div>
  );
}

function AnalysisSide({ name }: { name: string }) {
  const { data, error } = useApi<AnalysisDetail>(`/analyses/${enc(name)}`);
  const L = useLabels();
  if (error && !data) return <div className="side-b"><ErrorBox error={error} /></div>;
  if (!data) return <div className="side-b"><Skeleton rows={4} /></div>;
  const stale = data.checks.filter((c) => c.status === "stale");
  return (
    <div className="side-b">
      {error && <ErrorBox error={error} />}
      <div className="side-row"><Chip status={data.status} /><Link to={`/analyses/${enc(name)}`} className="btn small">Open analysis</Link></div>
      {data.title && <p className="muted">{data.title}</p>}
      <h3>What changed</h3>
      {stale.length === 0 ? <p className="faint small">{data.status === "never_run" ? "Never run." : "Nothing: every input matches what the latest run used."}</p> : (
        <div className="diffs">
          {stale.map((c) => (
            <div key={`${c.kind}:${c.name}`} className="diff">
              <span className="strong">{c.kind === "param" ? pLabel(L, c.name) : c.name}</span>
              <span className="faint small">{c.kind}</span>
              {c.kind === "param" ? <span className="num"><s>{fmt(c.used)}</s> → <b>{fmt(c.current)}</b></span> : <span className="small">{c.detail}</span>}
            </div>
          ))}
        </div>
      )}
      <h3>Runs</h3>
      <div className="side-runs">
        {data.runs.slice(0, 6).map((r) => (
          <Link key={r.id} to={`/runs/${enc(r.id)}`} className="sr">
            <span className="num">{r.id}</span>{r.variant && r.variant !== "baseline" && <Tag tone="accent">{r.variant}</Tag>}
            <span className="faint">{date(r.time)}</span>
            <Chip status={r.status} small />
          </Link>
        ))}
        {data.runs.length === 0 && <span className="faint small">No runs yet.</span>}
      </div>
      <h3>Re-run</h3>
      <RerunButton analysis={name} manual={data.manual} />
    </div>
  );
}

function ParamSide({ id, kind }: { id: string; kind: "input" | "output" }) {
  const { data, error } = useApi<ParamDetail>(`/parameters/${enc(id)}`);
  const L = useLabels();
  if (error && !data) {
    return (
      <div className="side-b">
        <ErrorBox error={kind === "output" ? `Output "${id}" is not registered in the parameter table (${error}).` : error} />
      </div>
    );
  }
  if (!data) return <div className="side-b"><Skeleton rows={4} /></div>;
  const knownOwner = data.owner !== "input" && (!L?.analyses || data.owner in L.analyses);
  return (
    <div className="side-b">
      {error && <ErrorBox error={error} />}
      <div className="side-big"><span className="num">{fmt(data.value)}</span><span className="unit">{data.unit}</span></div>
      <div className="side-row"><Spark values={(data.history ?? []).map((h) => h.value)} w={180} h={34} /><Link to={`/parameters/${enc(id)}`} className="btn small">Open parameter</Link></div>
      <KV rows={[
        ["Name", data.name || "–"],
        ["Owner", data.owner === "input" ? <Tag tone="accent">design input</Tag> : knownOwner ? <Link to={`/analyses/${enc(data.owner)}`}>{aLabel(L, data.owner)}</Link> : <Tag>{data.owner}</Tag>],
        ["Tolerance", data.tolerance.text],
        ["Changes", changeCount(data.history)],
      ]} />
      <h3>Consumers: used vs now</h3>
      <div className="diffs">
        {data.consumer_detail.map((c) => (
          <Link key={c.analysis} to={`/analyses/${enc(c.analysis)}`} className={`diff s-${c.check}`}>
            <span className="strong">{aLabel(L, c.analysis)}</span>
            <span className="num">{c.check === "stale" ? <><s>{fmt(c.used)}</s> → <b>{fmt(c.current)}</b></> : fmt(c.used)}</span>
            <Chip status={c.check === "ok" ? "ok" : c.check} small />
          </Link>
        ))}
        {data.consumer_detail.length === 0 && <span className="faint small">Only requirements read this value.</span>}
      </div>
    </div>
  );
}

function ReqSide({ id }: { id: string }) {
  const { data, error } = useApi<ReqDetail>(`/requirements/${enc(id)}`);
  if (error && !data) return <div className="side-b"><ErrorBox error={error} /></div>;
  if (!data) return <div className="side-b"><Skeleton rows={4} /></div>;
  return (
    <div className="side-b">
      {error && <ErrorBox error={error} />}
      <div className="side-row"><Chip status={data.status} /><Link to={`/requirements/${enc(id)}`} className="btn small">Open requirement</Link></div>
      <p>{data.title}</p>
      <Gauge value={data.value} threshold={data.threshold} band={data.margin?.band ?? 0} op={data.op} status={data.status} unit={data.unit} />
      {data.detail && <p className="muted small">{data.detail}</p>}
      <h3>Evidence</h3>
      {(data.chain ?? []).map((c, idx) => c.run && (
        <Link key={`${c.param}:${c.owner}:${c.run.id}:${idx}`} to={`/runs/${enc(c.run.id)}`} className="sr">
          <span className="num">{c.run.id}</span><ActorTag actor={c.run.actor} compact /><Chip status={c.status} small />
        </Link>
      ))}
      {(data.evidence ?? []).map((e) => <div key={e.id} className="sr"><span className="num">{e.id}</span><span>{e.note}</span><Chip status={e.result} small /></div>)}
    </div>
  );
}
