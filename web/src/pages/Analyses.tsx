import { useApi } from "../api";
import { Link, enc } from "../router";
import { date, duration, fmt, plural } from "../format";
import type { AnalysisDetail, AnalysisRow } from "../types";
import { ActorTag, Chip, Empty, ErrorBox, Hash, KV, PageHead, Panel, Skeleton, Stats, Tag } from "../components/ui";
import { fLabel, useLabels } from "../human";
import { RerunButton } from "./Stale";

export function Analyses() {
  const { data, error } = useApi<AnalysisRow[]>("/analyses");
  const L = useLabels();
  if (error && !data) return <div className="page"><ErrorBox error={error} /></div>;
  if (!data) return <div className="page"><Skeleton /></div>;
  const n = (s: string) => data.filter((a) => a.status === s).length;
  return (
    <div className="page">
      {error && <ErrorBox error={`Refresh failed (${error}) — showing cached analyses.`} />}
      <PageHead title="Analyses" sub="Everything that turns inputs into outputs, in dependency order: scripts, solver runs, spreadsheets and manual checks."
        right={<Stats items={[{ v: n("ok"), l: "Current", tone: "ok" }, { v: n("stale") + n("upstream"), l: "Stale", tone: n("stale") + n("upstream") ? "warn" : "" }, { v: n("never_run"), l: "Never run" }, { v: data.reduce((a, x) => a + x.n_runs, 0), l: "Runs" }]} />} />
      <div className="acards">
        {data.map((a, i) => (
          <Link key={a.name} to={`/analyses/${enc(a.name)}`} className={`acard s-${a.status}`}>
            <div className="ac-top">
              <span className="ac-step num">{i + 1}</span>
              <div className="ac-t"><b className="num">{a.name}</b><span className="faint">{a.title}</span></div>
              <Chip status={a.status} />
            </div>
            <div className="ac-flow">
              <div className="ac-io">
                <span className="l">consumes</span>
                <span className="ac-list">
                  {a.consumes.map((x) => (
                    <span key={`p:${x}`} className={`pill${a.stale_inputs.includes(x) ? " stale" : ""}`}>{x}</span>
                  ))}
                  {a.files.map((f) => (
                    <span key={`f:${f}`} className={`pill${a.stale_inputs.includes(f) ? " stale" : ""}`} title={f}>{fLabel(L, f)}</span>
                  ))}
                </span>
              </div>
              <svg className="ac-arrow" width="22" height="14" viewBox="0 0 22 14" aria-hidden="true"><path d="M1 7h18M14 2l5 5-5 5" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" /></svg>
              <div className="ac-io"><span className="l">produces</span><span className="ac-list">{a.produces.map((x) => <span key={x} className="pill out">{x}</span>)}</span></div>
            </div>
            <div className="ac-foot">
              {a.command ? <code className="num">$ {a.command}</code> : <Tag tone="warn">manual</Tag>}
              {a.reader && <Tag tone="accent">{a.reader.adapter} adapter</Tag>}
              <span className="spacer" />
              {a.run ? <><ActorTag actor={a.run.actor} compact /><span className="faint">{a.run.id} · {date(a.run.time)}</span></> : <span className="faint">never run</span>}
            </div>
            {a.causes.length > 0 && <div className="ac-why warn-text">upstream stale: {a.causes.join(", ")}</div>}
            {a.stale_inputs.length > 0 && <div className="ac-why warn-text">changed since its run: {a.stale_inputs.join(", ")}</div>}
          </Link>
        ))}
      </div>
    </div>
  );
}

export function AnalysisDetail({ name }: { name: string }) {
  const { data, error } = useApi<AnalysisDetail>(`/analyses/${enc(name)}`);
  if (error && !data) return <div className="page"><PageHead title={name} crumbs={[{ label: "Analyses", to: "/analyses" }]} /><ErrorBox error={error} /></div>;
  if (!data) return <div className="page"><Skeleton /></div>;
  const a = data;
  const checks = a.checks.filter((c) => c.kind !== "upstream");
  const validTimes = a.runs.map((r) => new Date(r.time).getTime()).filter(Number.isFinite);
  let t0 = 0, t1 = 0;
  if (validTimes.length > 0) {
    t0 = validTimes[0];
    t1 = validTimes[0];
    for (const t of validTimes) {
      if (t < t0) t0 = t;
      if (t > t1) t1 = t;
    }
  }
  return (
    <div className="page">
      {error && <ErrorBox error={`Refresh failed (${error}) — showing cached analysis state.`} />}
      <PageHead crumbs={[{ label: "Analyses", to: "/analyses" }]} title={<span className="num">{a.name}</span>} sub={a.title || a.description}
        right={<Stats items={[{ v: a.n_runs, l: "Runs" }, { v: a.consumes.length + a.files.length, l: "Inputs" }, { v: a.produces.length, l: "Outputs" }, { v: a.requirements.length, l: "Requirements" }]} />}>
        <div className="ph-meta"><Chip status={a.status} />{a.causes.length > 0 && <span className="warn-text">upstream stale: {a.causes.map((c) => <Link key={c} to={`/analyses/${enc(c)}`} className="num"> {c}</Link>)}</span>}</div>
      </PageHead>
      <div className="detail-grid wide-left">
        <Panel title="Declared">
          <div className="cmd">
            <span className="faint small">command</span>
            {a.command ? <code className="num">$ {a.command}</code> : <span>manual analysis: recorded with <code>datum record</code></span>}
            <span className="faint small">cwd <code className="num">{a.cwd}</code></span>
          </div>
          <div className="io-diagram">
            <div className="io-col">
              <span className="l">consumes</span>
              {a.consumes.map((c) => {
                const chk = a.checks.find((x) => x.name === c);
                return <Link key={c} to={`/parameters/${enc(c)}`} className={`io-pill s-${chk?.status ?? "unknown"}`}><span className="num">{c}</span>{chk?.status === "stale" && <span className="num small">{fmt(chk.used)} → {fmt(chk.current)}</span>}</Link>;
              })}
              {a.file_status.map((f) => {
                const chk = a.checks.find((x) => x.name === f.path);
                return <div key={f.path} className={`io-pill file s-${chk?.status ?? "unknown"}`}><span className="num">{f.path}</span><Hash value={f.sha256} n={8} /></div>;
              })}
            </div>
            <div className={`io-core s-${a.status}`}><b className="num">{a.name}</b><span className="faint small">{a.reader ? `${a.reader.adapter} adapter reads ${a.reader.file}` : a.command ? "writes datum.run.json" : "manual"}</span></div>
            <div className="io-col">
              <span className="l">produces</span>
              {a.produces.map((c) => <Link key={c} to={`/parameters/${enc(c)}`} className="io-pill out"><span className="num">{c}</span></Link>)}
              {a.artefacts.map((f) => <div key={f} className="io-pill file"><span className="num">{f}</span></div>)}
            </div>
          </div>
          <div className="updown">
            <span><span className="faint">upstream</span> {a.upstream.length ? a.upstream.map((u) => <Link key={u} to={`/analyses/${enc(u)}`} className="num cons">{u}</Link>) : <span className="faint">none</span>}</span>
            <span><span className="faint">downstream</span> {a.downstream.length ? a.downstream.map((u) => <Link key={u} to={`/analyses/${enc(u)}`} className="num cons">{u}</Link>) : <span className="faint">none</span>}</span>
            <span><span className="faint">requirements</span> {a.requirements.map((r) => <Link key={r} to={`/requirements/${enc(r)}`} className="num cons req">{r}</Link>)}</span>
          </div>
        </Panel>
        <Panel title="Latest outputs" right={a.run && <Link to={`/runs/${enc(a.run.id)}`} className="num small">{a.run.id}</Link>}>
          {a.latest_outputs.length === 0 ? <Empty title="Never run" /> : (
            <div className="outs-grid">
              {a.latest_outputs.map((o) => o.owned ? (
                <Link key={o.name} to={`/parameters/${enc(o.name)}`} className="out-tile">
                  <span className="l num">{o.name}</span>
                  <span className="v num">{fmt(o.value)}<span className="unit"> {o.unit}</span></span>
                </Link>
              ) : (
                <div key={o.name} className="out-tile extra">
                  <span className="l num">{o.name}</span>
                  <span className="v num">{fmt(o.value)}<span className="unit"> {o.unit}</span></span>
                </div>
              ))}
            </div>
          )}
          <div className="rerun-box"><RerunButton analysis={a.name} manual={a.manual} label="Plan re-run" /></div>
        </Panel>
      </div>
      <Panel title="Input checks for the latest run" pad={false}>
        {checks.length === 0 ? <Empty title={a.run ? "No declared inputs" : "Never run"} /> : (
          <table className="grid">
            <thead><tr><th>Input</th><th>Kind</th><th className="r">Used</th><th className="r">Now</th><th>Tolerance</th><th>Check</th></tr></thead>
            <tbody>
              {checks.map((c) => (
                <tr key={`${c.kind}:${c.name}`} className={c.status === "stale" ? "flagged" : ""}>
                  <td className="num strong">{c.kind === "file" ? c.name : <Link to={`/parameters/${enc(c.name)}`}>{c.name}</Link>}</td>
                  <td><Tag>{c.kind}</Tag></td>
                  <td className="r num">{c.kind === "file" ? (typeof c.used === "string" ? <Hash value={c.used} n={8} /> : <span className="faint">–</span>) : fmt(c.used)}</td>
                  <td className={`r num${c.status === "stale" ? " warn-text strong" : ""}`}>{c.kind === "file" ? (typeof c.current === "string" ? <Hash value={c.current} n={8} /> : <span className="faint">–</span>) : fmt(c.current)}</td>
                  <td className="num faint">{c.tolerance || "–"}</td>
                  <td><Chip status={c.status} small label={c.status === "ok" ? "Matches" : undefined} title={c.detail} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Panel>
      <Panel title={`Runs (${a.runs.length})`} right={<span className="faint small">newest first</span>}>
        {a.runs.length === 0 ? <Empty title="No runs yet" /> : (
          <>
            {validTimes.length > 0 && (
              <div className="timeline">
                <div className="tl-axis" />
                {a.runs.map((r) => {
                  const t = new Date(r.time).getTime();
                  if (!Number.isFinite(t)) return null;
                  const x = t1 > t0 ? ((t - t0) / (t1 - t0)) * 100 : 50;
                  return <Link key={r.id} to={`/runs/${enc(r.id)}`} className={`tl-dot s-${r.status}${r.variant && r.variant !== "baseline" ? " variant" : ""}`} style={{ left: `${x}%` }} title={`${r.id} · ${date(r.time)} · ${r.actor.label}`} />;
                })}
                <span className="tl-l left faint">{date(new Date(t0).toISOString(), false)}</span>
                <span className="tl-l right faint">{date(new Date(t1).toISOString(), false)}</span>
              </div>
            )}
            <div className="run-list">
              {a.runs.map((r) => {
                const outs = Object.entries(r.outputs ?? {});
                return (
                  <Link key={r.id} to={`/runs/${enc(r.id)}`} className={`run-row${r.latest ? " latest" : ""}`}>
                    <span className={`rr-dot s-${r.status}`} />
                    <span className="num strong">{r.id}</span>
                    {r.variant && r.variant !== "baseline" && <Tag tone="accent">{r.variant}</Tag>}
                    {r.latest && <Tag tone="ok">latest</Tag>}
                    <span className="rr-outs">
                      {outs.slice(0, 4).map(([k, v]) => <span key={k}><span className="faint">{k}</span> <span className="num">{fmt(v)}</span></span>)}
                      {outs.length > 4 && <span className="faint small">+{outs.length - 4} more</span>}
                    </span>
                    <span className="spacer" />
                    <ActorTag actor={r.actor} compact />
                    <span className="faint num">{duration(r.duration_s)}</span>
                    <span className="faint">{date(r.time)}</span>
                  </Link>
                );
              })}
            </div>
            <p className="faint small">{plural(a.runs.filter((r) => r.status === "superseded").length, "earlier run")} kept for the audit trail.</p>
          </>
        )}
      </Panel>
      {a.reader && (
        <Panel title="Output reader">
          <KV rows={[["Adapter", <Tag tone="accent">{a.reader.adapter}</Tag>], ["File", <code className="num">{a.reader.file}</code>], ["Map", <span className="num">{Object.entries(a.reader.map).map(([k, v]) => `${k} ← ${v}`).join(" · ")}</span>]]} />
        </Panel>
      )}
    </div>
  );
}
