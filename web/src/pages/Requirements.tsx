import { useMemo, useState } from "react";
import { changed, post, useApi } from "../api";
import { Link, enc, navigate, setQuery, useLocation } from "../router";
import { fmt, isNum, signed } from "../format";
import { validateProjectRelPath } from "../graphLogic";
import type { ReqDetail, ReqRow, ReqStatus } from "../types";
import {
  Chip, Empty, ErrorBox, KV, PageHead, Panel, SearchBox, Seg, Skeleton, Stats, Tag, useActing, useToast,
} from "../components/ui";
import { Gauge, HistoryChart, MarginBar, type HPoint, type HRef } from "../components/charts";
import { ChangeDialog, ConfirmDialog, PlanDialog, RecordDialog } from "../components/Actions";
import { EvidenceChain } from "../components/EvidenceChain";
import { fmtQ, REQ_WORD, Word } from "../human";

const ORDER: ReqStatus[] = ["fail", "stale", "marginal", "unverified", "pass"];

const OPS: Record<string, string> = { "<=": "≤", ">=": "≥", "==": "=", "!=": "≠", "<": "<", ">": ">" };
const opSym = (op: string) => OPS[op] ?? op;
function signedQ(v: number, unit: string): string {
  if (!isNum(v)) return "–";
  if (v === 0) return "0";
  return (v > 0 ? "+" : "−") + fmtQ(Math.abs(v), unit);
}

/** Met? Why? What next? The three questions every requirement page answers first. */
function Story({ r }: { r: ReqDetail }) {
  const toast = useToast();
  const [open, setOpen] = useState<string | null>(null);
  const st = r.story;
  const owner = r.sources.find((x) => x.status !== "input")?.owner;
  const primary = st.next?.primary;
  const click = () => {
    if (!primary) return;
    if (primary.href) { navigate(primary.href); return; }
    if (primary.action === "plan" || primary.action === "record" || primary.action === "confirm" || primary.action === "change") {
      setOpen(primary.action);
      return;
    }
    toast(`Unsupported action: ${primary.action ?? "unknown"}`, true);
  };
  return (
    <section className={`story t-${r.status}`}>
      <div className="story-q"><span className="story-k">Met?</span><Word of="req" status={r.status} /><b className="story-a">{st.met ? "Yes" : r.status === "fail" ? "No" : r.status === "stale" ? "Not known yet" : "Unknown"}</b></div>
      <div className="story-q"><span className="story-k">Why</span><p>{st.why}{st.provisional && <> The threshold is <b>{st.provisional}</b>.</>}</p></div>
      <div className="story-q"><span className="story-k">Next</span>
        {st.next ? (
          <div className="story-next">
            <p>{st.next.title}{st.next.person_only && <span className="tag accent person-only">person only</span>}</p>
            {primary && <button type="button" className="btn primary" onClick={click}>{primary.label}</button>}
            {st.next.card && st.next.card !== `req-${r.id}` && (
              <button
                type="button"
                className="link-btn small"
                onClick={() => {
                  const cardId = st.next!.card;
                  navigate("/");
                  requestAnimationFrame(() => document.getElementById(cardId)?.scrollIntoView({ behavior: "smooth", block: "center" }));
                }}
              >
                See it on the work queue
              </button>
            )}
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
  const rows = useMemo(() => {
    const needle = q.trim().toLowerCase();
    return (data ?? [])
      .filter((r) => status === "all" || r.status === status)
      .filter((r) => !needle || `${r.id} ${r.title} ${r.expression ?? ""} ${r.verification}`.toLowerCase().includes(needle));
  }, [data, status, q]);

  if (error && !data) return <div className="page"><ErrorBox error={error} /></div>;
  if (!data) return <div className="page"><Skeleton /></div>;
  const n = (s: ReqStatus) => data.filter((r) => r.status === s).length;
  return (
    <div className="page">
      {error && <ErrorBox error={`Refresh failed (${error}) — showing cached requirements.`} />}
      <PageHead title="Requirements" sub="Each requirement evaluated against the latest current run that produces its value, with the margin band next to the threshold."
        right={<Stats items={ORDER.slice().reverse().map((s) => ({ v: n(s), l: REQ_WORD[s][0], tone: s === "pass" ? "ok" : s === "fail" ? (n(s) ? "err" : "") : s === "unverified" ? "" : (n(s) ? "warn" : "") }))} />} />
      <div className="toolbar">
        <Seg label="Filter requirements by status" value={status} onChange={(v) => setQuery("status", v === "all" ? null : v)}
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
              <tr key={r.id} className={`clickable${r.status === "fail" ? " bad" : ""}`}
                onClick={(e) => { if (!(e.target as HTMLElement).closest("a,button")) navigate(`/requirements/${enc(r.id)}`); }}>
                <td><Link to={`/requirements/${enc(r.id)}`} className="plain strong">{r.title}</Link> <span className="nm-id num">{r.id}</span>
                  {r.provisional && <span className="tag neutral small" title={r.provisional}>assumed threshold</span>}</td>
                <td className="faint">
                  {r.expression
                    ? r.threshold_ref
                      ? `${opSym(r.op)} ${r.threshold_ref}${isNum(r.threshold) ? ` (${fmtQ(r.threshold, r.unit, { threshold: r.threshold, band: r.margin?.band })})` : r.unit ? ` (${r.unit})` : ""}`
                      : `${opSym(r.op)} ${fmtQ(r.threshold, r.unit, { threshold: r.threshold, band: r.margin?.band })}`
                    : `by ${r.verification}`}
                </td>
                <td className="r"><span className="num strong">{fmtQ(r.value, r.unit, { threshold: r.threshold, band: r.margin?.band })}</span></td>
                <td className="mcol"><MarginBar value={r.value} threshold={r.threshold} band={r.margin?.band ?? 0} op={r.op} status={r.status} /></td>
                <td className={`r num${isNum(r.slack) && r.slack < 0 ? " err-text" : ""}`}>{isNum(r.slack) ? signedQ(r.slack, r.unit) : "–"}</td>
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
  const band = r.margin?.band ?? 0;
  const validIssueTimes = (r.history ?? [])
    .filter((h) => Boolean(h.time))
    .map((h) => new Date(h.time!).getTime())
    .filter(Number.isFinite);
  let nowIso = new Date().toISOString();
  if (validIssueTimes.length > 0) {
    let minT = validIssueTimes[0], maxT = validIssueTimes[0];
    for (const t of validIssueTimes) {
      if (t < minT) minT = t;
      if (t > maxT) maxT = t;
    }
    nowIso = new Date(maxT + Math.max(4 * 86400e3, (maxT - minT) * 0.3)).toISOString();
  }
  const hist: HPoint[] = (r.history ?? []).map((h) => ({
    t: h.time ?? nowIso,
    v: h.value,
    label: h.label === "now" ? "now" : `Issue ${h.label}`,
    kind: h.label === "now" ? "now" : "issue",
    status: h.status,
  }));

  const refs: HRef[] = [];
  if (isNum(r.threshold)) {
    refs.push({ v: r.threshold, label: `${opSym(r.op)} ${fmtQ(r.threshold, r.unit)}`, kind: "threshold" });
    if (isNum(band) && band > 0) {
      const opTrim = r.op.trim();
      if (opTrim === "<" || opTrim === "<=" || opTrim === "≤") {
        refs.push({ v: r.threshold - band, label: "margin band", kind: "band" });
      } else if (opTrim === ">" || opTrim === ">=" || opTrim === "≥") {
        refs.push({ v: r.threshold + band, label: "margin band", kind: "band" });
      }
    }
  }
  const failRun = r.sources?.find((s) => s.status !== "ok" && s.run)?.run ?? r.sources?.find((s) => s.run)?.run ?? null;

  return (
    <div className="page">
      {error && <ErrorBox error={`Refresh failed (${error}) — showing cached requirement state.`} />}
      <PageHead crumbs={[{ label: "Requirements", to: "/requirements" }]}
        title={<>{r.title} <span className="nm-id num">{r.id}</span></>}
        sub={r.expression ? `Required: ${r.story.threshold_text}` : `Verified by ${r.verification}`}
        right={<Word of="req" status={r.status} />} />
      <Story r={r} />
      <div className="detail-grid">
        <Panel title="Value against threshold" className="gauge-panel">
          <Gauge value={r.value} threshold={r.threshold} band={band} op={r.op} status={r.status} unit={r.unit} />
          <div className="gauge-foot">
            <div><span className="l">Criterion</span><span className="num">{r.describe}</span></div>
            <div><span className="l">Slack</span><span className={`num ${isNum(r.slack) && r.slack < 0 ? "err-text" : ""}`}>{isNum(r.slack) ? `${signed(r.slack)} ${r.unit}` : "–"}</span></div>
            <div><span className="l">Margin band</span><span className="num">{band ? `${fmt(band)} ${r.unit}` : "none"}</span></div>
          </div>
        </Panel>
        <Panel title="Verification">
          <KV rows={[
            ["Method", <Tag tone="accent">{r.verification}</Tag>],
            ["Expression", r.expression ? <code className="num">{r.expression}</code> : <span className="faint">none (evidence-based)</span>],
            ["Operator", <span className="num">{r.op}</span>],
            ["Threshold", isNum(r.threshold) ? <span className="num">{r.threshold_ref ? <>{r.threshold_ref} = </> : null}{fmtQ(r.threshold, r.unit)}</span> : "–"],
            ...(r.provisional ? [["Threshold status", <b>{r.provisional}</b>] as [React.ReactNode, React.ReactNode]] : []),
            ["Margin", r.margin?.text ?? "none"],
            ...(r.what_turns_green ? [[r.status === "pass" ? "Margin status" : "What turns it green", <b>{r.what_turns_green}</b>] as [React.ReactNode, React.ReactNode]] : []),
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

      {r.failures && r.failures.length > 0 && (
        <Panel title={`Failing checks (${r.failures.length})`} className="fail-panel"
          right={failRun && <Link to={`/runs/${enc(failRun)}`} className="btn ghost small">Open backing run {failRun}</Link>}>
          <ul className="fail-list">
            {r.failures.map((f, i) => <li key={`${f.label}:${i}`}>{f.text}</li>)}
          </ul>
        </Panel>
      )}

      <Panel title="Evidence chain" right={<span className="faint">requirement → analysis run → input files &amp; values → issue</span>}>
        <EvidenceChain req={r} chain={r.chain ?? []} evidence={r.evidence ?? []} />
      </Panel>

      <div className="detail-grid">
        <Panel title="History over issues">
          {r.expression ? <HistoryChart points={hist} refs={refs} unit={r.unit} step={false} endNow={false} height={220} /> : null}
          <div className="issue-track">
            {(r.history ?? []).map((h, i) => (
              <div key={`${h.label}:${i}`} className="it">
                {h.label === "now" ? <span className="it-l">now</span> : <Link to={`/issues/${enc(h.label)}`} className="it-l num">{h.label}</Link>}
                <span className="num">{isNum(h.value) ? `${fmt(h.value)} ${r.unit}` : "–"}</span>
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
  const acting = useActing();
  const [result, setResult] = useState<"pass" | "fail" | "marginal">("pass");
  const [note, setNote] = useState("");
  const [file, setFile] = useState("");
  const [busy, setBusy] = useState(false);
  const pathProblem = validateProjectRelPath(file);
  return (
    <Panel title="Attach evidence">
      <p className="muted small">For {verification === "analysis" ? "a check outside the run graph" : `${verification} requirements`}: record a result with a note and, optionally, a project file that is hashed.</p>
      <div className="form">
        <div className="field"><span>Result</span>
          <Seg small label="Evidence result" value={result} onChange={setResult} options={[{ v: "pass", l: "Pass" }, { v: "marginal", l: "Marginal" }, { v: "fail", l: "Fail" }]} />
        </div>
        <label className="field"><span>Note</span><input className="input" value={note} onChange={(e) => setNote(e.target.value)} placeholder="e.g. drop test, 3 of 3 survived" /></label>
        <label className="field"><span>File (project-relative)</span>
          <input className="input num" value={file} aria-invalid={!!pathProblem} onChange={(e) => setFile(e.target.value)} placeholder="data/test_report.txt" />
          {pathProblem && <span className="err-text small">{pathProblem}</span>}
        </label>
        <div className="form-actions">
          <button type="button" className="btn primary" disabled={busy || !note.trim() || !!pathProblem || !!acting.problem} onClick={async () => {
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
