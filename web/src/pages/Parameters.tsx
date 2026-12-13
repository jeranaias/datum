import { useMemo, useState } from "react";
import type { ColumnDef } from "@tanstack/react-table";
import { changed, post, useApi } from "../api";
import { Link, enc, navigate, setQuery, useLocation } from "../router";
import { date, fmt, isNonFiniteLiteral, isNum, parseInputValue } from "../format";
import { changeCount } from "../graphLogic";
import type { ParamDetail, ParamRow } from "../types";
import { ActorTag, Chip, Empty, ErrorBox, KV, PageHead, Panel, SearchBox, Seg, Skeleton, Stats, Tag, useActing, useToast } from "../components/ui";
import { HistoryChart, Spark, type HMarker, type HPoint } from "../components/charts";
import { SortTable } from "../components/SortTable";

export function Parameters() {
  const { data, error } = useApi<ParamRow[]>("/parameters");
  const { query } = useLocation();
  const kind = (query.get("kind") ?? "all") as "all" | "input" | "output";
  const [q, setQ] = useState("");
  const rows = useMemo(() => {
    const needle = q.trim().toLowerCase();
    return (data ?? [])
      .filter((p) => kind === "all" || (kind === "input" ? p.owner === "input" : p.owner !== "input"))
      .filter((p) => !needle || `${p.id} ${p.name} ${p.owner}`.toLowerCase().includes(needle));
  }, [data, kind, q]);
  const columns = useMemo<ColumnDef<ParamRow, unknown>[]>(() => [
    { accessorKey: "id", header: "Parameter", cell: (c) => <div className="two"><Link to={`/parameters/${enc(c.row.original.id)}`} className="num strong">{c.row.original.id}</Link><span className="faint">{c.row.original.name}</span></div> },
    { accessorFn: (p) => (isNum(p.value) ? p.value : Number.NEGATIVE_INFINITY), id: "value", header: "Value", meta: { r: true }, cell: (c) => <span className="num strong">{fmt(c.row.original.value)}</span> },
    { accessorKey: "unit", header: "Unit", cell: (c) => <span className="unit">{c.row.original.unit}</span> },
    { accessorKey: "owner", header: "Owner", cell: (c) => c.row.original.owner === "input" ? <Tag tone="accent">design input</Tag> : <span className="owner"><Link to={`/analyses/${enc(c.row.original.owner)}`} className="num">{c.row.original.owner}</Link> <Chip status={c.row.original.owner_status} small /></span> },
    { id: "tol", header: "Tolerance", enableSorting: false, cell: (c) => <span className="num faint">{c.row.original.tolerance.text}</span> },
    { id: "hist", header: "History", enableSorting: false, cell: (c) => {
      const cnt = changeCount(c.row.original.history);
      return <span className="histcell"><Spark values={(c.row.original.history ?? []).map((h) => h.value)} /><span className="faint num">{cnt || ""}</span></span>;
    } },
    { accessorFn: (p) => p.consumers.length, id: "consumers", header: "Used by", cell: (c) => (
      <span className="consumers">{c.row.original.consumers.map((n) => <Link key={n} to={`/analyses/${enc(n)}`} className={`cons${c.row.original.stale_consumers.includes(n) ? " stale" : ""}`}>{n}</Link>)}
        {c.row.original.requirements.map((r) => <Link key={r} to={`/requirements/${enc(r)}`} className="cons req">{r}</Link>)}</span>) },
    { accessorFn: (p) => p.history[p.history.length - 1]?.time ?? "", id: "last", header: "Last change", cell: (c) => {
      const h = c.row.original.history[c.row.original.history.length - 1];
      return h ? <span className="faint">{date(h.time)}</span> : <span className="faint">–</span>;
    } },
  ], []);
  if (error && !data) return <div className="page"><ErrorBox error={error} /></div>;
  if (!data) return <div className="page"><Skeleton /></div>;
  const inputs = data.filter((p) => p.owner === "input").length;
  return (
    <div className="page">
      {error && <ErrorBox error={`Refresh failed (${error}) — showing cached parameters.`} />}
      <PageHead title="Parameters" sub="The register: every key number with its owner, unit, tolerance and full history."
        right={<Stats items={[{ v: data.length, l: "Parameters" }, { v: inputs, l: "Design inputs", tone: "accent" }, { v: data.length - inputs, l: "Analysis outputs" }, { v: data.reduce((a, p) => a + changeCount(p.history), 0), l: "Changes" }]} />} />
      <div className="toolbar">
        <Seg label="Filter parameters by kind" value={kind} onChange={(v) => setQuery("kind", v === "all" ? null : v)}
          options={[{ v: "all", l: "All", n: data.length }, { v: "input", l: "Design inputs", n: inputs }, { v: "output", l: "Outputs", n: data.length - inputs }]} />
        <SearchBox value={q} onChange={setQ} placeholder="Id, name, owner" />
      </div>
      <div className="card tablewrap">
        <SortTable data={rows} columns={columns} getRowId={(p) => p.id} onRow={(p) => navigate(`/parameters/${enc(p.id)}`)}
          rowClass={(p) => (p.stale_consumers.length ? "flagged" : "")} />
        {rows.length === 0 && <Empty title="No parameter matches" />}
      </div>
    </div>
  );
}

export function ParameterDetail({ id }: { id: string }) {
  const { data, error } = useApi<ParamDetail>(`/parameters/${enc(id)}`);
  if (error && !data) return <div className="page"><PageHead title={id} crumbs={[{ label: "Parameters", to: "/parameters" }]} /><ErrorBox error={error} /></div>;
  if (!data) return <div className="page"><Skeleton /></div>;
  const p = data;
  // The line: every recorded change plus every run that used (input) or produced (output) the value,
  // for the active variant only, so a variant study does not show up as a spike.
  const inVariant = (v: string | null) => !v || v === p.active_variant;
  const runIdSet = new Set(p.runs.map((r) => r.id));
  const isRunSource = (src: string) => runIdSet.has(src) || (p.owner !== "input" && src.startsWith(`${p.owner}-`));
  const raw: HPoint[] = p.history
    .filter((h) => isNum(h.value) && !isRunSource(h.source))
    .map((h) => ({
      t: h.time, v: h.value as number, kind: "change" as const,
      label: h.source === "initial" ? "initial value" : `${h.source}${h.actor ? " · " + h.actor.replace(/^(person|agent):/, "") : ""}${h.note ? " · " + h.note : ""}`,
    }));
  if (p.owner === "input") {
    for (const c of p.consumer_detail) for (const r of c.runs) if (inVariant(r.variant) && isNum(r.used)) raw.push({ t: r.time, v: r.used, kind: "run", label: `used by ${r.run}` });
  } else {
    for (const r of p.runs) if (inVariant(r.variant) && isNum(r.value)) raw.push({ t: r.time, v: r.value, kind: "run", label: `produced by ${r.id}` });
  }
  const points = raw
    .map((pt) => ({ pt, ms: new Date(pt.t).getTime() }))
    .filter((x) => Number.isFinite(x.ms))
    .sort((a, b) => a.ms - b.ms)
    .map((x) => x.pt);
  const markers: HMarker[] = p.issues.map((i) => ({ t: i.time, label: i.name, kind: "issue" }));
  const refs = [];
  if (isNum(p.value) && (p.tolerance.abs || p.tolerance.rel)) {
    const band = Math.max(p.tolerance.abs ?? 0, (p.tolerance.rel ?? 0) * Math.abs(p.value));
    if (Number.isFinite(band)) {
      refs.push({ v: p.value + band, label: "+ tolerance", kind: "tol" as const }, { v: p.value - band, label: "− tolerance", kind: "tol" as const });
    }
  }
  const stale = p.consumer_detail.filter((c) => c.check === "stale").length;
  return (
    <div className="page">
      {error && <ErrorBox error={`Refresh failed (${error}) — showing cached parameter state.`} />}
      <PageHead crumbs={[{ label: "Parameters", to: "/parameters" }]} title={<span className="num">{p.id}</span>}
        sub={p.name || p.description}
        right={<Stats items={[
          { v: <>{fmt(p.value)}<span className="unit"> {p.unit}</span></>, l: "Current value", tone: "accent" },
          { v: changeCount(p.history), l: "Changes" }, { v: p.consumers.length, l: "Consumers" },
          { v: stale, l: "Stale consumers", tone: stale ? "warn" : "ok" },
        ]} />} />
      <div className="detail-grid wide-left">
        <Panel title="Value over time" right={<span className="faint small">step line · hollow dots are changes · filled dots are runs · tags are issues</span>}>
          {points.length ? <HistoryChart points={points} markers={markers} refs={refs} unit={p.unit} height={260} /> : <Empty title="No history yet">{p.owner === "input" ? "No run has used this value yet." : `This output appears after the first run of ${p.owner}.`}</Empty>}
        </Panel>
        <Panel title="Definition">
          <KV rows={[
            ["Owner", p.owner === "input" ? <Tag tone="accent">design input</Tag> : <span><Link to={`/analyses/${enc(p.owner)}`} className="num">{p.owner}</Link> <Chip status={p.owner_status} small /></span>],
            ["Unit", p.unit || "–"],
            ["Tolerance", <span className="num">{p.tolerance.text}</span>],
            ["Changed means", "a consumer whose used value differs by more than the tolerance is stale"],
            ...(Object.keys(p.variant_values ?? {}).length ? [["Variant values", <span className="num">{Object.entries(p.variant_values).map(([k, v]) => `${k}: ${fmt(v)}`).join(" · ")}</span>] as [string, JSX.Element]] : []),
            ["Requirements", p.requirements.length ? <span className="chips">{p.requirements.map((r) => <Link key={r} to={`/requirements/${enc(r)}`} className="cons req">{r}</Link>)}</span> : <span className="faint">–</span>],
          ]} />
          {p.owner === "input" && <SetValue p={p} />}
        </Panel>
      </div>
      <Panel title="Consumers and the value each one used" pad={false}>
        {p.consumer_detail.length === 0 ? <Empty title="No analysis consumes this value" /> : (
          <table className="grid">
            <thead><tr><th>Analysis</th><th>Latest run</th><th className="r">Used</th><th className="r">Now</th><th>Check</th><th>Runs that used it</th></tr></thead>
            <tbody>
              {p.consumer_detail.map((c) => (
                <tr key={c.analysis} className={c.check === "stale" ? "flagged" : ""}>
                  <td><Link to={`/analyses/${enc(c.analysis)}`} className="num strong">{c.analysis}</Link> <Chip status={c.status} small /></td>
                  <td>{c.run ? <Link to={`/runs/${enc(c.run)}`} className="num">{c.run}</Link> : <span className="faint">never run</span>}</td>
                  <td className="r num">{fmt(c.used)}</td>
                  <td className={`r num${c.check === "stale" ? " warn-text strong" : ""}`}>{fmt(c.current)}</td>
                  <td><Chip status={c.check === "ok" ? "ok" : c.check} small label={c.check === "ok" ? "Matches" : undefined} /></td>
                  <td className="used-runs">{c.runs.map((r) => <Link key={r.run} to={`/runs/${enc(r.run)}`} className="ur" title={date(r.time)}><span className="num">{r.run.split("-").pop()}</span><span className="num faint">{fmt(r.used)}</span></Link>)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Panel>
      <div className="detail-grid">
        <Panel title="History" pad={false}>
          <table className="grid">
            <thead><tr><th>When</th><th className="r">Value</th><th>Source</th><th>By</th><th>Note</th></tr></thead>
            <tbody>
              {[...p.history].reverse().map((h, i) => (
                <tr key={`${h.time}:${h.source}:${i}`}>
                  <td className="faint">{date(h.time)}</td>
                  <td className="r num strong">{fmt(h.value)}</td>
                  <td>{h.source.startsWith("D-") ? <Link to={`/decisions/${enc(h.source)}`} className="num">{h.source}</Link> : runIdSet.has(h.source) ? <Link to={`/runs/${enc(h.source)}`} className="num">{h.source}</Link> : <Tag>{h.source}</Tag>}</td>
                  <td className="small">{h.actor?.replace(/^(person|agent):/, "") ?? "–"}</td>
                  <td className="muted small">{h.note}</td>
                </tr>
              ))}
              {p.history.length === 0 && <tr><td colSpan={5} className="faint">No change recorded since the register was written.</td></tr>}
            </tbody>
          </table>
        </Panel>
        <Panel title="At each issue">
          {p.issues.length === 0 ? <Empty title="No issue yet" /> : (
            <div className="issue-track">
              {p.issues.map((i) => <div key={i.name} className="it"><Link to={`/issues/${enc(i.name)}`} className="it-l num">{i.name}</Link><span className="num">{fmt(i.value)} {p.unit}</span><span className="faint">{date(i.time, false)}</span></div>)}
              <div className="it"><span className="it-l">now</span><span className="num strong">{fmt(p.value)} {p.unit}</span><span /></div>
            </div>
          )}
          {p.decisions.length > 0 && (
            <>
              <h3>Decisions</h3>
              {p.decisions.map((d) => <Link key={d.id} to={`/decisions/${enc(d.id)}`} className="sr"><span className="num">{d.id}</span><span>{d.title}</span><Chip status={d.status} small /></Link>)}
            </>
          )}
          {p.runs.length > 0 && (
            <>
              <h3>Produced by runs</h3>
              {p.runs.slice().reverse().slice(0, 6).map((r) => <Link key={r.id} to={`/runs/${enc(r.id)}`} className="sr"><span className="num">{r.id}</span><span className="num">{fmt(r.value)}</span><ActorTag actor={r.actor} compact /></Link>)}
            </>
          )}
        </Panel>
      </div>
    </div>
  );
}

function SetValue({ p }: { p: ParamDetail }) {
  const toast = useToast();
  const acting = useActing();
  const [v, setV] = useState(String(p.value ?? ""));
  const [why, setWhy] = useState("");
  const [busy, setBusy] = useState(false);
  const nonFinite = isNonFiniteLiteral(v);
  const parsed = nonFinite ? v : parseInputValue(v);
  return (
    <div className="setval">
      <h3>Change this design input</h3>
      <p className="faint small">Recorded in its history. For a reviewed change, propose a decision instead.</p>
      <div className="setval-row">
        <input className="input num" value={v} aria-invalid={nonFinite} onChange={(e) => setV(e.target.value)} aria-label="New value" />
        <span className="unit">{p.unit}</span>
        <input className="input" value={why} onChange={(e) => setWhy(e.target.value)} placeholder="Why" aria-label="Reason" />
        <button type="button" className="btn" disabled={busy || nonFinite || !v.trim() || parsed === p.value || !why.trim() || !!acting.problem} onClick={async () => {
          setBusy(true);
          try {
            const updated = await post<ParamDetail>(`/parameters/${enc(p.id)}`, { value: parsed, reason: why });
            const staleCount = updated.stale_consumers?.length ?? 0;
            toast(`${p.id} = ${fmt(parsed)}${staleCount > 0 ? `; ${updated.stale_consumers.join(", ")} now stale` : " (within tolerance)"}`);
            setWhy("");
            changed();
          } catch (e) {
            toast((e as Error).message, true);
          } finally {
            setBusy(false);
          }
        }}>Set</button>
      </div>
      {nonFinite && <span className="err-text small">Enter a finite number (not Infinity or NaN).</span>}
      <Link to={`/decisions/new?set=${enc(p.id)}`} className="small">Propose as a decision instead →</Link>
    </div>
  );
}
