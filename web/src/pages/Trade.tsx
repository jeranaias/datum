import { useApi } from "../api";
import { Link, enc, setQuery, useLocation } from "../router";
import { date, fmt, signed } from "../format";
import type { Summary, Trade } from "../types";
import { Chip, Empty, ErrorBox, PageHead, Panel, Skeleton, Stats, Tag } from "../components/ui";
import { MarginBar } from "../components/charts";

function Picker({ label, value, onChange, issues, variants }: { label: string; value: string; onChange: (v: string) => void; issues: string[]; variants: string[] }) {
  return (
    <label className="picker">
      <span className="pk-l">{label}</span>
      <select className="select" value={value} onChange={(e) => onChange(e.target.value)}>
        <optgroup label="Issues (frozen)">{issues.map((i) => <option key={i} value={`issue:${i}`}>Issue {i}</option>)}</optgroup>
        <optgroup label="Variants (now)">{variants.map((v) => <option key={v} value={`variant:${v}`}>Variant {v}</option>)}</optgroup>
      </select>
    </label>
  );
}

export function TradePage() {
  const summary = useApi<Summary>("/summary");
  const { query } = useLocation();
  const project = summary.data?.project;
  const issues = project?.issues ?? [];
  const variants = project?.variants ?? [];
  const a = query.get("a") ?? (issues.length ? `issue:${issues[issues.length - 1]}` : variants[0] ? `variant:${variants[0]}` : "");
  const b = query.get("b") ?? (variants.length > 1 ? `variant:${variants[1]}` : variants[0] ? `variant:${variants[0]}` : "");
  const trade = useApi<Trade>(a && b ? `/trade?a=${enc(a)}&b=${enc(b)}` : null);
  if (summary.error && !summary.data) return <div className="page"><ErrorBox error={summary.error} /></div>;
  if (!project) return <div className="page"><Skeleton /></div>;
  const t = trade.data;
  const better = t ? t.rows.filter((r) => r.better === "b").length : 0;
  const worse = t ? t.rows.filter((r) => r.better === "a").length : 0;
  return (
    <div className="page">
      <PageHead title="Trade view" sub="Two configurations side by side against the requirements: a frozen issue, or a variant evaluated from its own latest runs."
        right={t && <Stats items={[{ v: better, l: `${t.b.name} better`, tone: better ? "ok" : "" }, { v: worse, l: `${t.b.name} worse`, tone: worse ? "warn" : "" }, { v: t.params.length, l: "Inputs differ", tone: "accent" }]} />} />
      <div className="trade-pick card">
        <Picker label="A" value={a} onChange={(v) => setQuery("a", v)} issues={issues} variants={variants} />
        <button className="btn ghost swap" title="Swap A and B" onClick={() => { setQuery("a", b); setQuery("b", a); }}>⇄</button>
        <Picker label="B" value={b} onChange={(v) => setQuery("b", v)} issues={issues} variants={variants} />
        {t && <span className="faint small trade-note">{t.a.time ? `A frozen ${date(t.a.time, false)}` : "A evaluated now"} · {t.b.time ? `B frozen ${date(t.b.time, false)}` : "B evaluated now"}</span>}
      </div>
      {trade.error && <ErrorBox error={trade.error} />}
      {!t ? <Skeleton /> : (
        <>
          <Panel title="Requirements" pad={false}>
            <div className="tablewrap">
              <table className="grid trade">
                <thead><tr>
                  <th>Requirement</th><th>Criterion</th>
                  <th className="r col-a">{t.a.label}</th><th className="col-a">status</th>
                  <th className="r col-b">{t.b.label}</th><th className="col-b">status</th>
                  <th className="r">Δ (B − A)</th><th className="mcol">A ▸ B against threshold</th>
                </tr></thead>
                <tbody>
                  {t.rows.map((r) => (
                    <tr key={r.id}>
                      <td><Link to={`/requirements/${enc(r.id)}`} className="num strong">{r.id}</Link> <span className="muted">{r.title}</span></td>
                      <td className="num faint">{r.describe}</td>
                      <td className="r num col-a">{fmt(r.a.value)} <span className="unit">{r.a.value !== null ? r.unit : ""}</span></td>
                      <td className="col-a"><Chip status={r.a.status} small /></td>
                      <td className="r num col-b">{fmt(r.b.value)} <span className="unit">{r.b.value !== null ? r.unit : ""}</span></td>
                      <td className="col-b"><Chip status={r.b.status} small /></td>
                      <td className={`r num delta ${r.better === "b" ? "better" : r.better === "a" ? "worse" : ""}`}>
                        {r.delta !== null ? <>{r.better === "b" ? "▲ " : r.better === "a" ? "▼ " : ""}{signed(r.delta)}</> : "–"}
                      </td>
                      <td className="mcol pair">
                        <MarginBar value={r.a.value} threshold={r.threshold} band={0} op={r.op} status={r.a.status} />
                        <MarginBar value={r.b.value} threshold={r.threshold} band={0} op={r.op} status={r.b.status} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Panel>
          <Panel title="Inputs and outputs that differ" pad={false}>
            {t.params.length === 0 ? <Empty title="Identical parameters" /> : (
              <table className="grid">
                <thead><tr><th>Parameter</th><th>Owner</th><th className="r">A</th><th className="r">B</th><th className="r">Δ</th></tr></thead>
                <tbody>
                  {t.params.map((p) => (
                    <tr key={p.id}>
                      <td><Link to={`/parameters/${enc(p.id)}`} className="num strong">{p.id}</Link></td>
                      <td>{p.owner === "input" ? <Tag tone="accent">input</Tag> : <span className="num faint">{p.owner}</span>}</td>
                      <td className="r num">{fmt(p.a)} <span className="unit">{p.unit}</span></td>
                      <td className="r num">{fmt(p.b)} <span className="unit">{p.unit}</span></td>
                      <td className="r num">{signed(p.delta)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </Panel>
        </>
      )}
    </div>
  );
}
