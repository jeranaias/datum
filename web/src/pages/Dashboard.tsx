import { useApi } from "../api";
import { Link, enc } from "../router";
import { ago, date, fmt, plural } from "../format";
import type { Summary } from "../types";
import { ActorTag, Chip, Empty, ErrorBox, PageHead, Panel, Skeleton, Stats, Tag } from "../components/ui";
import { Donut, MarginBar, StackBar } from "../components/charts";
import { DepGraph } from "../components/Graph";

const FEED_ICON: Record<string, string> = { param: "Δ", run: "▶", decision: "§", issue: "◆", evidence: "✓" };

export function Dashboard() {
  const { data, error } = useApi<Summary>("/summary");
  if (error && !data) return <div className="page"><ErrorBox error={error} /></div>;
  if (!data) return <div className="page"><Skeleton rows={10} /></div>;
  const { project, counts } = data;
  const rc = counts.requirements, ac = counts.analyses;
  const staleN = ac.stale + ac.upstream;
  const newest = data.feed[0] ? new Date(data.feed[0].time).getTime() : Date.now();
  return (
    <div className="page glow">
      <PageHead title={project.name} sub={project.description}
        right={<Stats items={[
          { v: staleN, l: "Stale", tone: staleN ? "warn" : "ok", to: "/stale", title: "Analyses whose evidence is out of date" },
          { v: rc.fail, l: "Fail", tone: rc.fail ? "err" : "", to: "/requirements?status=fail" },
          { v: rc.marginal, l: "Marginal", tone: rc.marginal ? "warn" : "", to: "/requirements?status=marginal" },
          { v: rc.pass, l: "Pass", tone: "ok", to: "/requirements?status=pass" },
          { v: rc.unverified, l: "Unverified", tone: rc.unverified ? "neutral" : "", to: "/requirements?status=unverified", title: `${rc.unverified} unverified, ${rc.stale} with stale evidence` },
        ]} />}>
        <div className="ph-meta">
          <span className="meta-i">Current issue <b className="num">{project.current_issue ?? "none"}</b></span>
          <span className="meta-i">Variant <b>{project.active_variant}</b></span>
          <span className="meta-i">{plural(counts.parameters, "parameter")} · {plural(ac.total, "analysis", "analyses")} · {plural(counts.runs, "run")}</span>
        </div>
      </PageHead>

      {data.stale.length > 0 && (
        <div className="callout warn">
          <div className="callout-ic">!</div>
          <div className="callout-b">
            <b>{plural(data.stale.length, "analysis", "analyses")} out of date.</b>{" "}
            {data.stale.map((s, i) => (
              <span key={s.name}>{i > 0 && "; "}<Link to={`/analyses/${enc(s.name)}`} className="num">{s.name}</Link>{" "}
                <span className="muted">{s.status === "upstream" ? `upstream of ${s.causes.join(", ")}` : s.why.join(", ") || s.status.replace("_", " ")}</span></span>
            ))}
          </div>
          <Link to="/stale" className="btn warn">Review re-run plan</Link>
        </div>
      )}

      <div className="dash-grid">
        <Panel title="Requirements" className="span2" right={<Link to="/requirements" className="btn ghost small">All requirements</Link>}>
          <div className="req-health">
            <Donut size={140} parts={[
              { n: rc.pass, tone: "ok", label: "pass" }, { n: rc.marginal, tone: "warn", label: "marginal" },
              { n: rc.fail, tone: "err", label: "fail" }, { n: rc.stale, tone: "warn2", label: "stale" },
              { n: rc.unverified, tone: "neutral", label: "unverified" },
            ]} center={<><b className="num">{rc.pass}/{data.requirements.length}</b><span>passing</span></>} />
            <div className="req-mini">
              {data.requirements.map((r) => (
                <Link key={r.id} to={`/requirements/${enc(r.id)}`} className="rm-row">
                  <span className="rm-id num">{r.id}</span>
                  <span className="rm-t">{r.title}</span>
                  <MarginBar value={r.value} threshold={r.threshold} band={r.margin.band} op={r.op} status={r.status} />
                  <span className="rm-v num">{r.value !== null ? fmt(r.value) : "–"}<span className="unit"> {r.unit}</span></span>
                  <Chip status={r.status} small />
                </Link>
              ))}
            </div>
          </div>
        </Panel>

        <Panel title="Analyses" right={<Link to="/analyses" className="btn ghost small">Open</Link>}>
          <StackBar parts={[
            { n: ac.ok, tone: "ok", label: "current" }, { n: ac.stale, tone: "warn", label: "stale" },
            { n: ac.upstream, tone: "warn2", label: "upstream stale" }, { n: ac.never_run, tone: "neutral", label: "never run" },
          ]} />
          <div className="legend">
            <span><i className="ok" />{ac.ok} current</span><span><i className="warn" />{ac.stale} stale</span>
            <span><i className="warn2" />{ac.upstream} upstream</span><span><i className="neutral" />{ac.never_run} never run</span>
          </div>
          <div className="mini-graph" title="Open the graph">
            <Link to="/graph" className="mg-link" aria-label="Open the dependency graph" />
            <DepGraph graph={data.graph} compact />
          </div>
        </Panel>

        <Panel title="What changed" className="span2 feed-panel" pad={false}
          right={<span className="faint">newest first</span>}>
          <ol className="feed">
            {data.feed.map((f, i) => (
              <li key={i} className={`fi k-${f.kind}`}>
                <span className="fi-ic" aria-hidden="true">{FEED_ICON[f.kind] ?? "•"}</span>
                <div className="fi-b">
                  <Link to={f.link} className="fi-t">{f.title}</Link>
                  {f.detail && <div className="fi-d muted">{f.detail}</div>}
                </div>
                <div className="fi-m">
                  <span className="faint" title={date(f.time)}>{ago(f.time, newest + 3600e3)}</span>
                  {f.actor && <span className="fi-a">{f.actor.replace(/^(person|agent):/, "")}{f.actor.startsWith("agent") && <Tag tone="accent">agent</Tag>}</span>}
                </div>
              </li>
            ))}
          </ol>
        </Panel>

        <div className="stack">
          <Panel title="Pending decisions" right={<Link to="/decisions" className="btn ghost small">Decisions</Link>}>
            {data.pending_decisions.length === 0 ? <Empty title="Nothing waiting" icon="ok">Every proposal has been decided.</Empty> : (
              <div className="pd-list">
                {data.pending_decisions.map((d) => (
                  <Link key={d.id} to={`/decisions/${enc(d.id)}`} className="pd">
                    <div className="pd-top"><span className="num faint">{d.id}</span><Chip status="proposed" small /></div>
                    <div className="pd-t">{d.title}</div>
                    <div className="pd-m"><ActorTag actor={d.proposed_by} compact /><span className="faint">{date(d.proposed_at)}</span></div>
                  </Link>
                ))}
              </div>
            )}
          </Panel>
          <Panel title="Issues" right={<Link to="/issues" className="btn ghost small">Issues</Link>}>
            {data.issues.length === 0 ? <Empty title="No issue frozen yet" /> : (
              <div className="issue-strip">
                {data.issues.map((i) => (
                  <Link key={i.name} to={`/issues/${enc(i.name)}`} className="is-card">
                    <span className="is-n num">{i.name}</span>
                    <span className="faint">{date(i.time, false)}</span>
                    <span className="is-c">{Object.entries(i.counts).map(([k, v]) => <Chip key={k} status={k} label={`${v}`} small title={`${v} ${k}`} />)}</span>
                    {i.waiver && <Tag tone="warn">waived</Tag>}
                  </Link>
                ))}
              </div>
            )}
          </Panel>
        </div>

        <Panel title="Latest runs" className="span3" pad={false} right={<Link to="/runs" className="btn ghost small">All runs</Link>}>
          <div className="tablewrap">
            <table className="grid">
              <thead><tr><th>Run</th><th>Analysis</th><th>By</th><th>When</th><th>Outputs</th><th>Status</th></tr></thead>
              <tbody>
                {data.latest_runs.map((r) => (
                  <tr key={r.id} className="clickable">
                    <td><Link to={`/runs/${enc(r.id)}`} className="num strong">{r.id}</Link></td>
                    <td><Link to={`/analyses/${enc(r.analysis)}`}>{r.analysis}</Link>{r.variant && r.variant !== project.variants[0] && <Tag tone="accent">{r.variant}</Tag>}</td>
                    <td><ActorTag actor={r.actor} /></td>
                    <td className="faint">{date(r.time)}</td>
                    <td className="outs">{Object.entries(r.outputs).slice(0, 3).map(([k, v]) => <span key={k} className="kvp"><span className="faint">{k}</span> <span className="num">{fmt(v)}</span></span>)}</td>
                    <td><Chip status={r.status} small /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>
      </div>
    </div>
  );
}
