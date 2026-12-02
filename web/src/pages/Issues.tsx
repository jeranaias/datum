import { useEffect, useState } from "react";
import { ApiError, changed, get, post, useApi } from "../api";
import { Link, enc, navigate } from "../router";
import { date, fmt, plural } from "../format";
import type { IssueDetail, IssueSummary, Precheck, Summary } from "../types";
import { ActorTag, Chip, Empty, ErrorBox, Hash, HumanOnlyNote, KV, PageHead, Panel, Seg, Skeleton, Stats, Tag, useActing, useToast } from "../components/ui";

export function Issues() {
  const { data, error } = useApi<IssueSummary[]>("/issues");
  if (error && !data) return <div className="page"><ErrorBox error={error} /></div>;
  if (!data) return <div className="page"><Skeleton /></div>;
  return (
    <div className="page">
      <PageHead title="Issues" sub="Frozen configurations: every parameter, the run behind each analysis and every input file, hashed. Issues are immutable."
        right={<div className="head-actions"><Stats items={[{ v: data.length, l: "Issues" }, { v: data.filter((i) => i.waiver).length, l: "Waived", tone: data.some((i) => i.waiver) ? "warn" : "" }]} /><Link to="/issues/freeze" className="btn primary">Freeze an issue</Link></div>} />
      {data.length === 0 ? <div className="card"><Empty title="No issue frozen yet">Freeze one when everything is current and passing.</Empty></div> : (
        <div className="issue-line">
          {data.map((i) => (
            <Link key={i.name} to={`/issues/${enc(i.name)}`} className={`icard${i.waiver ? " waived" : ""}`}>
              <div className="ic-badge num">{i.name}</div>
              <div className="ic-b">
                <div className="ic-top"><b>Issue {i.name}</b><Tag tone="accent">{i.variant}</Tag>{i.waiver && <Tag tone="warn">waived</Tag>}{i.parent && <span className="faint small">after {i.parent}</span>}</div>
                <div className="ic-m"><ActorTag actor={i.actor} compact /><span className="faint">{date(i.time)}</span><span className="faint">{plural(i.n_runs, "run")} · {plural(i.n_files, "file")}</span></div>
                <div className="ic-c">{Object.entries(i.counts).map(([k, v]) => <Chip key={k} status={k} label={`${v} ${k}`} small />)}</div>
                {i.waiver && <div className="ic-w warn-text">Waiver: {i.waiver}</div>}
              </div>
              <div className="ic-hash"><span className="faint small">manifest</span><span className="num">{i.manifest.slice(0, 12)}</span></div>
            </Link>
          ))}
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
  return (
    <div className="page">
      <PageHead crumbs={[{ label: "Issues", to: "/issues" }]} title={<>Issue <span className="num">{i.name}</span></>}
        sub={<>Frozen by <ActorTag actor={i.actor} /> on {date(i.time)} · variant <b>{i.variant}</b>{i.parent && <> · after <Link to={`/issues/${enc(i.parent)}`} className="num">{i.parent}</Link></>}</>}
        right={<Stats items={[{ v: i.requirements.filter((r) => r.status === "pass").length + "/" + i.requirements.length, l: "Reqs pass", tone: "ok" }, { v: i.n_runs, l: "Runs" }, { v: i.n_files, l: "Files" }, { v: changedParams.length, l: i.parent ? `Changed vs ${i.parent}` : "Parameters", tone: "accent" }]} />}>
        <div className="ph-meta">
          <a className="btn primary" href={`/api/issues/${enc(i.name)}/pack`} target="_blank" rel="noopener">
            <svg width="13" height="13" viewBox="0 0 13 13" aria-hidden="true"><path d="M3 1.5h4.5L10 4v7.5H3zM7.5 1.5V4H10M4.8 7h3.4M4.8 9h3.4" fill="none" stroke="currentColor" strokeWidth="1.2" strokeLinejoin="round" /></svg>
            Evidence pack
          </a>
          <a className="btn" href={`/api/issues/${enc(i.name)}/pack?download=true`}>Download HTML</a>
          <span className="faint small">Self-contained document: cover, every requirement with its evidence chain, decisions, staleness and appendices. Print it to PDF from the browser.</span>
        </div>
      </PageHead>
      {i.waiver && (
        <div className="callout warn">
          <div className="callout-ic">!</div>
          <div className="callout-b"><b>Issued with a waiver:</b> {i.waiver}<div className="muted small">{i.stale.length > 0 && <>stale at freeze: {i.stale.join(", ")}. </>}{i.failing.length > 0 && <>failing: {i.failing.join(", ")}.</>}</div></div>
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
            ["Variant", i.variant], ["Parent", i.parent ?? "–"], ["Frozen by", <ActorTag actor={i.actor} />], ["Time", date(i.time)],
            ["Waiver", i.waiver ?? <span className="faint">none</span>],
          ]} />
          <p className="faint small">The manifest hash covers every parameter value, run id, run-file hash, file hash and requirement status below.</p>
        </Panel>
      </div>
      <Panel title="Parameters" pad={false} right={i.parent ? <Seg small value={pf} onChange={setPf} options={[{ v: "changed", l: `Changed vs ${i.parent}`, n: changedParams.length }, { v: "all", l: "All", n: i.parameters.length }]} /> : null}>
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
  const [variant, setVariant] = useState<string>("");
  const [pre, setPre] = useState<Precheck | null>(null);
  const [name, setName] = useState("");
  const [waive, setWaive] = useState("");
  const [busy, setBusy] = useState(false);
  const [refusal, setRefusal] = useState<string | null>(null);
  useEffect(() => { if (project && !variant) setVariant(project.active_variant); }, [project, variant]);
  useEffect(() => {
    if (!project) return;
    if (!name) {
      const last = project.issues[project.issues.length - 1];
      const m = last ? /^(.*?)(\d+)$/.exec(last) : null;
      setName(m ? `${m[1]}${Number(m[2]) + 1}` : "A.1");
    }
  }, [project, name]);
  useEffect(() => {
    if (!variant) return;
    get<Precheck>(`/issues/precheck?variant=${enc(variant)}`).then(setPre, (e: Error) => toast(e.message, true));
  }, [variant, toast, summary.data]);
  if (!project) return <div className="page"><Skeleton /></div>;
  const blocked = pre ? !pre.ok : true;
  const exists = project.issues.includes(name.trim());
  return (
    <div className="page narrow">
      <PageHead crumbs={[{ label: "Issues", to: "/issues" }]} title="Freeze an issue"
        sub="Hashes every parameter, the latest run of each analysis, every input file and every requirement status. Refused while anything is stale or failing, unless a person records a waiver." />
      <div className="detail-grid">
        <Panel title="Pre-checks" right={pre && <Chip status={pre.ok ? "pass" : "fail"} label={pre.ok ? "Ready to issue" : "Blocked"} />}>
          {!pre ? <Skeleton rows={3} /> : (
            <div className="checks">
              <CheckRow ok={pre.stale.length === 0} label="Every analysis current" detail={pre.stale.length ? `stale or never run: ${pre.stale.join(", ")}` : "all analyses used the current values and file hashes"} link="/stale" />
              <CheckRow ok={pre.stale_requirements.length === 0} label="No requirement on stale evidence" detail={pre.stale_requirements.length ? pre.stale_requirements.join(", ") : "every requirement rests on a current run"} link="/requirements?status=stale" />
              <CheckRow ok={pre.failing.length === 0} label="No failing requirement" detail={pre.failing.length ? `failing: ${pre.failing.join(", ")}` : "none failing"} link="/requirements?status=fail" />
              <CheckRow ok={pre.marginal.length === 0} warnOnly label="Marginal requirements (allowed)" detail={pre.marginal.length ? pre.marginal.join(", ") : "none"} link="/requirements?status=marginal" />
              <CheckRow ok={pre.unverified.length === 0} warnOnly label="Unverified requirements (allowed)" detail={pre.unverified.length ? pre.unverified.join(", ") : "none"} link="/requirements?status=unverified" />
            </div>
          )}
        </Panel>
        <Panel title="Issue">
          <div className="form">
            <label className="field"><span>Name</span><input className="input num" value={name} onChange={(e) => setName(e.target.value)} aria-invalid={exists} />{exists && <span className="err-text small">{name} exists; issues are immutable</span>}</label>
            <label className="field"><span>Variant</span>
              <Seg small value={variant} onChange={setVariant} options={project.variants.map((v) => ({ v, l: v }))} />
            </label>
            {blocked && (
              <label className="field"><span>Waiver reason {pre && !pre.ok ? "(required to issue while blocked)" : ""}</span>
                <textarea className="input" rows={3} value={waive} onChange={(e) => setWaive(e.target.value)} placeholder="e.g. cost re-quote pending; issued for the ground test only" /></label>
            )}
            <HumanOnlyNote action="Issuing a configuration" />
            {refusal && <div className="banner err small"><b>Refused by the server.</b> {refusal}</div>}
            <div className="form-actions">
              <button className="btn" onClick={() => navigate("/issues")}>Cancel</button>
              <button className={`btn primary${blocked && !waive.trim() ? " looks-off" : ""}`} disabled={busy || !name.trim() || exists} onClick={async () => {
                setBusy(true); setRefusal(null);
                try {
                  const i = await post<IssueDetail>("/issues", { name: name.trim(), variant, waive: waive.trim() || null });
                  toast(`Issued ${i.name}`); changed(); navigate(`/issues/${enc(i.name)}`);
                } catch (e) { const err = e as ApiError; setRefusal(err.message); toast(err.message, true); } finally { setBusy(false); }
              }}>{blocked && waive.trim() ? `Issue ${name} with waiver` : `Issue ${name}`}</button>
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
