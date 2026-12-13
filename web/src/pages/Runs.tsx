import { useMemo, useState } from "react";
import type { ColumnDef } from "@tanstack/react-table";
import { useApi } from "../api";
import { Link, enc, navigate, setQuery, useLocation } from "../router";
import { date, duration, fmt } from "../format";
import type { RunDetail, RunSummary } from "../types";
import { ActorTag, Chip, Empty, ErrorBox, Hash, KV, PageHead, Panel, SearchBox, Seg, Skeleton, Stats, Tag } from "../components/ui";
import { SortTable } from "../components/SortTable";

export function Runs() {
  const { data, error } = useApi<RunSummary[]>("/runs");
  const { query } = useLocation();
  const who = (query.get("who") ?? "all") as "all" | "person" | "agent";
  const [q, setQ] = useState("");
  const rows = useMemo(() => {
    const needle = q.trim().toLowerCase();
    return (data ?? [])
      .filter((r) => who === "all" || r.actor.kind === who)
      .filter((r) => !needle || `${r.id} ${r.analysis} ${r.actor.label} ${r.variant ?? ""}`.toLowerCase().includes(needle));
  }, [data, who, q]);
  const columns = useMemo<ColumnDef<RunSummary, unknown>[]>(() => [
    { accessorKey: "id", header: "Run", cell: (c) => <Link to={`/runs/${enc(c.row.original.id)}`} className="num strong">{c.row.original.id}</Link> },
    { accessorKey: "analysis", header: "Analysis", cell: (c) => <Link to={`/analyses/${enc(c.row.original.analysis)}`}>{c.row.original.analysis}</Link> },
    { accessorKey: "variant", header: "Variant", cell: (c) => <Tag tone={c.row.original.variant === "baseline" ? "neutral" : "accent"}>{c.row.original.variant ?? "–"}</Tag> },
    { accessorFn: (r) => r.actor.label, id: "actor", header: "By", cell: (c) => <ActorTag actor={c.row.original.actor} /> },
    { accessorKey: "time", header: "When", cell: (c) => <span className="faint">{date(c.row.original.time)}</span> },
    { accessorFn: (r) => r.duration_s ?? 0, id: "dur", header: "Duration", meta: { r: true }, cell: (c) => <span className="num faint">{duration(c.row.original.duration_s)}</span> },
    { id: "outs", header: "Outputs", enableSorting: false, meta: { cls: "outs" }, cell: (c) => Object.entries(c.row.original.outputs ?? {}).slice(0, 3).map(([k, v]) => <span key={k} className="kvp"><span className="faint">{k}</span> <span className="num">{fmt(v)}</span></span>) },
    { accessorKey: "status", header: "Status", cell: (c) => <Chip status={c.row.original.status} small /> },
  ], []);
  if (error && !data) return <div className="page"><ErrorBox error={error} /></div>;
  if (!data) return <div className="page"><Skeleton /></div>;
  const agents = data.filter((r) => r.actor.kind === "agent").length;
  return (
    <div className="page">
      {error && <ErrorBox error={`Refresh failed (${error}) — showing cached runs.`} />}
      <PageHead title="Runs" sub="Every recorded execution: exactly which values and file hashes it used, what it produced, and who ran it."
        right={<Stats items={[{ v: data.length, l: "Runs" }, { v: data.filter((r) => r.latest).length, l: "Latest", tone: "ok" }, { v: agents, l: "By agents", tone: "accent" }, { v: data.length - agents, l: "By people" }]} />} />
      <div className="toolbar">
        <Seg label="Filter runs by actor kind" value={who} onChange={(v) => setQuery("who", v === "all" ? null : v)} options={[{ v: "all", l: "All", n: data.length }, { v: "agent", l: "Agents", n: agents }, { v: "person", l: "People", n: data.length - agents }]} />
        <SearchBox value={q} onChange={setQ} placeholder="Run, analysis, actor, variant" />
      </div>
      <div className="card tablewrap">
        <SortTable data={rows} columns={columns} getRowId={(r) => r.id} initial={[{ id: "time", desc: true }]} onRow={(r) => navigate(`/runs/${enc(r.id)}`)} />
        {rows.length === 0 && <Empty title="No run matches" />}
      </div>
    </div>
  );
}

export function RunDetail({ id }: { id: string }) {
  const { data, error } = useApi<RunDetail>(`/runs/${enc(id)}`);
  const [showLog, setShowLog] = useState(true);
  if (error && !data) return <div className="page"><PageHead title={id} crumbs={[{ label: "Runs", to: "/runs" }]} /><ErrorBox error={error} /></div>;
  if (!data) return <div className="page"><Skeleton /></div>;
  const r = data;
  const inputs = r.inputs ?? [];
  const files = r.files ?? [];
  const outputs = r.outputs ?? [];
  const failures = r.failures ?? [];
  const artefacts = r.artefacts ?? [];
  const issues = r.issues ?? [];
  const changedN = inputs.filter((i) => i.status !== "ok").length + files.filter((f) => f.status !== "ok").length;

  return (
    <div className="page">
      {error && <ErrorBox error={`Refresh failed (${error}) — showing cached run state.`} />}
      <PageHead crumbs={[{ label: "Runs", to: "/runs" }, { label: r.analysis, to: `/analyses/${enc(r.analysis)}` }]}
        title={<span className="num">{r.id}</span>}
        sub={<>Run of <Link to={`/analyses/${enc(r.analysis)}`}>{r.analysis}</Link> on {date(r.time)}{r.variant ? <> for variant <b>{r.variant}</b></> : null}</>}
        right={<Stats items={[{ v: inputs.length + files.length, l: "Inputs" }, { v: outputs.length, l: "Outputs" }, { v: changedN, l: "Changed since", tone: changedN ? "warn" : "ok" }, { v: duration(r.duration_s), l: "Duration" }]} />}>
        <div className="ph-meta">
          <Chip status={r.status} />
          {r.latest ? <Tag tone="ok">latest run of {r.analysis}</Tag> : <Tag>superseded</Tag>}
          {issues.map((i) => <Link key={i} to={`/issues/${enc(i)}`} className="tag accent num">in issue {i}</Link>)}
          {r.previous && <Link to={`/runs/${enc(r.previous)}`} className="small">← previous run {r.previous}</Link>}
        </div>
      </PageHead>
      <div className="detail-grid wide-left">
        <Panel title="Inputs used vs current" pad={false} right={changedN ? <span className="warn-text small">{changedN} changed or unconfirmed since this run</span> : <span className="ok-text small">all still current</span>}>
          <table className="grid diff-table">
            <thead><tr><th>Input</th><th className="r">Used</th><th className="r">Current</th><th>Tolerance</th><th>Status</th></tr></thead>
            <tbody>
              {inputs.map((i) => (
                <tr key={i.name} className={i.status !== "ok" ? "changed" : ""}>
                  <td><Link to={`/parameters/${enc(i.name)}`} className="num strong">{i.name}</Link>{i.owner && i.owner !== "input" && <span className="faint small"> from {i.owner}</span>}</td>
                  <td className="r num">{fmt(i.used)} <span className="unit">{i.unit}</span></td>
                  <td className="r num">{i.status !== "ok" ? <span className="diff-new">{fmt(i.current)}</span> : fmt(i.current)} <span className="unit">{i.unit}</span></td>
                  <td className="num faint">{i.tolerance}</td>
                  <td><Chip status={i.status} small label={i.status === "ok" ? "Same" : i.status === "stale" ? "Changed" : undefined} /></td>
                </tr>
              ))}
              {files.map((f) => (
                <tr key={f.path} className={f.status !== "ok" ? "changed" : ""}>
                  <td>
                    <span className="strong">{f.label || f.path}</span>
                    {f.label && f.label !== f.path && <span className="nm-id num"> {f.path}</span>}
                  </td>
                  <td className="r"><Hash value={f.used} n={12} /></td>
                  <td className="r">{f.status === "ok" ? <Hash value={f.current} n={12} /> : <span className="diff-new"><Hash value={f.current} n={12} /></span>}</td>
                  <td className="num faint">sha256</td>
                  <td><Chip status={f.status} small label={f.status === "ok" ? "Same" : f.status === "stale" ? "Changed" : undefined} /></td>
                </tr>
              ))}
              {inputs.length + files.length === 0 && <tr><td colSpan={5} className="faint">This run recorded no inputs.</td></tr>}
            </tbody>
          </table>
        </Panel>
        <Panel title="Who and how">
          <KV rows={[
            ["Actor", <ActorTag actor={r.actor} />],
            ["Kind", r.actor.kind === "agent" ? <span>agent{r.actor.model ? <> · model <code className="num">{r.actor.model}</code></> : null}</span> : "person"],
            ["Time", date(r.time)],
            ["Duration", duration(r.duration_s)],
            ["Command", r.command ? <code className="num">$ {r.command}</code> : <span className="faint">recorded, not run by Datum</span>],
            ["Exit code", r.exit_code ?? "–"],
            ["Issue label", r.issue ?? "–"],
            ["Run file", <Hash value={r.source_sha256} n={12} />],
          ]} />
          {r.notes && <p className="note">{r.notes}</p>}
        </Panel>
      </div>
      <div className="detail-grid">
        {failures.length > 0 && (
          <Panel title={`Outside tolerance (${failures.length})`} className="fail-panel">
            <ul className="fail-list">{failures.map((f, i) => <li key={`${f.label}:${i}`}>{f.text}</li>)}</ul>
          </Panel>
        )}
        <Panel title="Outputs">
          {outputs.length === 0 ? <Empty title="No outputs recorded" /> : (
            <div className="outs-grid">
              {outputs.map((o) => o.owned ? (
                <Link key={o.name} to={`/parameters/${enc(o.name)}`} className="out-tile">
                  <span className="l num">{o.name}</span>
                  <span className="v num">{fmt(o.value)}<span className="unit"> {o.unit}</span></span>
                </Link>
              ) : (
                <div key={o.name} className="out-tile extra">
                  <span className="l num">{o.name}</span>
                  <span className="v num">{fmt(o.value)}<span className="unit"> {o.unit}</span></span>
                  <span className="faint small">kept in the run only</span>
                </div>
              ))}
            </div>
          )}
          {artefacts.length > 0 && (
            <>
              <h3>Artefacts</h3>
              {artefacts.map((a) => <div key={a.path} className="sr"><span className="num">{a.path}</span><Hash value={a.sha256} n={12} /></div>)}
            </>
          )}
        </Panel>
        <Panel title="Log" right={r.log && <button type="button" className="btn ghost small" onClick={() => setShowLog((s) => !s)}>{showLog ? "Hide" : "Show"}</button>}>
          {r.log ? (showLog && <pre className="log">{r.log}</pre>) : <Empty title="No output captured">The command printed nothing, or the run was recorded from a file.</Empty>}
        </Panel>
      </div>
    </div>
  );
}
