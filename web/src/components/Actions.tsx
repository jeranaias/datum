// The work queue: action cards and the short guided panels behind their buttons
// (plan a re-run, record a result, confirm or change a threshold). None is a dead end.
import { useEffect, useMemo, useRef, useState } from "react";
import { changed, executeVerifiedRerun, get, post, ApiError } from "../api";
import { isAbortError } from "../fetchState";
import { Link, enc, navigate } from "../router";
import { isNonFiniteLiteral, parseInputValue, plural } from "../format";
import type { PlanItem, RunSummary, Value } from "../types";
import { Dialog, HumanOnlyNote, useActing, useToast } from "./ui";
import { aLabel, fmtQ, pLabel, rLabel, useLabels } from "../human";

const MAX_UPLOAD_BYTES = 25 * 1024 * 1024;

export interface ActionBtn { label: string; href?: string; action?: "plan" | "record" | "confirm" | "change" | "changes"; analysis?: string }
export interface ActionCardData {
  id: string; group: "fail" | "rerun" | "person" | "housekeeping"; tone: string; title: string; why: string[];
  owner: string; person_only: boolean; analysis?: string; changes?: string[]; requirements?: string[];
  affects: { id: string; label: string; link: string }[]; primary: ActionBtn; secondary: ActionBtn[];
}

export const GROUP_TITLE: Record<string, [string, string]> = {
  fail: ["Requirements not met", "Fix the design or change the requirement. These come first."],
  rerun: ["Out-of-date evidence", "Re-run these so the requirements they prove can be trusted again."],
  person: ["Waiting on a person", "Only a person can do these. Agents can prepare, not approve."],
  housekeeping: ["Housekeeping", "Small gaps in the record. Not blocking, but worth closing."],
};

/** One card: what to do, why, who, and one obvious button. */
export function ActionCard({ c, n, primaryCta = true }: { c: ActionCardData; n: number; primaryCta?: boolean }) {
  const [open, setOpen] = useState<ActionBtn["action"] | null>(null);
  const [showChanges, setShowChanges] = useState(false);
  const click = (b: ActionBtn) => {
    if (b.href) { navigate(b.href); return; }
    if (b.action === "changes") { setShowChanges((x) => !x); return; }
    setOpen(b.action ?? null);
  };
  return (
    <article className={`act act-${c.tone}`} id={c.id}>
      <div className="act-n num" aria-hidden="true">{n}</div>
      <div className="act-body">
        <h3 className="act-title">{c.title}</h3>
        <ul className="act-why">{(c.why ?? []).map((w, i) => <li key={i}>{w}</li>)}</ul>
        {showChanges && c.changes && c.changes.length > 0 && (
          <div className="act-changes">
            <b>Everything that changed since its last run, with file names</b>
            <ul>{c.changes.map((x, i) => <li key={i}>{x}</li>)}</ul>
            {c.analysis && <Link to={`/analyses/${enc(c.analysis)}`} className="small">Open the analysis for the full input list</Link>}
          </div>
        )}
        <div className="act-meta">
          <span><span className="faint">Who:</span> {c.owner}{c.person_only && <span className="tag accent person-only" title="Agents can't do this">person only</span>}</span>
          {(c.affects?.length ?? 0) > 0 && (
            <span className="act-affects"><span className="faint">Affects:</span> {c.affects.slice(0, 6).map((a, i) => (
              <span key={a.id}>{i > 0 && ", "}<Link to={a.link}>{a.label}</Link></span>
            ))}{c.affects.length > 6 && ` and ${c.affects.length - 6} more`}</span>
          )}
        </div>
      </div>
      <div className="act-btns">
        <button type="button" className={`btn ${primaryCta ? "primary" : "accent-outline"}`} onClick={() => click(c.primary)}>{c.primary.label}</button>
        {(c.secondary ?? []).map((b) => (
          <button type="button" key={b.label} className="btn" onClick={() => click(b)}>{b.action === "changes" && showChanges ? "Hide changes" : b.label}</button>
        ))}
      </div>
      {open === "plan" && <PlanDialog focus={c.analysis} onClose={() => setOpen(null)} />}
      {open === "record" && <RecordDialog analysis={c.analysis ?? ""} onClose={() => setOpen(null)} />}
      {open === "confirm" && <ConfirmDialog ids={c.requirements ?? []} onClose={() => setOpen(null)} />}
      {open === "change" && <ChangeDialog ids={c.requirements ?? []} onClose={() => setOpen(null)} />}
    </article>
  );
}

// ---------------------------------------------------------------- plan a re-run
export function PlanDialog({ focus, onClose }: { focus?: string; onClose: () => void }) {
  const L = useLabels();
  const toast = useToast();
  const acting = useActing();
  const [plan, setPlan] = useState<PlanItem[] | null>(null);
  const [loadErr, setLoadErr] = useState<string | null>(null);
  const [done, setDone] = useState<RunSummary[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [record, setRecord] = useState<string | null>(null);

  useEffect(() => {
    const ctrl = new AbortController();
    setLoadErr(null);
    post<{ plan: PlanItem[] }>("/rerun", { yes: false }, { signal: ctrl.signal }).then(
      (r) => { if (!ctrl.signal.aborted) setPlan(r.plan ?? []); },
      (e: unknown) => {
        if (!ctrl.signal.aborted && !isAbortError(e)) {
          const msg = e instanceof Error ? e.message : String(e);
          setLoadErr(msg);
          toast(msg, true);
        }
      },
    );
    return () => ctrl.abort();
  }, [toast]);

  const auto = (plan ?? []).filter((p) => !p.manual);
  const runAll = async () => {
    const reviewed = auto.map((p) => p.name);
    if (reviewed.length === 0) return;
    setBusy(true);
    try {
      const res = await executeVerifiedRerun(reviewed);
      if (res.drifted) {
        setPlan(res.plan);
        toast("Re-run plan changed since preview; review the updated plan before confirming.", true);
        return;
      }
      setDone(res.runs);
      toast(`Re-ran ${plural(res.runs.length, "analysis", "analyses")}`);
      changed();
    } catch (e) {
      toast((e as Error).message, true);
    } finally {
      setBusy(false);
    }
  };
  if (record) return <RecordDialog analysis={record} onClose={() => setRecord(null)} />;
  return (
    <Dialog title={done ? "Re-run finished" : "Plan the re-run"} onClose={onClose} wide
      footer={done ? <button type="button" className="btn primary" onClick={onClose}>Close</button> : (
        <>
          <span className="faint small foot-note">{auto.length ? <>Runs as <b>{acting.label}</b> at low CPU priority.</> : "Every step here is run outside Datum."}</span>
          <button type="button" className="btn" onClick={onClose}>Close</button>
          {auto.length > 0 && <button type="button" className="btn primary" disabled={busy || !!acting.problem} onClick={runAll}>{busy ? "Running…" : `Run the ${plural(auto.length, "automatic step")}`}</button>}
        </>
      )}>
      {loadErr ? <div className="banner err" role="alert">{loadErr}</div>
        : plan === null ? <p className="muted">Working out the order…</p> : done ? (
        <ol className="plan-list">{done.map((r) => <li key={r.id}><b>{aLabel(L, r.analysis)}</b> recorded a new result. <Link to={`/runs/${enc(r.id)}`} className="small">details</Link></li>)}</ol>
      ) : plan.length === 0 ? <p>Nothing needs a re-run.</p> : (
        <>
          <p className="muted">In this order: each step uses results from the steps before it. Nothing runs until you say so.</p>
          <ol className="plan-list">
            {plan.map((p) => (
              <li key={p.name} className={p.name === focus ? "focus" : ""}>
                <div className="pl-row">
                  <b>{aLabel(L, p.name)}</b>
                  <span className={`tag ${p.manual ? "neutral" : "accent"}`}>{p.manual ? "run outside Datum" : "runs here"}</span>
                  {p.manual && <button type="button" className="btn small" onClick={() => setRecord(p.name)}>Record its result</button>}
                </div>
                {(p.why?.length ?? 0) > 0 && <div className="faint small">{p.status === "upstream" ? "Waiting on an earlier step." : p.why.slice(0, 2).join("; ")}</div>}
              </li>
            ))}
          </ol>
        </>
      )}
    </Dialog>
  );
}

// ---------------------------------------------------------------- record a result
interface AnalysisInfo { name: string; title: string; produces: string[]; consumes: string[]; files: string[]; latest_outputs: { name: string; value: Value; unit: string }[] }

function toB64(buf: ArrayBuffer): string {
  let s = "";
  const b = new Uint8Array(buf);
  for (let i = 0; i < b.length; i += 0x8000) s += String.fromCharCode(...b.subarray(i, i + 0x8000));
  return btoa(s);
}

export function RecordDialog({ analysis: initial, onClose }: { analysis: string; onClose: () => void }) {
  const L = useLabels();
  const toast = useToast();
  const acting = useActing();
  const [name, setName] = useState(initial || Object.keys(L?.analyses ?? {})[0] || "");
  const [info, setInfo] = useState<AnalysisInfo | null>(null);
  const [vals, setVals] = useState<Record<string, string>>({});
  const [current, setCurrent] = useState(true);
  const [notes, setNotes] = useState("");
  const [file, setFile] = useState<{ name: string; b64: string; size: number; stanza: boolean } | null>(null);
  const [drag, setDrag] = useState(false);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<{ run: RunSummary; warnings: string[]; status: string } | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => { mountedRef.current = false; };
  }, []);

  useEffect(() => {
    if (!name) return;
    const ctrl = new AbortController();
    setInfo(null);
    setVals({});
    get<AnalysisInfo>(`/analyses/${enc(name)}`, { signal: ctrl.signal }).then(
      (d) => { if (!ctrl.signal.aborted) setInfo(d); },
      (e: unknown) => {
        if (!ctrl.signal.aborted && !isAbortError(e)) {
          toast(e instanceof Error ? e.message : String(e), true);
        }
      },
    );
    return () => ctrl.abort();
  }, [name, toast]);

  const last = useMemo(() => Object.fromEntries((info?.latest_outputs ?? []).map((o) => [o.name, o.value])), [info]);

  const take = async (f: File) => {
    if (f.size > MAX_UPLOAD_BYTES) {
      toast("File exceeds the 25 MB limit; record via `datum record` instead.", true);
      return;
    }
    try {
      const buf = await f.arrayBuffer();
      if (!mountedRef.current) return;
      const safeName = (f.name.split(/[\\/]/).pop() || "upload").slice(0, 200);
      let stanza = false;
      if (safeName.toLowerCase().endsWith(".json")) {
        try {
          const j = JSON.parse(new TextDecoder().decode(buf));
          if (j && typeof j === "object" && j.outputs) {
            if (typeof j.analysis === "string" && j.analysis && j.analysis !== name) {
              toast(`This datum.run.json belongs to "${j.analysis}", not "${name}".`, true);
              return;
            }
            stanza = true;
            const v: Record<string, string> = {};
            for (const [k, x] of Object.entries(j.outputs as Record<string, Value>)) v[k] = String(x);
            setVals((o) => ({ ...o, ...v }));
          }
        } catch { /* not JSON: kept as an attachment */ }
      }
      setFile({ name: safeName, b64: toB64(buf), size: f.size, stanza });
    } catch (e) {
      if (mountedRef.current) {
        toast(`Could not read file: ${e instanceof Error ? e.message : String(e)}`, true);
      }
    }
  };

  const invalidFields = Object.entries(vals).filter(([, v]) => isNonFiniteLiteral(v)).map(([k]) => k);
  const outputs: Record<string, Value> = {};
  for (const [k, v] of Object.entries(vals)) {
    if (v.trim() !== "" && !isNonFiniteLiteral(v)) {
      outputs[k] = parseInputValue(v);
    }
  }
  const canSave = !!info && !acting.problem && invalidFields.length === 0 && (Object.keys(outputs).length > 0 || !!file?.stanza);

  const save = async () => {
    setBusy(true);
    try {
      const r = await post<{ run: RunSummary; warnings: string[]; status: string }>(`/analyses/${enc(name)}/record`, {
        outputs, used_current_inputs: current, notes, file_name: file?.name ?? null, file_b64: file?.b64 ?? null });
      setResult(r); changed(); toast(`Recorded a new ${aLabel(L, name)} result`);
    } catch (e) { toast((e as ApiError).message, true); } finally { setBusy(false); }
  };
  if (result) {
    return (
      <Dialog title="Result recorded" onClose={onClose} footer={<>
        <Link to={`/runs/${enc(result.run.id)}`} className="btn" onClick={onClose}>See the run</Link>
        <button type="button" className="btn primary" onClick={() => { onClose(); navigate("/"); }}>Back to what to do next</button></>}>
        <p><b>{aLabel(L, name)}</b> is now <b>{result.status === "ok" ? "up to date" : result.status === "upstream" ? "waiting on an earlier re-run" : result.status.replace("_", " ")}</b>.</p>
        <ul className="act-why">{Object.entries(result.run.outputs ?? {}).slice(0, 8).map(([k, v]) => <li key={k}>{pLabel(L, k)}: <b>{fmtQ(v, L?.params[k]?.unit)}</b></li>)}</ul>
        {(result.warnings?.length ?? 0) > 0 && <div className="note warn small">{result.warnings.map((w, i) => <div key={`${w}:${i}`}>{w}</div>)}</div>}
      </Dialog>
    );
  }
  return (
    <Dialog title="Record a new result" onClose={onClose} wide footer={<>
      <span className="faint small foot-note">Nothing is overwritten: this adds a run with today's date.</span>
      <button type="button" className="btn" onClick={onClose}>Cancel</button>
      <button type="button" className="btn primary" disabled={!canSave || busy} onClick={save}>{busy ? "Saving…" : "Record result"}</button></>}>
      <div className="form">
        <label className="field"><span>Which analysis</span>
          <select className="select" value={name} onChange={(e) => { setName(e.target.value); setFile(null); }}>
            {Object.entries(L?.analyses ?? {}).map(([id, a]) => <option key={id} value={id}>{a.label}</option>)}
          </select>
        </label>
        <div className={`drop${drag ? " on" : ""}`} onDragOver={(e) => { e.preventDefault(); setDrag(true); }} onDragLeave={() => setDrag(false)}
          onDrop={(e) => { e.preventDefault(); setDrag(false); const f = e.dataTransfer.files[0]; if (f) void take(f); }}
          onClick={() => input.current?.click()}
          onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); input.current?.click(); } }}
          role="button" tabIndex={0} aria-label="Drop result file or choose file">
          <input ref={input} type="file" hidden onChange={(e) => { const f = e.target.files?.[0]; if (f) void take(f); }} />
          {file ? <><b>{file.name}</b> <span className="faint num">({Math.round(file.size / 1024)} kB)</span>
            <div className="small">{file.stanza ? "Datum run file: its values and inputs will be recorded as written." : "Kept with the run as its result file, with its hash."}</div></>
            : <><b>Drop the result file here</b> <span className="faint">or click to choose (optional)</span>
              <div className="small faint">A <span className="num">datum.run.json</span> fills in everything; any other file (report, CSV, log) is attached as proof.</div></>}
        </div>
        {info && !file?.stanza && (
          <>
            <div className="field"><span>The results</span>
              <table className="mini-form">
                <thead><tr><th>Value</th><th>New result</th><th className="faint">Last time</th></tr></thead>
                <tbody>{info.produces.map((p) => {
                  const raw = vals[p] ?? "";
                  const bad = isNonFiniteLiteral(raw);
                  return (
                    <tr key={p}>
                      <td>{pLabel(L, p)}</td>
                      <td>
                        <input
                          className="input num"
                          inputMode="decimal"
                          value={raw}
                          aria-invalid={bad}
                          aria-label={`New result for ${pLabel(L, p)}`}
                          placeholder="—"
                          onChange={(e) => setVals((o) => ({ ...o, [p]: e.target.value }))}
                        />{" "}
                        <span className="faint small">{L?.params[p]?.unit}</span>
                      </td>
                      <td className="faint small num">{p in last ? fmtQ(last[p], L?.params[p]?.unit) : "–"}</td>
                    </tr>
                  );
                })}</tbody>
              </table>
              {invalidFields.length > 0 && <span className="err-text small">Enter finite numbers (not Infinity or NaN) for: {invalidFields.join(", ")}.</span>}
              <span className="faint small">Leave a box empty if this run did not produce it.</span>
            </div>
            <label className="check"><input type="checkbox" checked={current} onChange={(e) => setCurrent(e.target.checked)} />
              <span>This run used the current design: today's {plural(info.consumes.length, "input value")}{info.files.length ? ` and ${plural(info.files.length, "input file")}` : ""}.
                <span className="faint small"> Untick if it was run on older numbers; then it won't count as up to date.</span></span>
            </label>
          </>
        )}
        <label className="field"><span>Note (optional)</span>
          <input className="input" value={notes} onChange={(e) => setNotes(e.target.value)} placeholder="e.g. re-run after the battery mass update" />
        </label>
      </div>
    </Dialog>
  );
}

// ---------------------------------------------------------------- thresholds: confirm or change
export function ConfirmDialog({ ids, onClose }: { ids: string[]; onClose: () => void }) {
  const L = useLabels();
  const toast = useToast();
  const acting = useActing();
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const go = async () => {
    setBusy(true);
    const done: string[] = [];
    try {
      for (const id of ids) {
        await post(`/requirements/${enc(id)}/confirm`, { note });
        done.push(id);
      }
      toast(`Confirmed ${plural(ids.length, "threshold")}`);
      changed();
      onClose();
    } catch (e) {
      if (done.length > 0) {
        changed();
        toast(`Confirmed ${done.join(", ")} before failing: ${(e as Error).message}`, true);
      } else {
        toast((e as Error).message, true);
      }
    } finally {
      setBusy(false);
    }
  };
  return (
    <Dialog title="Confirm the assumed thresholds" onClose={onClose} footer={<>
      <button type="button" className="btn" onClick={onClose}>Cancel</button>
      <button type="button" className="btn primary" disabled={busy || ids.length === 0 || !acting.human || !!acting.problem} onClick={go}>Confirm {plural(ids.length, "threshold")}</button></>}>
      <p>You are confirming these as the agreed thresholds. This is recorded with your name and today's date.</p>
      <ul className="act-why">{ids.map((id) => <li key={id}><b>{rLabel(L, id)}</b> <span className="faint">({L?.requirements[id]?.provisional})</span></li>)}</ul>
      <label className="field"><span>Note (optional)</span><input className="input" value={note} onChange={(e) => setNote(e.target.value)} placeholder="e.g. agreed with the customer on the 3 Dec call" /></label>
      {(!acting.human || !!acting.problem) && <HumanOnlyNote action="Confirming a threshold" />}
    </Dialog>
  );
}

export function ChangeDialog({ ids, onClose }: { ids: string[]; onClose: () => void }) {
  const L = useLabels();
  const toast = useToast();
  const acting = useActing();
  const [id, setId] = useState(ids[0] ?? "");
  const [value, setValue] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const nonFinite = isNonFiniteLiteral(value);
  const go = async () => {
    const trimmed = value.trim();
    if (!id || !trimmed || isNonFiniteLiteral(trimmed)) return;
    setBusy(true);
    try {
      const t = trimmed.startsWith("param:") ? trimmed : parseInputValue(trimmed);
      await post(`/requirements/${enc(id)}/threshold`, { threshold: t, note });
      toast("Threshold changed");
      changed();
      onClose();
    } catch (e) {
      toast((e as Error).message, true);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Dialog title="Change a threshold" onClose={onClose} footer={<>
      <button type="button" className="btn" onClick={onClose}>Cancel</button>
      <button type="button" className="btn primary" disabled={busy || !id || !value.trim() || nonFinite || !acting.human || !!acting.problem} onClick={go}>Change threshold</button></>}>
      <div className="form">
        <label className="field"><span>Requirement</span>
          <select className="select" value={id} onChange={(e) => setId(e.target.value)}>{ids.map((x) => <option key={x} value={x}>{rLabel(L, x)}</option>)}</select>
        </label>
        <label className="field"><span>New threshold</span>
          <input className="input num" value={value} aria-invalid={nonFinite} onChange={(e) => setValue(e.target.value)} placeholder="a number, or param:<id> to compare with another value" />
          {nonFinite && <span className="err-text small">Enter a finite number or param:&lt;id&gt;.</span>}
        </label>
        <label className="field"><span>Why (recorded with the requirement)</span><input className="input" value={note} onChange={(e) => setNote(e.target.value)} /></label>
      </div>
      {(!acting.human || !!acting.problem) && <HumanOnlyNote action="Changing a threshold" />}
    </Dialog>
  );
}
