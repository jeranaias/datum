// "Change one number, watch it ripple": shown live on the Dashboard AND as an explainer on Graph.
// Supports both the real live stale change (or latest resolved change) and an interactive
// "What if an input changes?" non-destructive preview computed straight from the dependency graph.
import { useMemo, useState } from "react";
import { Link, enc } from "../router";
import { date, fmt, plural } from "../format";
import type { Graph, Ripple, ReqRow } from "../types";
import { aLabel, fLabel, fmtQ, pLabel, rLabel, useLabels, Word } from "../human";

const SHOW = 5;

function Col({ k, items, more, d }: { k: string; items: React.ReactNode[]; more: number; d: number }) {
  return (
    <div className="rp-col" style={{ ["--d" as string]: d }}>
      <div className="rp-k">{k}</div>
      {items}
      {more > 0 && <div className="rp-node rp-more">+{more} more</div>}
    </div>
  );
}

/** Breadth-first downstream reach from any origin node in the live graph. */
export function simulateRipple(graph: Graph, originId: string): Ripple | null {
  const origin = graph.nodes.find((n) => n.id === originId);
  if (!origin) return null;
  const outEdges: Record<string, string[]> = {};
  for (const e of graph.edges) {
    (outEdges[e.source] ??= []).push(e.target);
  }
  const depth: Record<string, number> = { [originId]: 0 };
  let frontier = [originId];
  while (frontier.length) {
    const next: string[] = [];
    for (const cur of frontier) {
      for (const m of outEdges[cur] ?? []) {
        if (!(m in depth)) {
          depth[m] = depth[cur] + 1;
          next.push(m);
        }
      }
    }
    frontier = next;
  }
  const byKind = (kind: string) =>
    Object.keys(depth)
      .filter((nid) => graph.nodes.find((n) => n.id === nid)?.kind === kind)
      .map((nid) => nid.slice(nid.indexOf(":") + 1));
  return {
    state: "live",
    node: originId,
    kind: origin.kind === "file" ? "file" : "param",
    id: origin.ref,
    from: origin.sub,
    to: "if modified",
    unit: "",
    time: null,
    actor: null,
    note: "",
    detail: "",
    depth,
    analyses: byKind("analysis"),
    outputs: byKind("output"),
    requirements: byKind("requirement"),
    others: [],
  };
}

export function RipplePath({ r, reqs, preview = false }: { r: Ripple; reqs: ReqRow[]; preview?: boolean }) {
  const L = useLabels();
  const status = Object.fromEntries(reqs.map((q) => [q.id, q.status]));
  const an = [...r.analyses].sort((a, b) => (r.depth[`a:${a}`] ?? 0) - (r.depth[`a:${b}`] ?? 0));
  const rq = [...r.requirements].sort();
  return (
    <div className="rp" aria-label={`Ripple from ${r.id} through ${r.analyses.length} analyses to ${r.requirements.length} requirements`}>
      <Col k={preview ? "if changed" : "changed"} d={0} more={0} items={[
        <Link key="c" to={r.kind === "param" ? `/parameters/${enc(r.id)}` : "/stale"} className="rp-node rp-origin">
          <b>{r.kind === "param" ? pLabel(L, r.id) : fLabel(L, r.id)}</b>
          {preview
            ? <span className="small faint">{r.kind === "file" ? "tracked input file" : `now ${r.from || "–"}`}</span>
            : r.kind === "param" && <span className="num">{fmtQ(r.from as number, r.unit)} → {fmtQ(r.to as number, r.unit)}</span>}
        </Link>,
      ]} />
      <div className="rp-arrow" aria-hidden="true" />
      <Col k={preview ? "would go stale" : r.state === "live" ? "needs re-run" : "re-ran"} d={1} more={Math.max(0, an.length - SHOW)} items={an.slice(0, SHOW).map((a) => (
        <Link key={a} to={`/analyses/${enc(a)}`} className={`rp-node ${r.state === "live" || preview ? "rp-an" : "rp-ok"}`}>{aLabel(L, a)}</Link>
      ))} />
      <div className="rp-arrow" aria-hidden="true" />
      <Col k={preview ? "evidence goes stale" : r.state === "live" ? "evidence out of date" : "checked"} d={2} more={Math.max(0, rq.length - SHOW)} items={
        rq.length > 0
          ? rq.slice(0, SHOW).map((q) => (
            <Link key={q} to={`/requirements/${enc(q)}`} className="rp-node rp-rq">
              <span>{rLabel(L, q)}</span>
              {preview ? <span className="chip status warn small"><span className="dot" />Stale</span>
                : status[q] && <Word of="req" status={status[q]} small />}
            </Link>
          ))
          : [<div key="none" className="rp-node rp-more">No requirements depend on this directly</div>]
      } />
    </div>
  );
}

export function RippleHero({ r, reqs, graph, onDashboard = false }: {
  r: Ripple | null; reqs: ReqRow[]; graph?: Graph; onDashboard?: boolean;
}) {
  const L = useLabels();
  const [simNode, setSimNode] = useState<string>("");

  const origins = useMemo(() => {
    if (!graph) return [];
    const list = graph.nodes.filter((n) => n.kind === "input" || n.kind === "file");
    // Sort by downstream reach descending so the most impactful inputs appear first
    return list
      .map((n) => ({ node: n, sim: simulateRipple(graph, n.id) }))
      .filter((x) => x.sim && x.sim.analyses.length > 0)
      .sort((a, b) => (b.sim!.requirements.length - a.sim!.requirements.length) || (b.sim!.analyses.length - a.sim!.analyses.length) || a.node.label.localeCompare(b.node.label));
  }, [graph]);

  const previewRipple = useMemo(() => (simNode && graph ? simulateRipple(graph, simNode) : null), [simNode, graph]);
  const active = previewRipple ?? r ?? origins[0]?.sim ?? null;
  if (!active) return null;

  const isPreview = !!previewRipple || (!r && !!origins[0]);
  const live = !isPreview && active.state === "live";
  const who = active.actor?.replace(/^(person|agent):/, "");
  const what = active.kind === "param" ? pLabel(L, active.id) : fLabel(L, active.id);

  return (
    <section className={`hero ${live || isPreview ? "live" : "resolved"}${isPreview ? " preview" : ""}`} aria-label="Change impact ripple">
      <div className="hero-story">
        <div className="hero-top">
          <div className="hero-eyebrow">
            <span className="pulse-dot" aria-hidden="true" />
            {isPreview ? "Live ripple preview (what goes stale)" : live ? "How one change spreads — live" : "Last change, already re-run"}
            {!isPreview && active.time && <span className="faint"> · {who ? `${who}, ` : ""}{date(active.time)}</span>}
          </div>
          {origins.length > 0 && (
            <label className="rp-sim">
              <span className="faint small">Try changing:</span>
              <select className="select small" aria-label="Preview ripple for an input or file" value={simNode}
                onChange={(e) => setSimNode(e.target.value)}>
                <option value="">{r ? (r.state === "live" ? "Current stale change" : "Last recorded change") : "Select an input…"}</option>
                {origins.map(({ node, sim }) => (
                  <option key={node.id} value={node.id}>
                    {node.kind === "file" ? `[file] ${node.label}` : node.label} ({sim!.analyses.length} analyses, {sim!.requirements.length} reqs)
                  </option>
                ))}
              </select>
            </label>
          )}
        </div>
        <p className="hero-sentence">
          {isPreview ? (
            <>If <b>{what}</b> changes, <b>{plural(active.analyses.length, "analysis", "analyses")}</b> immediately go stale and <b>{plural(active.requirements.length, "requirement")}</b> lose fresh evidence until re-run.</>
          ) : (
            <>
              {active.kind === "param"
                ? <><b>{what}</b> changed from <b className="num">{fmtQ(active.from as number, active.unit)}</b> to <b className="num">{fmtQ(active.to as number, active.unit)}</b>. </>
                : <>The <b>{what}</b> changed. </>}
              {live
                ? <>{plural(active.analyses.length, "analysis", "analyses")} now need a re-run, so the evidence for {plural(active.requirements.length, "requirement")} is out of date until they do.</>
                : <>{plural(active.analyses.length, "analysis", "analyses")} were re-run and {plural(active.requirements.length, "requirement")} re-checked.</>}
            </>
          )}
        </p>
        {!isPreview && active.note && <p className="hero-note">“{active.note}”</p>}
        <div className="hero-actions">
          {simNode && r && <button className="btn small" onClick={() => setSimNode("")}>Back to live state</button>}
          {live && !onDashboard && <Link to="/" className="btn primary small">See what to do next</Link>}
          {live && onDashboard && <a href="#group-rerun" className="btn small">Jump to re-run plan</a>}
          <Link to={`/graph?node=${enc(active.node)}`} className="btn small">Inspect in dependency graph</Link>
          {!isPreview && active.others.length > 0 && (
            <span className="faint small">also changed: {active.others.map((o) => (L?.params[o]?.label ?? fLabel(L, o))).join(", ")}</span>
          )}
        </div>
        <span className="sr-only">{fmt(active.outputs.length)} results affected</span>
      </div>
      <div className="hero-graph"><RipplePath r={active} reqs={reqs} preview={isPreview} /></div>
    </section>
  );
}
