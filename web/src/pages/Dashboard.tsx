// Home: a work queue. What state the design is in (one sentence), what to do next (prioritised cards with
// one obvious button each), the requirements at a glance, and what changed, in sentences.
import { useState } from "react";
import { useApi } from "../api";
import { Link, enc } from "../router";
import { date, plural } from "../format";
import type { Summary } from "../types";
import { ErrorBox, Panel, Skeleton } from "../components/ui";
import { MarginBar } from "../components/charts";
import { ActionCard, GROUP_TITLE, type ActionCardData } from "../components/Actions";
import { fmtQ, Word } from "../human";

interface Part { text: string; link: string; tone: string }
interface ChangeGroup { kind: string; actor: string; time: string; text: string; note: string; link: string; items: { time: string; text: string; link: string; ref: string }[] }
export interface Home {
  sentence: { ready: boolean; head: string; parts: Part[]; target: string;
    counts: { met: number; not_met: number; out_of_date: number; unknown: number; total: number; decisions: number; thresholds: number; reruns: number } };
  actions: ActionCardData[];
  changes: { since_issue: string | null; since_issue_time?: string; since: ChangeGroup[]; earlier: ChangeGroup[] };
}

function Sentence({ s }: { s: Home["sentence"] }) {
  return (
    <section className={`status-line ${s.ready ? "ready" : "not-ready"}`} aria-live="polite">
      <div className="sl-icon" aria-hidden="true">{s.ready ? "✓" : "!"}</div>
      <p className="sl-text">
        <b>{s.head}</b>{s.parts.length > 0 && ": "}
        {s.parts.map((p, i) => (
          <span key={i}>{i > 0 && (i === s.parts.length - 1 ? " and " : ", ")}<a href={p.link} className={`sl-part t-${p.tone}`}>{p.text}</a></span>
        ))}.
      </p>
    </section>
  );
}

const KIND_ICON: Record<string, string> = { param: "Δ", runs: "▶", decision: "§", issue: "◆", evidence: "✓" };

function Changes({ groups, empty }: { groups: ChangeGroup[]; empty: string }) {
  const [open, setOpen] = useState<Record<number, boolean>>({});
  if (groups.length === 0) return <p className="muted">{empty}</p>;
  return (
    <ol className="chg">
      {groups.map((g, i) => (
        <li key={i} className={`chg-i k-${g.kind}`}>
          <span className="chg-ic" aria-hidden="true">{KIND_ICON[g.kind] ?? "•"}</span>
          <div className="chg-b">
            <div className="chg-t">{g.items.length > 1
              ? <button className="link-btn chg-toggle" aria-expanded={!!open[i]} onClick={() => setOpen((o) => ({ ...o, [i]: !o[i] }))}>{g.text}</button>
              : <Link to={g.link}>{g.text}</Link>}</div>
            {g.note && <div className="chg-n muted">“{g.note}”</div>}
            {open[i] && (
              <ul className="chg-items">
                {g.items.map((x) => <li key={x.ref}><Link to={x.link}>{x.text}</Link> <span className="faint small num">{x.ref}</span></li>)}
              </ul>
            )}
          </div>
          <span className="chg-when faint" title={g.time}>{date(g.time)}</span>
        </li>
      ))}
    </ol>
  );
}

export function Dashboard() {
  const home = useApi<Home>("/home");
  const sum = useApi<Summary>("/summary");
  const [earlier, setEarlier] = useState(false);
  const err = home.error ?? sum.error;
  if (err && !home.data) return <div className="page"><ErrorBox error={err} /></div>;
  if (!home.data || !sum.data) return <div className="page"><Skeleton rows={10} /></div>;
  const h = home.data, s = sum.data;
  const groups = (["fail", "rerun", "person", "housekeeping"] as const).map((g) => [g, h.actions.filter((a) => a.group === g)] as const).filter(([, l]) => l.length);
  let n = 0;
  const c = h.sentence.counts;
  return (
    <div className="page home">
      <div className="home-head">
        <div>
          <div className="eyebrow">{s.project.name}{s.project.current_issue && <> · last issue <Link to={`/issues/${enc(s.project.current_issue)}`} className="num">{s.project.current_issue}</Link></>}</div>
          <h1 className="home-title">What to do next</h1>
        </div>
        <div className="home-score" title="Requirements met on up-to-date evidence">
          <b className="num">{c.met}</b><span>of {c.total} requirements met</span>
        </div>
      </div>
      <Sentence s={h.sentence} />

      <section className="queue" aria-label="Next actions">
        {groups.length === 0 && <div className="act act-ok"><div className="act-body"><h3 className="act-title">Nothing to do: every requirement is met on up-to-date evidence.</h3>
          <p className="muted">A person can sign off the next issue.</p></div><div className="act-btns"><Link to="/issues/freeze" className="btn primary">Sign off an issue</Link></div></div>}
        {groups.map(([g, list]) => (
          <div key={g} className="q-group" id={`group-${g}`}>
            <div className="q-head"><h2>{GROUP_TITLE[g][0]} <span className="q-n">{list.length}</span></h2><span className="faint">{GROUP_TITLE[g][1]}</span></div>
            {list.map((a) => <ActionCard key={a.id} c={a} n={++n} />)}
          </div>
        ))}
      </section>

      <div className="home-cols">
        <Panel title="Requirements" right={<Link to="/requirements" className="btn ghost small">All requirements</Link>}>
          <div className="req-list">
            {s.requirements.map((r) => (
              <Link key={r.id} to={`/requirements/${enc(r.id)}`} className="rq">
                <span className="rq-t">{r.title}{r.provisional && <span className="tag neutral small" title={r.provisional}>assumed threshold</span>}</span>
                <span className="rq-v num">{r.value !== null ? fmtQ(r.value, r.unit) : "–"}</span>
                <MarginBar value={r.value} threshold={r.threshold} band={r.margin.band} op={r.op} status={r.status} />
                <Word of="req" status={r.status} small />
              </Link>
            ))}
          </div>
        </Panel>
        <Panel title="What changed" right={<span className="faint small">newest first</span>}>
          {h.changes.since_issue && <h3 className="chg-h">Since issue {h.changes.since_issue}{h.changes.since_issue_time && <span className="faint"> ({date(h.changes.since_issue_time)})</span>}</h3>}
          <Changes groups={h.changes.since} empty={h.changes.since_issue ? `Nothing has changed since ${h.changes.since_issue}.` : "Nothing recorded yet."} />
          {h.changes.earlier.length > 0 && (
            <>
              <button className="link-btn chg-more" onClick={() => setEarlier((x) => !x)}>{earlier ? "Hide" : "Show"} {plural(h.changes.earlier.length, "earlier change")}{h.changes.since_issue ? ` (up to ${h.changes.since_issue})` : ""}</button>
              {earlier && <Changes groups={h.changes.earlier} empty="" />}
            </>
          )}
        </Panel>
      </div>
    </div>
  );
}
