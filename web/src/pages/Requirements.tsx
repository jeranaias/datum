import { useMemo, useState } from "react";
import { changed, post, useApi } from "../api";
import { Link, enc, setQuery, useLocation } from "../router";
import { date, fmt, signed } from "../format";
import type { ReqDetail, ReqRow, ReqStatus } from "../types";
import {
  ActorTag, Chip, Empty, ErrorBox, KV, PageHead, Panel, SearchBox, Seg, Skeleton, Stats, Tag, useToast,
} from "../components/ui";
import { Gauge, HistoryChart, MarginBar, type HPoint, type HRef } from "../components/charts";
import { ChangeDialog, ConfirmDialog, PlanDialog, RecordDialog } from "../components/Actions";
import { fmtQ, REQ_WORD, Word } from "../human";
import { navigate } from "../router";

const ORDER: ReqStatus[] = ["fail", "stale", "marginal", "unverified", "pass"];

const OPS: Record<string, string> = { "<=": "≤", ">=": "≥", "==": "=", "!=": "≠", "<": "<", ">": ">" };
const opSym = (op: string) => OPS[op] ?? op;
function signedQ(v: number, unit: string): string {
  if (v === 0) return "0";
  return (v > 0 ? "+" : "−") + fmtQ(Math.abs(v), unit);
}

/** Met? Why? What next? The three questions every requirement page answers first. */
function Story({ r }: { r: ReqDetail }) {
  const [open, setOpen] = useState<string | null>(null);
  const st = r.story;
  const owner = r.sources.find((x) => x.status !== "input")?.owner;
  const click = () => {
    const p = st.next?.primary;
    if (!p) return;
    if (p.href) navigate(p.href); else setOpen(p.action ?? null);
  };
  return (
    <section className={`story t-${r.status}`}>
      <div className="story-q"><span className="story-k">Met?</span><Word of="req" status={r.status} /><b className="story-a">{st.met ? "Yes" : r.status === "fail" ? "No" : r.status === "stale" ? "Not known yet" : "Unknown"}</b></div>
      <div className="story-q"><span className="story-k">Why</span><p>{st.why}{st.provisional && <> The threshold is <b>{st.provisional}</b>.</>}</p></div>
      <div className="story-q"><span className="story-k">Next</span>
        {st.next ? (
          <div className="story-next"><p>{st.next.title}{st.next.person_only && <span className="tag accent person-only">person only</span>}</p>
            <button className="btn primary" onClick={click}>{st.next.primary.label}</button>
            {st.next.card !== `req-${r.id}` && <a className="small" href={`/#${st.next.card}`}>See it on the work queue</a>}
          </div>
        ) : <p className="muted">Nothing to do{st.met ? ": met on up-to-date evidence." : "."}</p>}
      </div>
      {open === "plan" && <PlanDialog focus={owner} onClose={() => setOpen(null)} />}
      {open === "record" && <RecordDialog analysis={owner ?? ""} onClose={() => setOpen(null)} />}
      {open === "confirm" && <ConfirmDialog ids={[r.id]} onClose={() => setOpen(null)} />}
      {open === "change" && <ChangeDialog ids={[r.id]} onClose={() => setOpen(null)} />}
    </section>
  );
}

export function Requirements() {
  const { data, error } = useApi<ReqRow[]>("/requirements");
  const { query } = useLocation();
  const status = (query.get("status") ?? "all") as ReqStatus | "all";
  const [q, setQ] = useState("");
  const rows = useMemo(() => (data ?? [])
    .filter((r) => status === "all" || r.status === status)
    .filter((r) => !q || `${r.id} ${r.title} ${r.expression ?? ""} ${r.verification}`.toLowerCase().includes(q.toLowerCase())),
  [data, status, q]);
  if (error && !data) return <div className="page"><ErrorBox error={error} /></div>;
  if (!data) return <div className="page"><Skeleton /></div>;
  const n = (s: ReqStatus) => data.filter((r) => r.status === s).length;
  return (
    <div className="page">
      <PageHead title="Requirements" sub="Each requirement evaluated against the latest current run that produces its value, with the margin band next to the threshold."
        right={<Stats items={ORDER.slice().reverse().map((s) => ({ v: n(s), l: REQ_WORD[s][0], tone: s === "pass" ? "ok" : s === "fail" ? (n(s) ? "err" : "") : s === "unverified" ? "" : (n(s) ? "warn" : "") }))} />} />
      <div className="toolbar">
        <Seg value={status} onChange={(v) => setQuery("status", v === "all" ? null : v)}
          options={[{ v: "all", l: "All", n: data.length }, ...ORDER.map((s) => ({ v: s, l: REQ_WORD[s][0], n: n(s) }))]} />
        <SearchBox value={q} onChange={setQ} placeholder="Id, title, expression" />
      </div>
      <div className="card tablewrap">
        <table className="grid reqs">
          <thead><tr>
            <th>Requirement</th><th>Required</th><th className="r">Value</th><th className="mcol">Margin</th>
            <th className="r">To spare</th><th>Verified by</th><th>Status</th>
          </tr></thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.id} className={`clickable${r.status === "fail" ? " bad" : ""}`}>
                <td><Link to={`/requirements/${enc(r.id)}`} className="plain strong">{r.title}</Link> <span className="nm-id num">{r.id}</span>
                  {r.provisional && <span className="tag neutral small" title={r.provisional}>assumed threshold</span>}</td>
                <td className="faint">{r.expression ? (r.threshold_ref ? `${opSym(r.op)} ${r.threshold_ref}` : `${opSym(r.op)} ${fmtQ(r.threshold, r.unit)}`) : `by ${r.verification}`}</td>
                <td className="r"><span className="num strong">{fmtQ(r.value, r.unit)}</span></td>
                <td className="mcol"><MarginBar value={r.value} threshold={r.threshold} band={r.margin.band} op={r.op} status={r.status} /></td>
                <td className={`r num${r.slack !== null && r.slack < 0 ? " err-text" : ""}`}>{r.slack !== null ? signedQ(r.slack, r.unit) : "–"}</td>
                <td><Tag>{r.verification}</Tag></td>
                <td><Word of="req" status={r.status} /></td>
              </tr>
            ))}
          </tbody>
        </table>
        {rows.length === 0 && <Empty title="No requirement matches">Clear the filter or search.</Empty>}
      </div>
    </div>
  );
}

export function RequirementDetail({ id }: { id: string }) {
  const { data, error } = useApi<ReqDetail>(`/requirements/${enc(id)}`);
  if (error && !data) return <div className="page"><PageHead title={id} crumbs={[{ label: "Requirements", to: "/requirements" }]} /><ErrorBox error={error} /></div>;
  if (!data) return <div className="page"><Skeleton /></div>;
  const r = data;
  const hist: HPoint[] = r.history.map((h) => ({
    t: h.time ?? new Date().toISOString(), v: h.value, label: h.label === "now" ? "now" : `Issue ${h.label}`,
    kind: h.label === "now" ? "now" : "issue", status: h.status,
  }));
  // place "now" just after the latest issue so the chart is readable for seeded history
  const issueTimes = r.history.filter((h) => h.time).map((h) => new Date(h.time!).getTime());
  if (issueTimes.length && hist.length) {
    const last = Math.max(...issueTimes);
    hist[hist.length - 1].t = new Date(last + Math.max(4 * 86400e3, (last - Math.min(...issueTimes)) * 0.3)).toISOString();
  }
  const refs: HRef[] = [];
  if (r.threshold !== null) {
    refs.push({ v: r.threshold, label: `${r.op} ${fmt(r.threshold)} ${r.unit}`, kind: "threshold" });
    if (r.margin.band > 0) {
      const b = r.op.startsWith("<") ? r.threshold - r.margin.band : r.threshold + r.margin.band;
      refs.push({ v: b, label: "margin band", kind: "band" });
    }
  }
  return (
    <div className="page">
      <PageHead crumbs={[{ label: "Requirements", to: "/requirements" }]}
        title={<>{r.title} <span className="nm-id num">{r.id}</span></>}
        sub={r.expression ? `Required: ${r.story.threshold_text}` : `Verified by ${r.verification}`}
        right={<Word of="req" status={r.status} />} />
      <Story r={r} />
      <div className="detail-grid">
        <Panel title="Value against threshold" className="gauge-panel">
          <Gauge value={r.value} threshold={r.threshold} band={r.margin.band} op={r.op} status={r.status} unit={r.unit} />
          <div className="gauge-foot">
            <div><span className="l">Criterion</span><span className="num">{r.describe}</span></div>
            <div><span className="l">Slack</span><span className={`num ${r.slack !== null && r.slack < 0 ? "err-text" : ""}`}>{r.slack !== null ? `${signed(r.slack)} ${r.unit}` : "–"}</span></div>
            <div><span className="l">Margin band</span><span className="num">{r.margin.band ? `${fmt(r.margin.band)} ${r.unit}` : "none"}</span></div>
          </div>
        </Panel>
        <Panel title="Verification">
          <KV rows={[
            ["Method", <Tag tone="accent">{r.verification}</Tag>],
            ["Expression", r.expression ? <code className="num">{r.expression}</code> : <span className="faint">none (evidence-based)</span>],
            ["Operator", <span className="num">{r.op}</span>],
            ["Threshold", r.threshold !== null ? <span className="num">{r.threshold_ref ? <>{r.threshold_ref} = </> : null}{fmtQ(r.threshold, r.unit)}</span> : "–"],
            ...(r.provisional ? [["Threshold status", <b>{r.provisional}</b>] as [React.ReactNode, React.ReactNode]] : []),
            ["Margin", r.margin.text],
            ["Notes", r.notes || <span className="faint">–</span>],
          ]} />
          <div className="legend-box">
            <span><i className="ok" /> Met: on the good side, with margin to spare</span>
            <span><i className="warn" /> Met, little margin: allowed, but inside the margin band</span>
            <span><i className="err" /> Not met: on the wrong side</span>
            <span><i className="neutral" /> Evidence out of date or missing: no up-to-date result behind it yet</span>
          </div>
        </Panel>
      </div>

      <Panel title="Evidence chain" right={<span className="faint">requirement → runs → inputs → parameters</span>}>
        {r.chain.length === 0 && r.evidence.length === 0 ? <Empty title="No evidence yet">Attach a test report below, or define an expression that a run produces.</Empty> : null}
        {r.chain.length > 0 && (
          <div className="chain">
            <div className="ch-col">
              <div className={`ch-node req t-${r.status}`}>
                <span className="ch-k">requirement</span>
                <b className="num">{r.id}</b>
                <span className="num">{fmt(r.value)} {r.unit}</span>
                <Chip status={r.status} small />
              </div>
            </div>
            <div className="ch-links">
              {r.chain.map((c) => (
                <div key={c.param} className="ch-row">
                  <div className="ch-arrow" />
                  <Link to={`/parameters/${enc(c.param)}`} className={`ch-node param`}>
                    <span className="ch-k">value</span>
                    <b className="num">{c.param}</b>
                    <span className="num">{fmt(c.value)} {c.unit}</span>
                  </Link>
                  <div className="ch-arrow" />
                  {c.run ? (
                    <Link to={`/runs/${enc(c.run.id)}`} className={`ch-node run t-${c.status}`}>
                      <span className="ch-k">run of {c.owner}</span>
                      <b className="num">{c.run.id}</b>
                      <span className="ch-meta"><ActorTag actor={c.run.actor} compact /> <span className="faint">{date(c.run.time)}</span></span>
                      <Chip status={c.status} small />
                    </Link>
                  ) : (
                    <div className="ch-node run t-input"><span className="ch-k">design input</span><b>{c.owner}</b></div>
                  )}
                  {c.inputs.length > 0 && <div className="ch-arrow" />}
                  {c.inputs.length > 0 && (
                    <div className="ch-inputs">
                      {c.inputs.map((i) => (
                        <Link key={i.name} to={i.kind === "file" ? `/analyses/${enc(c.owner)}` : `/parameters/${enc(i.name)}`} className={`ch-in s-${i.status}`} title={i.detail}>
                          <span className="ch-in-n num">{i.name}</span>
                          <span className="ch-in-v num">
                            {i.kind === "file" ? (i.status === "ok" ? "hash matches" : i.detail) :
                              i.status === "stale" ? <>used {fmt(i.used)} <b>→ now {fmt(i.current)}</b></> : <>{fmt(i.used)} {i.unit}</>}
                          </span>
                          <span className={`ch-in-s ${i.status}`} />
                        </Link>
                      ))}
                      {c.causes.length > 0 && <div className="ch-cause warn-text">upstream stale: {c.causes.join(", ")}</div>}
                    </div>
                  )}
                </div>
              ))}
            </div>
          </div>
        )}
        {r.evidence.length > 0 && (
          <div className="ev-list">
            {r.evidence.map((e) => (
              <div key={e.id} className="ev-item">
                <Chip status={e.result} small />
                <b className="num">{e.id}</b>
                <span>{e.note}</span>
                {e.file && <span className="num faint">{e.file}</span>}
                <span className="spacer" />
                <ActorTag actor={e.actor} compact /><span className="faint">{date(e.time)}</span>
              </div>
            ))}
          </div>
        )}
      </Panel>

      <div className="detail-grid">
        <Panel title="History over issues">
          {r.expression ? <HistoryChart points={hist} refs={refs} unit={r.unit} step={false} endNow={false} height={220} /> : null}
          <div className="issue-track">
            {r.history.map((h) => (
              <div key={h.label} className="it">
                {h.label === "now" ? <span className="it-l">now</span> : <Link to={`/issues/${enc(h.label)}`} className="it-l num">{h.label}</Link>}
                <span className="num">{h.value !== null ? `${fmt(h.value)} ${r.unit}` : "–"}</span>
                <Chip status={h.status} small />
              </div>
            ))}
          </div>
        </Panel>
        <EvidenceForm id={r.id} verification={r.verification} />
      </div>
    </div>
  );
}

function EvidenceForm({ id, verification }: { id: string; verification: string }) {
  const toast = useToast();
  const [result, setResult] = useState<"pass" | "fail" | "marginal">("pass");
  const [note, setNote] = useState("");
  const [file, setFile] = useState("");
  const [busy, setBusy] = useState(false);
  return (
    <Panel title="Attach evidence">
      <p className="muted small">For {verification === "analysis" ? "a check outside the run graph" : `${verification} requirements`}: record a result with a note and, optionally, a project file that is hashed.</p>
      <div className="form">
        <label className="field"><span>Result</span>
          <Seg small value={result} onChange={setResult} options={[{ v: "pass", l: "Pass" }, { v: "marginal", l: "Marginal" }, { v: "fail", l: "Fail" }]} />
        </label>
        <label className="field"><span>Note</span><input className="input" value={note} onChange={(e) => setNote(e.target.value)} placeholder="e.g. drop test, 3 of 3 survived" /></label>
        <label className="field"><span>File (project-relative)</span><input className="input num" value={file} onChange={(e) => setFile(e.target.value)} placeholder="data/test_report.txt" /></label>
        <div className="form-actions">
          <button className="btn primary" disabled={busy || !note.trim()} onClick={async () => {
            setBusy(true);
            try {
              await post(`/requirements/${enc(id)}/evidence`, { result, note, file: file.trim() || null });
              toast(`Evidence recorded for ${id}`); setNote(""); setFile(""); changed();
            } catch (e) { toast((e as Error).message, true); } finally { setBusy(false); }
          }}>Record evidence</button>
        </div>
      </div>
    </Panel>
  );
}
