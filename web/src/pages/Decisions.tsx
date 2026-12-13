import { useEffect, useMemo, useState } from "react";
import { ApiError, changed, post, useApi } from "../api";
import { Link, enc, navigate, setQuery, useLocation } from "../router";
import { date, fmt, isNonFiniteLiteral, parseInputValue } from "../format";
import type { DecisionDetail, DecisionSummary, ParamRow, ReqRow, RunSummary, Value } from "../types";
import { ActorTag, Chip, Empty, ErrorBox, HumanOnlyNote, PageHead, Panel, Seg, Skeleton, Stats, Tag, useActing, useToast } from "../components/ui";

export function Decisions() {
  const { data, error } = useApi<DecisionSummary[]>("/decisions");
  const { query } = useLocation();
  const st = (query.get("status") ?? "all") as "all" | "proposed" | "approved" | "rejected";
  if (error && !data) return <div className="page"><ErrorBox error={error} /></div>;
  if (!data) return <div className="page"><Skeleton /></div>;
  const n = (s: string) => data.filter((d) => d.status === s).length;
  const rows = data.filter((d) => st === "all" || d.status === st);
  return (
    <div className="page">
      {error && <ErrorBox error={`Refresh failed (${error}) — showing cached decisions.`} />}
      <PageHead title="Decisions" sub="Every design change with its driving evidence and what it affects. Agents may propose; only a person approves."
        right={<Stats items={[{ v: n("proposed"), l: "Awaiting", tone: n("proposed") ? "warn" : "" }, { v: n("approved"), l: "Approved", tone: "ok" }, { v: n("rejected"), l: "Rejected" }]} />} />
      <div className="toolbar">
        <Seg label="Filter decisions by status" value={st} onChange={(v) => setQuery("status", v === "all" ? null : v)} options={[{ v: "all", l: "All", n: data.length }, { v: "proposed", l: "Awaiting approval", n: n("proposed") }, { v: "approved", l: "Approved", n: n("approved") }, { v: "rejected", l: "Rejected", n: n("rejected") }]} />
        <div className="spacer" />
        <Link to="/decisions/new" className="btn primary">+ Propose a decision</Link>
      </div>
      {rows.length === 0 ? <div className="card"><Empty title="No decisions here" /></div> : (
        <div className="dlist">
          {rows.map((d) => {
            const setEntries = Object.entries(d.set ?? {});
            const affects = d.affects ?? [];
            return (
              <Link key={d.id} to={`/decisions/${enc(d.id)}`} className={`dcard s-${d.status}`}>
                <div className="dc-l">
                  <span className="num faint">{d.id}</span>
                  <Chip status={d.status} />
                </div>
                <div className="dc-b">
                  <b className="dc-t">{d.title}</b>
                  <div className="dc-sets">
                    {setEntries.map(([k, v]) => <span key={k} className="setpill num">{k} → {fmt(v)}</span>)}
                    {affects.filter((a) => !(a in (d.set ?? {}))).map((a) => <span key={a} className="cons">{a}</span>)}
                  </div>
                </div>
                <div className="dc-m">
                  <span><span className="faint small">proposed</span> <ActorTag actor={d.proposed_by} compact /> <span className="faint">{date(d.proposed_at)}</span></span>
                  {d.approved_by && <span><span className="faint small">{d.status}</span> <ActorTag actor={d.approved_by} compact /> <span className="faint">{date(d.approved_at)}</span></span>}
                </div>
              </Link>
            );
          })}
        </div>
      )}
    </div>
  );
}

export function DecisionDetail({ id }: { id: string }) {
  const { data, error } = useApi<DecisionDetail>(`/decisions/${enc(id)}`);
  const toast = useToast();
  const acting = useActing();
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [refusal, setRefusal] = useState<string | null>(null);
  if (error && !data) return <div className="page"><PageHead title={id} crumbs={[{ label: "Decisions", to: "/decisions" }]} /><ErrorBox error={error} /></div>;
  if (!data) return <div className="page"><Skeleton /></div>;
  const d = data;
  const changes = d.changes ?? [];
  const evidenceLinks = d.evidence_links ?? [];
  const affected = d.affected ?? [];
  const impact = d.impact ?? [];
  const affectedReqs = d.affected_requirements ?? [];
  const canHumanAct = acting.human && !acting.problem;

  const act = async (what: "approve" | "reject") => {
    setBusy(true); setRefusal(null);
    try {
      await post(`/decisions/${enc(id)}/${what}`, { note });
      toast(what === "approve" ? `${id} approved${impact.length ? `: ${impact.join(", ")} now stale` : ""}` : `${id} rejected`);
      setNote(""); changed();
    } catch (e) {
      const err = e as ApiError;
      setRefusal(err.message);
      toast(err.humanOnly ? "Refused by the server: human-only action" : err.message, true);
    } finally { setBusy(false); }
  };
  return (
    <div className="page">
      {error && <ErrorBox error={`Refresh failed (${error}) — showing cached decision state.`} />}
      <PageHead crumbs={[{ label: "Decisions", to: "/decisions" }]} title={<><span className="num faint">{d.id}</span> {d.title}</>}
        right={<Chip status={d.status} />}>
        <div className="ph-meta">
          <span>proposed by <ActorTag actor={d.proposed_by} /> {date(d.proposed_at)}</span>
          {d.approved_by && <span>{d.status} by <ActorTag actor={d.approved_by} /> {date(d.approved_at)}</span>}
        </div>
      </PageHead>
      <div className="detail-grid wide-left">
        <div className="stack">
          <Panel title="Change">
            {d.change && <p className="lead">{d.change}</p>}
            {changes.length > 0 && (
              <div className="changes">
                {changes.map((c) => (
                  <div key={c.param} className="change">
                    <Link to={`/parameters/${enc(c.param)}`} className="num strong">{c.param}</Link>
                    <div className="ch-vals">
                      <span className="num old">{fmt(c.from)}</span>
                      <svg width="26" height="12" viewBox="0 0 26 12" aria-hidden="true"><path d="M1 6h22M18 1.5l4.5 4.5-4.5 4.5" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" /></svg>
                      <span className="num new">{fmt(c.to)} <span className="unit">{c.unit}</span></span>
                    </div>
                    <span className="faint small">{d.status === "approved" ? "applied on approval" : d.status === "rejected" ? "not applied" : "applied when a person approves"}</span>
                  </div>
                ))}
              </div>
            )}
            {d.rationale && <><h3>Why</h3><p>{d.rationale}</p></>}
            {d.resolution_note && <><h3>Resolution note</h3><p className="muted">{d.resolution_note}</p></>}
          </Panel>
          <Panel title="Driving evidence">
            {evidenceLinks.length === 0 ? <Empty title="No evidence linked" /> : (
              <div className="refs">
                {evidenceLinks.map((e, i) => <RefCard key={`${e.kind}:${e.ref}:${i}`} r={e} />)}
              </div>
            )}
          </Panel>
        </div>
        <div className="stack">
          <Panel title="Affected">
            <div className="refs">{affected.map((e, i) => <RefCard key={`${e.kind}:${e.ref}:${i}`} r={e} />)}</div>
            {impact.length > 0 && (
              <div className="impact">
                <span className="faint small">{d.status === "approved" ? "Made stale by this change" : "Will become stale on approval"}</span>
                <div className="impact-flow">{impact.map((a, i) => <span key={a}>{i > 0 && <span className="faint"> → </span>}<Link to={`/analyses/${enc(a)}`} className="num cons stale">{a}</Link></span>)}</div>
              </div>
            )}
            {affectedReqs.length > 0 && (
              <div className="impact">
                <span className="faint small">Requirements impacted</span>
                <div className="impact-flow">{affectedReqs.map((rid) => <Link key={rid} to={`/requirements/${enc(rid)}`} className="num cons">{rid}</Link>)}</div>
              </div>
            )}
          </Panel>
          {d.status === "proposed" ? (
            <Panel title="Approve or reject" className="approve-panel">
              <HumanOnlyNote action="Approving a decision" />
              <label className="field"><span>Note</span><textarea className="input" rows={3} value={note} onChange={(e) => setNote(e.target.value)} placeholder="Why you approve or reject" /></label>
              {refusal && <div className="banner err small" role="alert"><b>Refused.</b> {refusal}</div>}
              <div className="form-actions">
                <button type="button" className="btn" disabled={busy || !canHumanAct} onClick={() => act("reject")}
                  title={!canHumanAct ? "Only a person with a valid name can reject" : undefined}>Reject</button>
                <button type="button" className={`btn primary${!canHumanAct ? " looks-off" : ""}`} disabled={busy || !canHumanAct} onClick={() => act("approve")}
                  title={!canHumanAct ? "Agents cannot approve: the server will refuse" : undefined}>
                  Approve{changes.length ? " and apply" : ""}
                </button>
              </div>
            </Panel>
          ) : (
            <Panel title="Outcome">
              <div className={`outcome s-${d.status}`}>
                <Chip status={d.status} />
                {d.approved_by ? <span>by <ActorTag actor={d.approved_by} /> on {date(d.approved_at)}</span> : <span className="faint small">no approver recorded</span>}
              </div>
              {d.status === "approved" && impact.length > 0 && (
                <div className="form-actions" style={{ marginTop: 12 }}>
                  <Link to="/stale" className="btn primary small">View Needs re-run →</Link>
                  <Link to="/readiness" className="btn small">Release readiness</Link>
                </div>
              )}
            </Panel>
          )}
        </div>
      </div>
    </div>
  );
}

function RefCard({ r }: { r: DecisionDetail["evidence_links"][number] }) {
  const inner = (
    <>
      <Tag>{r.kind}</Tag>
      <span className="num strong">{r.ref}</span>
      <span className="ref-l muted">{r.label}</span>
      {r.status && <Chip status={r.status} small />}
    </>
  );
  return r.link ? <Link to={r.link} className="refcard">{inner}</Link> : <div className="refcard">{inner}</div>;
}

export function NewDecision() {
  const { query } = useLocation();
  const params = useApi<ParamRow[]>("/parameters");
  const reqs = useApi<ReqRow[]>("/requirements");
  const runs = useApi<RunSummary[]>("/runs");
  const toast = useToast();
  const acting = useActing();
  const pre = query.get("set");
  const [title, setTitle] = useState("");
  const [change, setChange] = useState("");
  const [why, setWhy] = useState("");
  const [sets, setSets] = useState<{ param: string; value: string }[]>(pre ? [{ param: pre, value: "" }] : []);
  const [evidence, setEvidence] = useState<string[]>(() => (query.get("evidence") ?? "").split(",").filter(Boolean));
  const [busy, setBusy] = useState(false);

  const inputs = useMemo(() => (params.data ?? []).filter((p) => p.owner === "input"), [params.data]);
  const validInputIds = useMemo(() => new Set(inputs.map((p) => p.id)), [inputs]);

  // Filter any non-input ?set= prefill once parameter metadata has loaded.
  useEffect(() => {
    if (!params.data) return;
    setSets((prev) => prev.filter((s) => !s.param || validInputIds.has(s.param)));
  }, [params.data, validInputIds]);

  const evOptions = useMemo(() => [
    ...(reqs.data ?? []).map((r) => ({ v: r.id, l: `${r.id} · ${r.title}` })),
    ...(runs.data ?? []).filter((r) => r.latest).map((r) => ({ v: r.id, l: `${r.id} · latest ${r.analysis}` })),
  ], [reqs.data, runs.data]);

  const hasNonFinite = sets.some((s) => isNonFiniteLiteral(s.value));
  const hasIncompleteRow = sets.some((s) => (s.param && !s.value.trim()) || (!s.param && Boolean(s.value.trim())));
  const chosenParams = new Set(sets.map((s) => s.param).filter(Boolean));

  const setObj: Record<string, Value> = {};
  for (const s of sets) {
    if (s.param && validInputIds.has(s.param) && s.value.trim() !== "" && !isNonFiniteLiteral(s.value)) {
      setObj[s.param] = parseInputValue(s.value);
    }
  }

  return (
    <div className="page narrow">
      <PageHead crumbs={[{ label: "Decisions", to: "/decisions" }]} title="Propose a decision"
        sub={`Recorded as proposed by ${acting.label}. Nothing changes until a person approves it.`} />
      <Panel>
        <div className="form">
          <label className="field"><span>Title</span><input className="input" value={title} onChange={(e) => setTitle(e.target.value)} placeholder="e.g. Battery 3.0 -> 3.3 kg to restore endurance margin" /></label>
          <label className="field"><span>Change</span><input className="input" value={change} onChange={(e) => setChange(e.target.value)} placeholder="What changes, in one line" /></label>
          <label className="field"><span>Why</span><textarea className="input" rows={3} value={why} onChange={(e) => setWhy(e.target.value)} placeholder="The finding that drives it" /></label>
          <div className="field">
            <span>Parameter values applied on approval</span>
            {sets.map((s, i) => {
              const p = inputs.find((x) => x.id === s.param);
              const badNum = isNonFiniteLiteral(s.value);
              return (
                <div key={i} className="set-row">
                  <select className="select" aria-label={`Parameter row ${i + 1}`} value={s.param} onChange={(e) => setSets(sets.map((x, j) => (j === i ? { ...x, param: e.target.value } : x)))}>
                    <option value="">choose a design input</option>
                    {inputs.map((p2) => (
                      <option key={p2.id} value={p2.id} disabled={p2.id !== s.param && chosenParams.has(p2.id)}>{p2.id}</option>
                    ))}
                  </select>
                  <span className="faint num">{p ? `now ${fmt(p.value)} ${p.unit}` : ""}</span>
                  <input className="input num" value={s.value} aria-invalid={badNum} aria-label={`New value for ${s.param || `row ${i + 1}`}`} placeholder="new value" onChange={(e) => setSets(sets.map((x, j) => (j === i ? { ...x, value: e.target.value } : x)))} />
                  <button type="button" className="btn ghost small" onClick={() => setSets(sets.filter((_, j) => j !== i))} aria-label="Remove">×</button>
                </div>
              );
            })}
            {hasNonFinite && <span className="err-text small">Enter finite numbers (not Infinity or NaN).</span>}
            {hasIncompleteRow && <span className="faint small">Complete or remove half-filled parameter rows before proposing.</span>}
            <button type="button" className="btn small" disabled={inputs.length > 0 && chosenParams.size >= inputs.length} onClick={() => setSets([...sets, { param: "", value: "" }])}>+ Add a value</button>
          </div>
          <div className="field">
            <span>Driving evidence</span>
            <div className="chips">
              {evOptions.map((o) => (
                <button type="button" key={o.v} className={`chip toggle ${evidence.includes(o.v) ? "accent" : "neutral"}`}
                  aria-pressed={evidence.includes(o.v)}
                  onClick={() => setEvidence(evidence.includes(o.v) ? evidence.filter((x) => x !== o.v) : [...evidence, o.v])}>{o.l}</button>
              ))}
            </div>
          </div>
          <div className="form-actions">
            <button type="button" className="btn" onClick={() => navigate("/decisions")}>Cancel</button>
            <button type="button" className="btn primary" disabled={busy || !title.trim() || hasNonFinite || hasIncompleteRow || !!acting.problem} onClick={async () => {
              setBusy(true);
              try {
                const d = await post<DecisionDetail>("/decisions", { title, change, rationale: why, evidence, set: setObj });
                toast(`Proposed ${d.id}`); changed(); navigate(`/decisions/${enc(d.id)}`);
              } catch (e) { toast((e as Error).message, true); } finally { setBusy(false); }
            }}>Propose</button>
          </div>
        </div>
      </Panel>
    </div>
  );
}
