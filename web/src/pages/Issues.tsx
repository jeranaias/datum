import { useEffect, useMemo, useState } from "react";
import { ApiError, DEMO_MODE, changed, get, packHref, post, useApi } from "../api";
import { isAbortError } from "../fetchState";
import { Link, enc, navigate } from "../router";
import { date, fmt, plural } from "../format";
import { blockerKey, issueMode, nextIssueName, partitionFreezeBlockers } from "../graphLogic";
import type { IssueDetail, IssueSummary, Precheck, Summary } from "../types";
import { ActorTag, Chip, Empty, ErrorBox, Hash, HumanOnlyNote, KV, PageHead, Panel, Seg, Skeleton, Stats, Tag, useActing, useToast } from "../components/ui";
import { PillarIcon } from "../components/PillarBar";

function issueModeBadge(i: IssueSummary) {
  const mode = issueMode(i);
  if (mode === "imported") return <Tag tone="neutral">Imported (historical mirror)</Tag>;
  if (mode === "waived") return <Tag tone="warn">{i.waiver_id ? `Waived (${i.waiver_id})` : "Waived"}</Tag>;
  return <Tag tone="ok">Issued (gated)</Tag>;
}

export function Issues() {
  const { data, error } = useApi<IssueSummary[]>("/issues");
  if (error && !data) return <div className="page"><ErrorBox error={error} /></div>;
  if (!data) return <div className="page"><Skeleton /></div>;
  const waivedCount = data.filter((i) => issueMode(i) === "waived").length;
  return (
    <div className="page">
      {error && <ErrorBox error={`Refresh failed (${error}) — showing cached issues.`} />}
      <PageHead title="Issues" sub="Frozen configurations: every parameter, the run behind each analysis and every input file, hashed. Issues are immutable."
        right={<div className="head-actions"><Stats items={[{ v: data.length, l: "Issues" }, { v: waivedCount, l: "Waived", tone: waivedCount > 0 ? "warn" : "" }]} /><Link to="/issues/freeze" className="btn primary">Freeze an issue</Link></div>} />
      {data.length === 0 ? <div className="card"><Empty title="No issue frozen yet">Freeze one when everything is current and passing.</Empty></div> : (
        <div className="issue-line">
          {data.map((i) => {
            const mode = issueMode(i);
            return (
              <Link key={i.name} to={`/issues/${enc(i.name)}`} className={`icard${mode === "waived" ? " waived" : ""}`}>
                <div className="ic-badge num">{i.name}</div>
                <div className="ic-b">
                  <div className="ic-top"><b>Issue {i.name}</b><Tag tone="accent">{i.variant}</Tag>{issueModeBadge(i)}{i.parent && <span className="faint small">after {i.parent}</span>}</div>
                  <div className="ic-m"><ActorTag actor={i.actor} compact /><span className="faint">{date(i.time)}</span><span className="faint">{plural(i.n_runs, "run")} · {plural(i.n_files, "file")}</span></div>
                  <div className="ic-c">{Object.entries(i.counts ?? {}).map(([k, v]) => <Chip key={k} status={k} label={`${v} ${k}`} small />)}</div>
                  {i.waiver && <div className="ic-w warn-text">Waiver{i.waiver_id ? ` ${i.waiver_id}` : ""}: {i.waiver}</div>}
                </div>
                <div className="ic-hash"><span className="faint small">manifest</span><span className="num">{i.manifest.slice(0, 12)}</span></div>
              </Link>
            );
          })}
        </div>
      )}
    </div>
  );
}

export function IssueDetail({ name }: { name: string }) {
  const { data, error } = useApi<IssueDetail>(`/issues/${enc(name)}`);
  const [pf, setPf] = useState<"changed" | "all">("changed");
  if (error && !data) return <div className="page"><PageHead title={name} crumbs={[{ label: "Issues", to: "/issues" }]} /><ErrorBox error={error} /></div>;
  if (!data) return <div className="page"><Skeleton /></div>;
  const i = data;
  const changedParams = i.parameters.filter((p) => p.changed);
  const params = pf === "changed" && i.parent ? changedParams : i.parameters;
  const wr = i.waiver_record ?? null;
  const isImported = issueMode(i) === "imported";
  const gateEntries = Object.entries(i.gate_summary ?? {});

  return (
    <div className="page">
      {error && <ErrorBox error={`Refresh failed (${error}) — showing cached issue state.`} />}
      <PageHead crumbs={[{ label: "Issues", to: "/issues" }]} title={<>Issue <span className="num">{i.name}</span> {issueModeBadge(i)}</>}
        sub={<>{isImported ? "Imported" : "Frozen"} by <ActorTag actor={i.actor} /> on {date(i.time)} · variant <b>{i.variant}</b>{i.parent && <> · after <Link to={`/issues/${enc(i.parent)}`} className="num">{i.parent}</Link></>}</>}
        right={<Stats items={[{ v: i.requirements.filter((r) => r.status === "pass").length + "/" + i.requirements.length, l: "Reqs pass", tone: "ok" }, { v: i.n_runs, l: "Runs" }, { v: i.n_files, l: "Files" }, { v: changedParams.length, l: i.parent ? `Changed vs ${i.parent}` : "Parameters", tone: "accent" }]} />}>
        <div className="ph-meta">
          <a className="btn primary" href={packHref(i.name)} target="_blank" rel="noopener">
            <svg width="13" height="13" viewBox="0 0 13 13" aria-hidden="true"><path d="M3 1.5h4.5L10 4v7.5H3zM7.5 1.5V4H10M4.8 7h3.4M4.8 9h3.4" fill="none" stroke="currentColor" strokeWidth="1.2" strokeLinejoin="round" /></svg>
            Evidence pack
          </a>
          <a className="btn" href={packHref(i.name, true)} download={DEMO_MODE ? `datum-pack-${i.name}.html` : undefined}>Download HTML</a>
          <span className="faint small">Self-contained document: cover, 4-pillar readiness matrix, every requirement with its evidence chain, audited waivers, decisions and appendices.</span>
        </div>
      </PageHead>

      {isImported && i.imported && (
        <div className="callout info">
          <div className="callout-ic">i</div>
          <div className="callout-b">
            <b>Imported record (not Datum-gated):</b> mirrors external release <code className="num">{i.imported.record}</code>.
            {i.imported.note && <> {i.imported.note}</>}
          </div>
        </div>
      )}

      {wr ? (
        <Panel title={`Audited waiver ${wr.id}`} right={<Hash value={wr.sha256} n={16} />} className="waiver-panel">
          <KV rows={[
            ["Reason", <b>{wr.reason}</b>],
            ["Signed by", <><ActorTag actor={wr.actor} /> · {date(wr.time)}</>],
            ...(wr.scope ? [["Scope", wr.scope] as [string, string]] : []),
            ...(wr.mitigation ? [["Mitigation", wr.mitigation] as [string, string]] : []),
            ...(wr.expires ? [["Expires", <span className="num">{wr.expires}</span>] as [string, JSX.Element]] : []),
            ["Waiver sha256", <Hash value={wr.sha256} n={24} />],
          ]} />
          {(wr.blockers?.length ?? 0) > 0 && (
            <table className="grid waiver-tbl">
              <thead><tr><th>Blocker</th><th>Kind</th><th>Pillar</th><th>Status</th><th className="r">Value</th><th className="r">Threshold</th><th>Detail</th></tr></thead>
              <tbody>
                {wr.blockers.map((b) => (
                  <tr key={`${b.kind}-${b.id}`}>
                    <td className="num strong">{b.id}</td>
                    <td>{b.kind}</td>
                    <td>{b.domain}</td>
                    <td><Chip status={b.status} small /></td>
                    <td className="r num">{fmt(b.value)}</td>
                    <td className="r num">{fmt(b.threshold)}</td>
                    <td className="small muted">{b.detail}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Panel>
      ) : i.waiver ? (
        <div className="callout warn">
          <div className="callout-ic">!</div>
          <div className="callout-b"><b>Issued with a waiver:</b> {i.waiver}<div className="muted small">{i.stale.length > 0 && <>stale at freeze: {i.stale.join(", ")}. </>}{i.failing.length > 0 && <>failing: {i.failing.join(", ")}.</>}</div></div>
        </div>
      ) : null}

      {gateEntries.length > 0 && (
        <div className="gate-summary-bar" style={{ ["--pillar-cols" as string]: Math.min(Math.max(gateEntries.length, 1), 6) }}>
          {gateEntries.map(([dom, c]) => {
            const valid =
              c &&
              typeof c.pass === "number" &&
              typeof c.fail === "number" &&
              typeof c.stale === "number" &&
              typeof c.unverified === "number";
            if (!valid) {
              return (
                <div key={dom} className="gs-item t-err">
                  <span className="pcol-icon t-err"><PillarIcon id={dom} /></span>
                  <span className="strong">{dom}</span>
                  <span className="num small err-text">gate counts unavailable</span>
                </div>
              );
            }
            const fail = c.fail;
            const stale = c.stale + c.unverified;
            const tone = fail > 0 ? "err" : stale > 0 ? "warn" : "ok";
            return (
              <div key={dom} className={`gs-item t-${tone}`}>
                <span className={`pcol-icon t-${tone}`}><PillarIcon id={dom} /></span>
                <span className="strong">{dom}</span>
                <span className="num small faint">{c.pass} pass · {fail} fail · {stale} stale/unv</span>
              </div>
            );
          })}
        </div>
      )}

      <div className="detail-grid wide-left">
        <Panel title="Requirements at freeze" pad={false}>
          <table className="grid">
            <thead><tr><th>Id</th><th>Requirement</th><th>Criterion</th><th>Status at freeze</th></tr></thead>
            <tbody>{i.requirements.map((r) => (
              <tr key={r.id}><td><Link to={`/requirements/${enc(r.id)}`} className="num strong">{r.id}</Link></td><td>{r.title}</td><td className="num faint">{r.describe}</td><td><Chip status={r.status} small /></td></tr>
            ))}</tbody>
          </table>
        </Panel>
        <Panel title="Manifest">
          <KV rows={[
            ["Manifest sha256", <Hash value={i.manifest} n={20} />],
            ["Release type", issueModeBadge(i)],
            ["Variant", i.variant], ["Parent", i.parent ?? "–"], [isImported ? "Imported by" : "Frozen by", <ActorTag actor={i.actor} />], ["Time", date(i.time)],
            ["Waiver", wr ? <span className="num">{wr.id} — {wr.reason}</span> : (i.waiver ?? <span className="faint">none</span>)],
          ]} />
          <p className="faint small">The manifest hash covers every parameter value, run id, run-file hash, file hash, audited waiver record and requirement status.</p>
        </Panel>
      </div>
      <Panel title="Parameters" pad={false} right={i.parent ? <Seg small label="Filter issue parameters" value={pf} onChange={setPf} options={[{ v: "changed", l: `Changed vs ${i.parent}`, n: changedParams.length }, { v: "all", l: "All", n: i.parameters.length }]} /> : null}>
        <table className="grid">
          <thead><tr><th>Parameter</th><th>Owner</th>{i.parent && <th className="r">{i.parent}</th>}<th className="r">{i.name}</th></tr></thead>
          <tbody>{params.map((p) => (
            <tr key={p.id} className={p.changed ? "changed" : ""}>
              <td><Link to={`/parameters/${enc(p.id)}`} className="num strong">{p.id}</Link></td>
              <td>{p.owner === "input" ? <Tag tone="accent">input</Tag> : <span className="num faint">{p.owner}</span>}</td>
              {i.parent && <td className="r num faint">{fmt(p.parent)}</td>}
              <td className="r num">{p.changed ? <span className="diff-new">{fmt(p.value)}</span> : fmt(p.value)} <span className="unit">{p.unit}</span></td>
            </tr>
          ))}
          {params.length === 0 && <tr><td colSpan={4} className="faint">No parameter changed.</td></tr>}</tbody>
        </table>
      </Panel>
      <div className="detail-grid">
        <Panel title="Runs frozen" pad={false}>
          <table className="grid"><thead><tr><th>Analysis</th><th>Run</th><th>Run-file sha256</th></tr></thead>
            <tbody>{i.runs.map((r) => <tr key={r.run}><td><Link to={`/analyses/${enc(r.analysis)}`}>{r.analysis}</Link></td><td><Link to={`/runs/${enc(r.run)}`} className="num strong">{r.run}</Link></td><td><Hash value={r.sha256} n={16} /></td></tr>)}</tbody>
          </table>
        </Panel>
        <Panel title="Files and artefacts" pad={false}>
          <table className="grid"><thead><tr><th>File</th><th>Role</th><th>sha256</th></tr></thead>
            <tbody>
              {i.files.map((f) => <tr key={f.path}><td className="num">{f.path}</td><td><Tag>input</Tag></td><td><Hash value={f.sha256} n={16} /></td></tr>)}
              {i.artefacts.map((a) => <tr key={a.path}><td className="num">{a.path}</td><td><Tag tone="accent">artefact</Tag> {a.produced_by && <Link to={`/runs/${enc(a.produced_by)}`} className="num small">{a.produced_by}</Link>}</td><td><Hash value={a.sha256} n={16} /></td></tr>)}
            </tbody>
          </table>
        </Panel>
      </div>
    </div>
  );
}

export function Freeze() {
  const summary = useApi<Summary>("/summary");
  const toast = useToast();
  const acting = useActing();
  const project = summary.data?.project;
  const counts = summary.data?.counts;
  const [variant, setVariant] = useState<string>("");
  const [pre, setPre] = useState<Precheck | null>(null);
  const [preErr, setPreErr] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [waive, setWaive] = useState("");
  const [waiveScope, setWaiveScope] = useState("");
  const [waiveMitigation, setWaiveMitigation] = useState("");
  const [waiveExpires, setWaiveExpires] = useState("");
  const [ackIds, setAckIds] = useState<Record<string, boolean>>({});
  const [busy, setBusy] = useState(false);
  const [refusal, setRefusal] = useState<string | null>(null);

  useEffect(() => { if (project && !variant) setVariant(project.active_variant); }, [project, variant]);
  useEffect(() => {
    if (!project) return;
    if (!name) setName(nextIssueName(project.issues ?? []));
  }, [project, name]);

  const runsCount = counts?.runs ?? 0;
  const paramsCount = counts?.parameters ?? 0;
  const pendingCount = counts?.decisions_pending ?? 0;
  const staleCount = (counts?.analyses?.stale ?? 0) + (counts?.analyses?.upstream ?? 0);

  useEffect(() => {
    if (!variant) return;
    const ctrl = new AbortController();
    setPre(null);
    setPreErr(null);
    setAckIds({});
    setRefusal(null);
    get<Precheck>(`/issues/precheck?variant=${enc(variant)}`, { signal: ctrl.signal }).then(
      (res) => {
        if (!ctrl.signal.aborted) {
          setPre(res);
          setPreErr(null);
        }
      },
      (e: unknown) => {
        if (!ctrl.signal.aborted && !isAbortError(e)) {
          const msg = e instanceof Error ? e.message : String(e);
          setPreErr(msg);
          toast(msg, true);
        }
      },
    );
    return () => ctrl.abort();
  }, [variant, runsCount, paramsCount, pendingCount, staleCount, toast]);

  const summaryReqs = summary.data?.requirements;
  const { contractValid, nonWaivable, waivableBlockers: blockers, hardLocked: blockedHard } = useMemo(
    () => partitionFreezeBlockers(pre, summaryReqs),
    [pre, summaryReqs],
  );
  const domains = useMemo(
    () => Object.values(pre?.by_domain ?? {}).sort((a, b) => a.order - b.order),
    [pre],
  );
  const blockedUnv = pre?.blocked_unverified ?? [];

  if (summary.error && !project) return <div className="page"><ErrorBox error={summary.error} /></div>;
  if (!project) return <div className="page"><Skeleton /></div>;

  const preReady = pre !== null && !preErr && contractValid;
  const blocked = preReady ? !pre.ok : true;
  const hardLocked = pre !== null && !preErr && blockedHard;
  const exists = project.issues.includes(name.trim());
  const minWaiverChars = Math.max(1, project.policy?.min_waiver_chars ?? 1);
  const allAcked = blockers.length === 0 || blockers.every((b) => ackIds[blockerKey(b)]);
  const canWaive = preReady && blocked && !hardLocked && waive.trim().length >= minWaiverChars && allAcked;
  const canHumanAct = acting.human && !acting.problem;
  const canSubmit = !busy && preReady && Boolean(name.trim()) && !exists && !hardLocked && canHumanAct && (!blocked || canWaive);

  const toggleAllAck = (checked: boolean) => {
    const next: Record<string, boolean> = {};
    for (const b of blockers) next[blockerKey(b)] = checked;
    setAckIds(next);
  };

  return (
    <div className="page narrow">
      <PageHead crumbs={[{ label: "Issues", to: "/issues" }]} title="Freeze an issue"
        sub="Hashes every parameter, latest run, input file, and 4-pillar requirement verdict. Refused while any pillar is blocked unless a person signs an audited waiver (non-waivable gates cannot be bypassed)." />
      <div className="detail-grid">
        <Panel title="4-Pillar pre-checks" right={pre && <Chip status={pre.ok ? "pass" : "fail"} label={pre.ok ? "Ready to issue" : hardLocked ? "Hard-locked" : "Blocked"} />}>
          {preErr ? <ErrorBox error={preErr} /> : !pre ? <Skeleton rows={4} /> : (
            <div className="checks">
              {domains.length > 0 && (
                <div className="pillar-precheck-list">
                  {domains.map((d) => {
                    const issues: string[] = [];
                    if (d.non_waivable.length) issues.push(`non-waivable: ${d.non_waivable.join(", ")}`);
                    if (d.failing.length) issues.push(`failing: ${d.failing.join(", ")}`);
                    if (d.stale.length) issues.push(`stale runs: ${d.stale.join(", ")}`);
                    if (d.stale_requirements.length) issues.push(`stale reqs: ${d.stale_requirements.join(", ")}`);
                    if (d.blocked_unverified.length) issues.push(`unverified: ${d.blocked_unverified.join(", ")}`);
                    return (
                      <Link key={d.id} to="/readiness" className={`check-row c-${d.ok ? "ok" : "err"}`}>
                        <span className="cr-ic"><PillarIcon id={d.id} /></span>
                        <div className="cr-body">
                          <div className="cr-top">
                            <b>{d.label}</b>
                            <span className="num small faint">{d.counts.pass ?? 0} pass · {d.counts.fail ?? 0} fail · {d.counts.stale ?? 0} stale</span>
                          </div>
                          <div className="muted small">{d.ok ? "All blocking checks green" : issues.join(" · ")}</div>
                        </div>
                      </Link>
                    );
                  })}
                </div>
              )}
              <CheckRow ok={pre.stale.length === 0} label="Every analysis current" detail={pre.stale.length ? `stale or never run: ${pre.stale.join(", ")}` : "all analyses used the current values and file hashes"} link="/stale" />
              <CheckRow ok={pre.stale_requirements.length === 0} label="No requirement on stale evidence" detail={pre.stale_requirements.length ? pre.stale_requirements.join(", ") : "every requirement rests on current evidence"} link="/requirements?status=stale" />
              <CheckRow ok={pre.failing.length === 0} label="No failing requirement" detail={pre.failing.length ? `failing: ${pre.failing.join(", ")}` : "none failing"} link="/requirements?status=fail" />
              <CheckRow ok={blockedUnv.length === 0} label="No unverified blocking requirements" detail={blockedUnv.length ? `blocked unverified: ${blockedUnv.join(", ")}` : "all blocking requirements verified"} link="/requirements?status=unverified" />
              <CheckRow ok={pre.marginal.length === 0} warnOnly label="Marginal requirements (allowed)" detail={pre.marginal.length ? pre.marginal.join(", ") : "none"} link="/requirements?status=marginal" />
            </div>
          )}
        </Panel>

        <Panel title="Issue &amp; audited waiver">
          <div className="form">
            <label className="field"><span>Name</span><input className="input num" value={name} onChange={(e) => setName(e.target.value)} aria-invalid={exists} />{exists && <span className="err-text small">{name} exists; issues are immutable</span>}</label>
            <div className="field"><span>Variant</span>
              <Seg small label="Select variant" value={variant} onChange={setVariant} options={project.variants.map((v) => ({ v, l: v }))} />
            </div>

            {hardLocked && (
              <div className="banner err small" role="alert">
                <b>Hard stop — non-waivable gate(s):</b> {nonWaivable.join(", ")}. Close these checks before issuing; waivers are not permitted.
              </div>
            )}

            {preReady && blocked && !hardLocked && (
              <div className="waive-box">
                <div className="waive-head">
                  <b>Audited waiver required</b>
                  <span className="faint small">Saved immutably as <code>W-xxxx.json</code> and hashed into the issue manifest</span>
                </div>
                <label className="field">
                  <span>Waiver reason (required{minWaiverChars > 1 ? `, min ${minWaiverChars} chars` : ""})</span>
                  <textarea className="input" rows={2} value={waive} onChange={(e) => setWaive(e.target.value)} placeholder="e.g. Ground-taxi and static engine-run build only; remaining defects tracked for next release" />
                  {waive.trim().length > 0 && waive.trim().length < minWaiverChars && (
                    <span className="err-text small">{minWaiverChars - waive.trim().length} more character(s) required by project policy.</span>
                  )}
                </label>
                <div className="waive-grid-2">
                  <label className="field"><span>Operational scope</span>
                    <input className="input" value={waiveScope} onChange={(e) => setWaiveScope(e.target.value)} placeholder="e.g. Static ground test only" /></label>
                  <label className="field"><span>Expiry date or milestone</span>
                    <input className="input num" value={waiveExpires} onChange={(e) => setWaiveExpires(e.target.value)} placeholder="e.g. 2026-12-20" /></label>
                </div>
                <label className="field"><span>Mitigation / compensating control</span>
                  <input className="input" value={waiveMitigation} onChange={(e) => setWaiveMitigation(e.target.value)} placeholder="e.g. Manual QA checklist signed; flight blocked until all 4 pillars green" /></label>

                {blockers.length > 0 && (
                  <div className="waive-ack">
                    <div className="waive-ack-h">
                      <span className="small strong">Acknowledge every active blocker ({blockers.filter((b) => ackIds[blockerKey(b)]).length}/{blockers.length})</span>
                      <button type="button" className="link-btn small" onClick={() => toggleAllAck(!allAcked)}>
                        {allAcked ? "Clear all" : "Acknowledge all"}
                      </button>
                    </div>
                    <div className="waive-ack-list">
                      {blockers.map((b) => {
                        const bKey = blockerKey(b);
                        return (
                          <label key={bKey} className="waive-ack-item">
                            <input
                              type="checkbox"
                              checked={!!ackIds[bKey]}
                              onChange={(e) => setAckIds((prev) => ({ ...prev, [bKey]: e.target.checked }))}
                            />
                            <span className="num strong">{b.id}</span>
                            <Tag tone={b.status === "fail" ? "err" : "warn"}>{b.status}</Tag>
                            <span className="faint small">{b.domain}</span>
                          </label>
                        );
                      })}
                    </div>
                  </div>
                )}
              </div>
            )}

            <HumanOnlyNote action="Issuing a configuration" />
            {refusal && <div className="banner err small" role="alert"><b>Refused by the server.</b> {refusal}</div>}
            <div className="form-actions">
              <button type="button" className="btn" onClick={() => navigate("/issues")}>Cancel</button>
              <button
                type="button"
                className={`btn primary${!canSubmit ? " looks-off" : ""}`}
                disabled={!canSubmit}
                onClick={async () => {
                  if (blocked && !allAcked) {
                    const msg = "Acknowledge every active blocker before signing an audited waiver.";
                    setRefusal(msg);
                    toast(msg, true);
                    return;
                  }
                  setBusy(true); setRefusal(null);
                  try {
                    const body: Record<string, unknown> = {
                      name: name.trim(),
                      variant,
                      waive: waive.trim() || null,
                    };
                    if (blocked && waive.trim()) {
                      body.waive_scope = waiveScope.trim();
                      body.waive_mitigation = waiveMitigation.trim();
                      body.waive_expires = waiveExpires.trim() || null;
                      if (blockers.length > 0) {
                        body.waive_items = blockers.filter((b) => ackIds[blockerKey(b)]).map((b) => b.id);
                      }
                    }
                    const i = await post<IssueDetail>("/issues", body);
                    toast(i.waiver_id ? `Issued ${i.name} with waiver ${i.waiver_id}` : `Issued ${i.name}`);
                    changed();
                    navigate(`/issues/${enc(i.name)}`);
                  } catch (e) { const err = e as ApiError; setRefusal(err.message); toast(err.message, true); } finally { setBusy(false); }
                }}
              >
                {!preReady ? "Checking gates…" : hardLocked ? "Blocked by non-waivable gate" : blocked && waive.trim() ? `Issue ${name} with audited waiver` : `Issue ${name}`}
              </button>
            </div>
            {!acting.human && <p className="faint small">Switch the Name box to Person to issue.</p>}
          </div>
        </Panel>
      </div>
    </div>
  );
}

function CheckRow({ ok, label, detail, link, warnOnly }: { ok: boolean; label: string; detail: string; link: string; warnOnly?: boolean }) {
  const st = ok ? "ok" : warnOnly ? "warn" : "err";
  return (
    <Link to={link} className={`check-row c-${st}`}>
      <span className="cr-ic">{ok ? "✓" : warnOnly ? "!" : "×"}</span>
      <div><b>{label}</b><div className="muted small">{detail}</div></div>
    </Link>
  );
}
