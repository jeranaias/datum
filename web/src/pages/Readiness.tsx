// One-screen 4-pillar release readiness view: Aircraft | Software & model | Drawings | Build & manufacturing.
import { useEffect, useMemo, useState } from "react";
import { useApi } from "../api";
import { Link, useLocation } from "../router";
import type { ReadinessData, ReadinessPillar, ReqRow } from "../types";
import { ErrorBox, Seg, Skeleton, Tag } from "../components/ui";
import { MarginBar } from "../components/charts";
import { PillarBar, PillarIcon } from "../components/PillarBar";
import { EvidenceDrawer } from "../components/EvidenceDrawer";
import { fmtQ, Word } from "../human";

function pillarBadge(p: ReadinessPillar): { label: string; tone: string } {
  const blockingFail =
    p.blocking_fail ?? p.requirements.filter((r) => r.status === "fail" && (r.gate ?? "block") === "block").length;
  if (blockingFail > 0) return { label: `${blockingFail} red`, tone: "err" };
  if (!p.ok) {
    if (p.counts.stale > 0) return { label: `${p.counts.stale} stale`, tone: "warn" };
    if (p.stale_analyses.length > 0) {
      return { label: `${p.stale_analyses.length} ${p.stale_analyses.length === 1 ? "run" : "runs"} stale`, tone: "warn" };
    }
    if (p.counts.unverified > 0) return { label: `${p.counts.unverified} unverified`, tone: "warn" };
    return { label: "blocked", tone: "warn" };
  }
  if (p.counts.total === 0) return { label: "0 checks", tone: "neutral" };
  if (p.counts.marginal > 0 || p.counts.fail > 0) {
    return { label: `${p.counts.pass + p.counts.marginal}/${p.counts.total} ready`, tone: "warn" };
  }
  return { label: `${p.counts.pass}/${p.counts.total} green`, tone: "ok" };
}

function PillarColumn({
  pillar,
  onlyIssues,
  selectedId,
  onSelect,
}: {
  pillar: ReadinessPillar;
  onlyIssues: boolean;
  selectedId: string | null;
  onSelect: (req: ReqRow, pillarLabel: string) => void;
}) {
  const badge = pillarBadge(pillar);
  const rows = useMemo(
    () => (onlyIssues ? pillar.requirements.filter((r) => r.status !== "pass") : pillar.requirements),
    [pillar.requirements, onlyIssues],
  );

  return (
    <section className={`pcol s-${pillar.ok ? "ok" : pillar.status}`} aria-label={pillar.label}>
      <header className="pcol-head">
        <div className="pcol-top">
          <span className={`pcol-icon t-${badge.tone}`}><PillarIcon id={pillar.id} /></span>
          <h2 className="pcol-title">{pillar.label}</h2>
          <span className={`pcol-pill t-${badge.tone} num`}>{badge.label}</span>
        </div>
        <PillarBar counts={pillar.counts} />
        <div className="pcol-counts num">
          <span className="ok-text">{pillar.counts.pass} pass</span>
          {pillar.counts.marginal > 0 && <span className="warn-text">{pillar.counts.marginal} marg</span>}
          {pillar.counts.fail > 0 && <span className="err-text">{pillar.counts.fail} fail</span>}
          {pillar.counts.stale > 0 && <span className="warn-text">{pillar.counts.stale} stale</span>}
          {pillar.counts.unverified > 0 && <span className="faint">{pillar.counts.unverified} unv</span>}
        </div>
      </header>

      {pillar.stale_analyses.length > 0 && (
        <div className="pcol-stale">
          <span className="warn-text strong">Stale checks:</span>{" "}
          {pillar.stale_analyses.map((a) => a.label).join(", ")}
        </div>
      )}

      <div className="pcol-list">
        {rows.length === 0 ? (
          <div className="pcol-empty">
            {onlyIssues ? "All checks in this pillar are green." : "No requirements assigned to this pillar yet."}
          </div>
        ) : (
          rows.map((r) => {
            const fails = r.failures ?? [];
            const isSel = selectedId === r.id;
            return (
              <button
                key={r.id}
                type="button"
                className={`pr-row s-${r.status}${isSel ? " sel" : ""}`}
                onClick={() => onSelect(r, pillar.label)}
              >
                <div className="pr-top">
                  <div className="pr-name">
                    <span className="pr-title">{r.title}</span>
                    <span className="pr-id num">{r.id}</span>
                    {r.waivable === false && <span className="pr-lock" title="Non-waivable hard gate">Hard gate</span>}
                    {r.gate && r.gate !== "block" && <span className="pr-gate" title="Advisory check (does not block release)">{r.gate}</span>}
                  </div>
                  <Word of="req" status={r.status} small />
                </div>

                <div className="pr-val-row">
                  <span className="pr-val num">{r.value !== null ? fmtQ(r.value, r.unit) : "–"}</span>
                  <span className="pr-thr num faint">
                    {r.expression ? `${r.op} ${r.threshold_ref ? r.threshold_ref : fmtQ(r.threshold, r.unit)}` : r.verification}
                  </span>
                </div>

                {r.expression && (
                  <MarginBar value={r.value} threshold={r.threshold} band={r.margin.band} op={r.op} status={r.status} />
                )}

                {fails.length > 0 && (
                  <div className="pr-fail-preview">{fails[0].text}{fails.length > 1 ? ` (+${fails.length - 1})` : ""}</div>
                )}

                {r.status !== "pass" && r.what_turns_green && (
                  <div className="pr-green">
                    <span className="pr-green-k">Turns green:</span> {r.what_turns_green}
                  </div>
                )}
              </button>
            );
          })
        )}
      </div>
    </section>
  );
}

export function Readiness() {
  const { data, error } = useApi<ReadinessData>("/readiness");
  const { query } = useLocation();
  const [filter, setFilter] = useState<"all" | "issues">("all");
  const [selected, setSelected] = useState<{ req: ReqRow; pillarLabel: string } | null>(null);
  const reqQuery = query.get("req");

  useEffect(() => {
    if (!data || !reqQuery) return;
    for (const pl of data.pillars) {
      const hit = pl.requirements.find((r) => r.id === reqQuery);
      if (hit) {
        setSelected({ req: hit, pillarLabel: pl.label });
        return;
      }
    }
  }, [data, reqQuery]);

  if (error && !data) {
    return (
      <div className="page">
        <ErrorBox error={error.includes("404") ? "The running Datum server does not expose /api/readiness yet. Restart it with Datum v2." : error} />
      </div>
    );
  }
  if (!data) return <div className="page"><Skeleton rows={8} /></div>;

  const p = data.project;
  const redPillars = data.counts.pillars_total - data.counts.pillars_green;
  const rc = data.counts.requirements;
  const totalReqs = (rc.pass || 0) + (rc.marginal || 0) + (rc.fail || 0) + (rc.stale || 0) + (rc.unverified || 0);
  const issueReqs = (rc.fail || 0) + (rc.stale || 0) + (rc.unverified || 0) + (rc.marginal || 0);
  const verdictLabel = data.ready
    ? `Ready to issue · ${data.counts.pillars_green}/${data.counts.pillars_total} pillars green`
    : `Blocked · ${redPillars}/${data.counts.pillars_total} pillars blocked`;

  return (
    <div className="page readiness-page">
      <header className="rg-bar">
        <div className="rg-left">
          <div className="rg-eyebrow">
            <span className="strong">{p.name}</span>
            <Tag tone="neutral">{p.working_issue && p.working_issue !== "draft" ? `Working ${p.working_issue}` : `Variant ${p.active_variant}`}</Tag>
            {p.current_issue && <span className="faint small num">Last record {p.current_issue}</span>}
          </div>
          <div className="rg-headline-row">
            <h1 className="rg-title">Release readiness</h1>
            <span className={`rg-verdict ${data.ready ? "ok" : "err"} num`}>
              <i aria-hidden="true" />
              {verdictLabel}
            </span>
            {data.counts.non_waivable > 0 && (
              <Tag tone="err">{data.counts.non_waivable} non-waivable</Tag>
            )}
          </div>
        </div>
        <div className="rg-controls">
          <Seg
            small
            value={filter}
            onChange={setFilter}
            options={[
              { v: "all", l: "All", n: totalReqs },
              { v: "issues", l: "Red & Stale", n: issueReqs },
            ]}
          />
          <Link to="/issues/freeze" className="btn primary">Freeze / Issue Revision →</Link>
        </div>
      </header>

      <div className="pillars-grid" role="region" aria-label="Four verification pillars">
        {data.pillars.map((pillar) => (
          <PillarColumn
            key={pillar.id}
            pillar={pillar}
            onlyIssues={filter === "issues"}
            selectedId={selected?.req.id ?? null}
            onSelect={(req, pillarLabel) => setSelected({ req, pillarLabel })}
          />
        ))}
      </div>

      <EvidenceDrawer
        req={selected?.req ?? null}
        pillarLabel={selected?.pillarLabel ?? ""}
        onClose={() => setSelected(null)}
      />
    </div>
  );
}
