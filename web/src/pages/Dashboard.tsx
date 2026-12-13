// Demo-ready home dashboard:
// 1. One clear readiness status sentence
// 2. Live ripple hero (what goes stale when an input changes, plus interactive preview)
// 3. Prioritised work queue (what to do next)
// 4. Requirement cards with pass/fail, failures, margin bar, and what turns each green
// 5. Interactive evidence chain (requirement -> analysis run -> input files -> issue)
// 6. Balanced Run history & What changed panels (zero vertical gap)
import { useMemo, useState } from "react";
import { useApi } from "../api";
import { Link, enc } from "../router";
import { date, duration, fmt, isNum, plural } from "../format";
import { isSafeInternalHref } from "../graphLogic";
import type { PillarSummary, ReqRow, ReqStatus, Summary } from "../types";
import { ActorTag, Chip, Empty, ErrorBox, Panel, Seg, Skeleton, Tag } from "../components/ui";
import { MarginBar } from "../components/charts";
import { ActionCard, GROUP_TITLE, type ActionCardData } from "../components/Actions";
import { EvidenceChain } from "../components/EvidenceChain";
import { PillarBar, PillarIcon } from "../components/PillarBar";
import { RippleHero } from "../components/Ripple";
import { aLabel, fmtQ, pLabel, REQ_WORD, useLabels, Word } from "../human";

interface Part { text: string; link: string; tone: string }
interface ChangeGroup { kind: string; actor: string; time: string; text: string; note: string; link: string; items: { time: string; text: string; link: string; ref: string }[] }
export interface Home {
  sentence: { ready: boolean; head: string; parts: Part[]; target: string;
    counts: { met: number; not_met: number; out_of_date: number; unknown: number; total: number; decisions: number; thresholds: number; reruns: number } };
  actions: ActionCardData[];
  changes: { since_issue: string | null; since_issue_time?: string; since: ChangeGroup[]; earlier: ChangeGroup[] };
  pillars?: PillarSummary[];
}

function Sentence({ s }: { s: Home["sentence"] }) {
  return (
    <section className={`status-line ${s.ready ? "ready" : "not-ready"}`} aria-live="polite">
      <div className="sl-icon" aria-hidden="true">{s.ready ? "✓" : "!"}</div>
      <p className="sl-text">
        <b>{s.head}</b>{s.parts.length > 0 && ": "}
        {s.parts.map((p, i) => {
          const prefix = i > 0 && (i === s.parts.length - 1 ? " and " : ", ");
          const cls = `sl-part t-${p.tone}`;
          const node = p.link.startsWith("#")
            ? <a href={p.link} className={cls}>{p.text}</a>
            : isSafeInternalHref(p.link)
              ? <Link to={p.link} className={cls}>{p.text}</Link>
              : <span className={cls}>{p.text}</span>;
          return <span key={`${p.link}:${p.text}:${i}`}>{prefix}{node}</span>;
        })}.
      </p>
    </section>
  );
}

const KIND_ICON: Record<string, string> = { param: "Δ", runs: "▶", decision: "§", issue: "◆", evidence: "✓" };

function Changes({ groups, empty }: { groups: ChangeGroup[]; empty: string }) {
  const [open, setOpen] = useState<Record<string, boolean>>({});
  if (groups.length === 0) return <p className="muted">{empty}</p>;
  return (
    <ol className="chg">
      {groups.map((g, i) => {
        const gKey = `${g.kind}:${g.time}:${g.items.map((x) => x.ref).join(",") || g.link}`;
        const linkSafe = isSafeInternalHref(g.link);
        return (
          <li key={`${gKey}:${i}`} className={`chg-i k-${g.kind}`}>
            <span className="chg-ic" aria-hidden="true">{KIND_ICON[g.kind] ?? "•"}</span>
            <div className="chg-b">
              <div className="chg-t">{g.items.length > 1
                ? <button type="button" className="link-btn chg-toggle" aria-expanded={!!open[gKey]} onClick={() => setOpen((o) => ({ ...o, [gKey]: !o[gKey] }))}>{g.text}</button>
                : linkSafe ? <Link to={g.link}>{g.text}</Link> : <span>{g.text}</span>}</div>
              {g.note && <div className="chg-n muted">“{g.note}”</div>}
              {open[gKey] && (
                <ul className="chg-items">
                  {g.items.map((x, idx) => (
                    <li key={`${x.ref}:${idx}`}>
                      {isSafeInternalHref(x.link) ? <Link to={x.link}>{x.text}</Link> : <span>{x.text}</span>}{" "}
                      <span className="faint small num">{x.ref}</span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
            <span className="chg-when faint" title={g.time}>{date(g.time)}</span>
          </li>
        );
      })}
    </ol>
  );
}

function ReqCard({ r, traced, onTrace }: { r: ReqRow; traced: boolean; onTrace: () => void }) {
  const fails = r.failures ?? [];
  const runId = r.chain?.[0]?.run?.id;
  const issues = r.chain?.[0]?.issues ?? [];
  return (
    <article className={`rcard s-${r.status}${traced ? " traced" : ""}`}>
      <div className="rc-top">
        <div className="rc-title">
          <Link to={`/requirements/${enc(r.id)}`} className="plain strong">{r.title}</Link>
          <span className="nm-id num">{r.id}</span>
          {r.provisional && <span className="tag neutral small" title={r.provisional}>assumed</span>}
        </div>
        <Word of="req" status={r.status} small />
      </div>
      <div className="rc-vals">
        <span className="rc-num num">{isNum(r.value) ? fmtQ(r.value, r.unit) : "–"}</span>
        <span className="faint small">
          {r.expression ? `req ${r.op} ${r.threshold_ref ? r.threshold_ref : fmtQ(r.threshold, r.unit)}` : `by ${r.verification}`}
        </span>
      </div>
      {r.expression && isNum(r.value) && isNum(r.threshold)
        ? <MarginBar value={r.value} threshold={r.threshold} band={r.margin?.band ?? 0} op={r.op} status={r.status} />
        : <div className="mbar empty"><div className="mbar-track" /></div>}
      {fails.length > 0 && (
        <ul className="rc-fails">
          {fails.slice(0, 2).map((f, i) => <li key={`${f.label}:${i}`}>{f.text}</li>)}
          {fails.length > 2 && <li className="faint">+{fails.length - 2} more failing checks</li>}
        </ul>
      )}
      {r.what_turns_green && (
        <div className={`rc-green s-${r.status}`}>
          <span className="rc-green-k">{r.status === "pass" ? "Margin:" : "Turns green:"}</span>{" "}
          <span>{r.what_turns_green}</span>
        </div>
      )}
      <div className="rc-foot">
        <span className="faint small num">
          {runId ? <Link to={`/runs/${enc(runId)}`} className="faint">{runId}</Link> : r.verification}
          {issues.length > 0 && <> · <Link to={`/issues/${enc(issues[issues.length - 1])}`} className="ok-text">Issue {issues[issues.length - 1]}</Link></>}
        </span>
        <div className="rc-links">
          <button type="button" className={`btn ghost small${traced ? " on" : ""}`} aria-pressed={traced} onClick={onTrace}>
            {traced ? "Tracing chain" : "Trace chain"}
          </button>
          <Link to={`/requirements/${enc(r.id)}`} className="small">Details →</Link>
        </div>
      </div>
    </article>
  );
}

export function Dashboard() {
  const home = useApi<Home>("/home");
  const sum = useApi<Summary>("/summary");
  const L = useLabels();
  const [earlier, setEarlier] = useState(false);
  const [reqFilter, setReqFilter] = useState<"all" | ReqStatus>("all");
  const [traceId, setTraceId] = useState<string | null>(null);

  const err = home.error ?? sum.error;
  const reqs = useMemo(() => sum.data?.requirements ?? [], [sum.data]);

  const statusCounts = useMemo(() => {
    const counts: Record<ReqStatus, number> = { pass: 0, marginal: 0, fail: 0, stale: 0, unverified: 0 };
    for (const r of reqs) {
      if (r.status in counts) counts[r.status] += 1;
    }
    return counts;
  }, [reqs]);

  const defaultTrace = useMemo(() => {
    const interesting = reqs.find((r) => (r.status === "fail" || r.status === "stale") && (r.chain?.length ?? 0) > 0)
      ?? reqs.find((r) => (r.chain?.length ?? 0) > 0)
      ?? reqs[0];
    return interesting?.id ?? null;
  }, [reqs]);

  const activeReq = useMemo(() => {
    const id = traceId && reqs.some((r) => r.id === traceId) ? traceId : defaultTrace;
    return reqs.find((r) => r.id === id) ?? reqs[0] ?? null;
  }, [reqs, traceId, defaultTrace]);

  const filteredReqs = useMemo(() => {
    const order: Record<string, number> = { fail: 0, stale: 1, marginal: 2, unverified: 3, pass: 4 };
    return reqs
      .filter((r) => reqFilter === "all" || r.status === reqFilter)
      .slice()
      .sort((a, b) => (order[a.status] ?? 9) - (order[b.status] ?? 9));
  }, [reqs, reqFilter]);

  if (home.error && !home.data) return <div className="page"><ErrorBox error={home.error} /></div>;
  if (sum.error && !sum.data) return <div className="page"><ErrorBox error={sum.error} /></div>;
  if (!home.data || !sum.data) return <div className="page"><Skeleton rows={10} /></div>;

  const h = home.data, s = sum.data;
  const knownGroups = ["fail", "rerun", "person", "housekeeping"] as const;
  const extraGroups = Array.from(new Set(h.actions.map((a) => a.group))).filter(
    (g) => !knownGroups.includes(g as (typeof knownGroups)[number]),
  );
  const groups = [...knownGroups, ...extraGroups]
    .map((g) => [g, h.actions.filter((a) => a.group === g)] as const)
    .filter(([, l]) => l.length > 0);

  let n = 0;
  const c = h.sentence.counts;
  const allGreen = groups.length === 0
    && c.not_met === 0
    && c.out_of_date === 0
    && c.unknown === 0
    && (!h.pillars || h.pillars.every((pl) => pl.ok));

  return (
    <div className="page home">
      {err && <ErrorBox error={`Refresh failed (${err}) — showing cached state.`} />}
      <div className="home-head">
        <div>
          <div className="eyebrow">{s.project.name}{s.project.current_issue && <> · last issue <Link to={`/issues/${enc(s.project.current_issue)}`} className="num">{s.project.current_issue}</Link></>} · variant <span className="num">{s.project.active_variant}</span></div>
          <h1 className="home-title">What to do next</h1>
        </div>
        <div className="home-score" title="Requirements met on up-to-date evidence">
          <b className="num">{c.met}</b><span>of <span className="num">{c.total}</span> requirements met</span>
          {c.not_met > 0 && <span className="tag err num">{c.not_met} not met</span>}
          {c.out_of_date > 0 && <span className="tag warn num">{c.out_of_date} stale</span>}
        </div>
      </div>

      <Sentence s={h.sentence} />

      {h.pillars && h.pillars.length > 0 && (
        <section className="pillar-strip" aria-label="Verification pillars">
          <div className="ps-head">
            <span className="ps-k">Release readiness · <span className="num">{h.pillars.filter((x) => x.ok).length}/{h.pillars.length}</span> pillars green</span>
            <Link to="/readiness" className="small strong">Open 4-pillar view →</Link>
          </div>
          <div className="ps-grid" style={{ ["--pillar-cols" as string]: Math.min(Math.max(h.pillars.length, 1), 6) }}>
            {h.pillars.map((pl) => {
              const tone = pl.ok ? (pl.counts.marginal > 0 ? "warn" : "ok") : pl.status === "fail" ? "err" : "warn";
              return (
                <Link key={pl.id} to="/readiness" className={`ps-cell t-${tone}`}>
                  <div className="ps-top">
                    <span className={`pcol-icon t-${tone}`}><PillarIcon id={pl.id} /></span>
                    <span className="ps-label">{pl.label}</span>
                    <span className={`pcol-pill t-${tone} num`}>
                      {pl.ok ? `${pl.counts.pass + pl.counts.marginal}/${pl.counts.total}` : `${pl.blockers} blocked`}
                    </span>
                  </div>
                  <PillarBar counts={pl.counts} />
                </Link>
              );
            })}
          </div>
        </section>
      )}

      <RippleHero r={s.ripple} reqs={s.requirements} graph={s.graph} onDashboard />

      <section className="queue" aria-label="Next actions">
        {allGreen && (
          <div className="act act-ok">
            <div className="act-body">
              <h3 className="act-title">Nothing to do: every requirement is met on up-to-date evidence.</h3>
              <p className="muted">A person can sign off the next issue.</p>
            </div>
            <div className="act-btns"><Link to="/issues/freeze" className="btn primary">Sign off an issue</Link></div>
          </div>
        )}
        {groups.map(([g, list]) => {
          const [gTitle, gDesc] = GROUP_TITLE[g] ?? [g, ""];
          return (
            <div key={g} className="q-group" id={`group-${g}`}>
              <div className="q-head"><h2>{gTitle} <span className="q-n num">{list.length}</span></h2>{gDesc && <span className="faint">{gDesc}</span>}</div>
              {list.map((a) => <ActionCard key={a.id} c={a} n={++n} primaryCta={n === 1} />)}
            </div>
          );
        })}
      </section>

      <Panel title="Requirements — status &amp; what turns each green" right={
        <div className="rc-toolbar">
          <Seg small label="Filter requirements" value={reqFilter} onChange={setReqFilter} options={[
            { v: "all", l: "All", n: reqs.length },
            ...(statusCounts.fail ? [{ v: "fail" as const, l: REQ_WORD.fail[0], n: statusCounts.fail }] : []),
            ...(statusCounts.stale ? [{ v: "stale" as const, l: "Stale", n: statusCounts.stale }] : []),
            ...(statusCounts.marginal ? [{ v: "marginal" as const, l: "Marginal", n: statusCounts.marginal }] : []),
            ...(statusCounts.unverified ? [{ v: "unverified" as const, l: REQ_WORD.unverified[0], n: statusCounts.unverified }] : []),
            { v: "pass" as const, l: REQ_WORD.pass[0], n: statusCounts.pass },
          ]} />
          <Link to="/requirements" className="btn ghost small">All requirements</Link>
        </div>
      }>
        {filteredReqs.length === 0 ? (
          <Empty title="No requirement matches" />
        ) : (
          <div className="rc-grid">
            {filteredReqs.map((r) => (
              <ReqCard
                key={r.id}
                r={r}
                traced={activeReq?.id === r.id}
                onTrace={() => setTraceId((cur) => (cur === r.id ? null : r.id))}
              />
            ))}
          </div>
        )}
      </Panel>

      {activeReq && (
        <Panel title="Evidence chain" right={
          <div className="rc-toolbar">
            <label className="rp-sim">
              <span className="faint small">Requirement:</span>
              <select className="select small" aria-label="Select requirement to trace evidence chain"
                value={activeReq.id} onChange={(e) => setTraceId(e.target.value)}>
                {reqs.map((r) => (
                  <option key={r.id} value={r.id}>{r.id} · {r.title} ({REQ_WORD[r.status]?.[0] ?? r.status})</option>
                ))}
              </select>
            </label>
            <Link to={`/requirements/${enc(activeReq.id)}`} className="btn ghost small">Full requirement</Link>
          </div>
        }>
          <p className="muted small ev-sub">
            Live provenance from <b>requirement</b> → <b>analysis run</b> → <b>input files &amp; values</b> → <b>frozen issue</b>. Click any card above to switch.
          </p>
          <EvidenceChain req={activeReq} chain={activeReq.chain ?? []} evidence={activeReq.evidence ?? []} compact />
        </Panel>
      )}

      <div className="home-cols">
        <Panel title="Run history" className="home-col-panel" right={<Link to="/runs" className="btn ghost small">All {plural(s.counts.runs, "run")}</Link>}>
          {s.latest_runs.length === 0 ? <p className="muted">No runs recorded yet.</p> : (
            <ol className="run-hist">
              {s.latest_runs.map((r) => (
                <li key={r.id} className="rh-item">
                  <div className="rh-head">
                    <Link to={`/runs/${enc(r.id)}`} className="strong plain">{aLabel(L, r.analysis)}</Link>
                    <Link to={`/runs/${enc(r.id)}`} className="nm-id num">{r.id}</Link>
                    {r.variant && r.variant !== "baseline" && <Tag tone="accent">{r.variant}</Tag>}
                    <span className="spacer" />
                    <Chip status={r.status} small />
                  </div>
                  <div className="rh-meta">
                    <ActorTag actor={r.actor} />
                    <span className="faint small">{date(r.time)}</span>
                    {r.duration_s !== null && <span className="faint small num">{duration(r.duration_s)}</span>}
                    {r.issue && <span className="tag neutral small num">{r.issue}</span>}
                  </div>
                  {Object.keys(r.outputs ?? {}).length > 0 && (
                    <div className="rh-outs">
                      {Object.entries(r.outputs).slice(0, 3).map(([k, v]) => (
                        <span key={k} className="rh-out"><span className="faint">{pLabel(L, k)}:</span> <b className="num">{fmtQ(v, L?.params[k]?.unit) || fmt(v)}</b></span>
                      ))}
                    </div>
                  )}
                </li>
              ))}
            </ol>
          )}
        </Panel>
        <Panel title="What changed" className="home-col-panel" right={<span className="faint small">newest first</span>}>
          {h.changes.since_issue && <h3 className="chg-h">Since issue {h.changes.since_issue}{h.changes.since_issue_time && <span className="faint"> ({date(h.changes.since_issue_time)})</span>}</h3>}
          <Changes groups={h.changes.since} empty={h.changes.since_issue ? `Nothing has changed since ${h.changes.since_issue}.` : "Nothing recorded yet."} />
          {h.changes.earlier.length > 0 && (
            <>
              <button type="button" className="link-btn chg-more" onClick={() => setEarlier((x) => !x)}>{earlier ? "Hide" : "Show"} {plural(h.changes.earlier.length, "earlier change")}{h.changes.since_issue ? ` (up to ${h.changes.since_issue})` : ""}</button>
              {earlier && <Changes groups={h.changes.earlier} empty="" />}
            </>
          )}
        </Panel>
      </div>
    </div>
  );
}
