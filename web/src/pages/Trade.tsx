import { useMemo } from "react";
import { useApi } from "../api";
import { Link, enc, setQuery, setQueryParams, useLocation } from "../router";
import { date, fmt, isNum, signed } from "../format";
import type { Summary, Trade } from "../types";
import { Chip, Empty, ErrorBox, PageHead, Panel, Skeleton, Stats, Tag } from "../components/ui";
import { MarginBar } from "../components/charts";

function Picker({ label, value, onChange, issues, variants }: { label: string; value: string; onChange: (v: string) => void; issues: string[]; variants: string[] }) {
  return (
    <label className="picker">
      <span className="pk-l">{label}</span>
      <select className="select" value={value} onChange={(e) => onChange(e.target.value)}>
        {issues.length > 0 && <optgroup label="Issues (frozen)">{issues.map((i) => <option key={i} value={`issue:${i}`}>Issue {i}</option>)}</optgroup>}
        {variants.length > 0 && <optgroup label="Variants (now)">{variants.map((v) => <option key={v} value={`variant:${v}`}>Variant {v}</option>)}</optgroup>}
      </select>
    </label>
  );
}

export function TradePage() {
  const summary = useApi<Summary>("/summary");
  const { query } = useLocation();
  const project = summary.data?.project;
  const issues = useMemo(() => project?.issues ?? [], [project?.issues]);
  const variants = useMemo(() => project?.variants ?? [], [project?.variants]);
  const validRefs = useMemo(
    () => new Set([...issues.map((i) => `issue:${i}`), ...variants.map((v) => `variant:${v}`)]),
    [issues, variants],
  );
  const defaultA = issues.length ? `issue:${issues[issues.length - 1]}` : variants[0] ? `variant:${variants[0]}` : "";
  const defaultB = variants.length > 1 ? `variant:${variants[1]}` : variants[0] ? `variant:${variants[0]}` : issues[0] ? `issue:${issues[0]}` : "";
  const rawA = query.get("a");
  const rawB = query.get("b");
  const a = rawA && validRefs.has(rawA) ? rawA : defaultA;
  const b = rawB && validRefs.has(rawB) ? rawB : defaultB;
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
      {(!a || !b) ? (
        <div className="card"><Empty title="Pick two configurations">Add at least one variant or frozen issue to compare.</Empty></div>
      ) : (
        <>
          <div className="trade-pick card">
            <Picker label="A" value={a} onChange={(v) => setQuery("a", v)} issues={issues} variants={variants} />
            <button type="button" className="btn ghost swap" title="Swap A and B" aria-label="Swap A and B" onClick={() => setQueryParams({ a: b, b: a })}>⇄</button>
            <Picker label="B" value={b} onChange={(v) => setQuery("b", v)} issues={issues} variants={variants} />
            {t && <span className="faint small trade-note">{t.a.time ? `A frozen ${date(t.a.time, false)}` : "A evaluated now"} · {t.b.time ? `B frozen ${date(t.b.time, false)}` : "B evaluated now"}</span>}
          </div>
          {trade.error && <ErrorBox error={trade.error} />}
          {!trade.error && !t ? <Skeleton /> : t ? (
            <>
              <Panel title="Requirements" pad={false}>
                {t.rows.length === 0 ? <Empty title="No requirements" /> : (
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
                            <td className="r num col-a">{fmt(r.a.value)} <span className="unit">{isNum(r.a.value) ? r.unit : ""}</span></td>
                            <td className="col-a"><Chip status={r.a.status} small /></td>
                            <td className="r num col-b">{fmt(r.b.value)} <span className="unit">{isNum(r.b.value) ? r.unit : ""}</span></td>
                            <td className="col-b"><Chip status={r.b.status} small /></td>
                            <td className={`r num delta ${r.better === "b" ? "better" : r.better === "a" ? "worse" : ""}`}>
                              {isNum(r.delta) ? <>{r.better === "b" ? "▲ " : r.better === "a" ? "▼ " : ""}{signed(r.delta)}</> : "–"}
                            </td>
                            <td className="mcol pair">
                              <MarginBar value={r.a.value} threshold={r.threshold} band={r.margin?.band ?? 0} op={r.op} status={r.a.status} />
                              <MarginBar value={r.b.value} threshold={r.threshold} band={r.margin?.band ?? 0} op={r.op} status={r.b.status} />
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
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
                          <td className="r num">{fmt(p.a)} {isNum(p.a) && p.unit && <span className="unit">{p.unit}</span>}</td>
                          <td className="r num">{fmt(p.b)} {isNum(p.b) && p.unit && <span className="unit">{p.unit}</span>}</td>
                          <td className="r num">{signed(p.delta)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </Panel>
            </>
          ) : null}
        </>
      )}
    </div>
  );
}
