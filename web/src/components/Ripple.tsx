// "Change one number, watch it ripple": shown on the Graph page as an explainer, not on the home page.
// The right side is the path only (changed value -> analyses -> requirements), at a legible size, with
// anything past the first few folded into "+N".
import { Link, enc } from "../router";
import { date, fmt, plural } from "../format";
import type { Ripple, ReqRow } from "../types";
import { aLabel, fmtQ, pLabel, rLabel, useLabels, Word } from "../human";

const SHOW = 5;

function Col({ k, items, more, d }: { k: string; items: React.ReactNode[]; more: number; d: number }) {
  return (
    <div className="rp-col" style={{ ["--d" as string]: d }}>
      <div className="rp-k">{k}</div>
      {items}
      {more > 0 && <div className="rp-node rp-more">+{more} more</div>}
    </div>
  );
}

export function RipplePath({ r, reqs }: { r: Ripple; reqs: ReqRow[] }) {
  const L = useLabels();
  const status = Object.fromEntries(reqs.map((q) => [q.id, q.status]));
  const an = [...r.analyses].sort((a, b) => (r.depth[`a:${a}`] ?? 0) - (r.depth[`a:${b}`] ?? 0));
  const rq = [...r.requirements].sort();
  return (
    <div className="rp" aria-label={`Ripple from ${r.id} through ${r.analyses.length} analyses to ${r.requirements.length} requirements`}>
      <Col k="changed" d={0} more={0} items={[
        <Link key="c" to={r.kind === "param" ? `/parameters/${enc(r.id)}` : "/stale"} className="rp-node rp-origin">
          <b>{r.kind === "param" ? pLabel(L, r.id) : r.id.split("/").pop()}</b>
          {r.kind === "param" && <span className="num">{fmtQ(r.from as number, r.unit)} → {fmtQ(r.to as number, r.unit)}</span>}
        </Link>,
      ]} />
      <div className="rp-arrow" aria-hidden="true" />
      <Col k={r.state === "live" ? "needs re-run" : "re-ran"} d={1} more={Math.max(0, an.length - SHOW)} items={an.slice(0, SHOW).map((a) => (
        <Link key={a} to={`/analyses/${enc(a)}`} className="rp-node rp-an">{aLabel(L, a)}</Link>
      ))} />
      <div className="rp-arrow" aria-hidden="true" />
      <Col k={r.state === "live" ? "evidence out of date" : "checked"} d={2} more={Math.max(0, rq.length - SHOW)} items={rq.slice(0, SHOW).map((q) => (
        <Link key={q} to={`/requirements/${enc(q)}`} className="rp-node rp-rq"><span>{rLabel(L, q)}</span>{status[q] && <Word of="req" status={status[q]} small />}</Link>
      ))} />
    </div>
  );
}

export function RippleHero({ r, reqs }: { r: Ripple; reqs: ReqRow[] }) {
  const L = useLabels();
  const live = r.state === "live";
  const who = r.actor?.replace(/^(person|agent):/, "");
  const what = r.kind === "param" ? pLabel(L, r.id) : r.id.split("/").pop();
  return (
    <section className={`hero ${live ? "live" : "resolved"}`}>
      <div className="hero-story">
        <div className="hero-eyebrow">
          <span className="pulse-dot" />
          {live ? "How one change spreads" : "Last change, already re-run"}
          {r.time && <span className="faint"> · {who ? `${who}, ` : ""}{date(r.time)}</span>}
        </div>
        <p className="hero-sentence">
          {r.kind === "param"
            ? <><b>{what}</b> changed from <b className="num">{fmtQ(r.from as number, r.unit)}</b> to <b className="num">{fmtQ(r.to as number, r.unit)}</b>. </>
            : <>The file <b>{what}</b> changed. </>}
          {live
            ? <>{plural(r.analyses.length, "analysis", "analyses")} now need a re-run, so the evidence for {plural(r.requirements.length, "requirement")} is out of date until they do.</>
            : <>{plural(r.analyses.length, "analysis", "analyses")} were re-run and {plural(r.requirements.length, "requirement")} re-checked.</>}
        </p>
        {r.note && <p className="hero-note">“{r.note}”</p>}
        <div className="hero-actions">
          {live && <Link to="/" className="btn primary">See what to do next</Link>}
          <Link to={`/graph?node=${enc(r.node)}`} className="btn">Show it in the full graph</Link>
          {r.others.length > 0 && <span className="faint small">also changed: {r.others.map((o) => (L?.params[o]?.label ?? o.split("/").pop())).join(", ")}</span>}
        </div>
        <span className="sr-only">{fmt(r.outputs.length)} results affected</span>
      </div>
      <div className="hero-graph"><RipplePath r={r} reqs={reqs} /></div>
    </section>
  );
}
