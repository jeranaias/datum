// One-screen 4-pillar release readiness view: Aircraft | Software & model | Drawings | Build & manufacturing.
import { useMemo, useState } from "react";
import { useApi } from "../api";
import { Link, setQuery, useLocation } from "../router";
import { isNum } from "../format";
import type { ReadinessData, ReadinessPillar, ReqRow } from "../types";
import { ErrorBox, Seg, Skeleton, Tag } from "../components/ui";
import { MarginBar } from "../components/charts";
import { PillarBar, PillarIcon } from "../components/PillarBar";
import { EvidenceDrawer } from "../components/EvidenceDrawer";
import { fmtQ, Word } from "../human";

function normCounts(c: ReadinessPillar["counts"] | undefined) {
  const pass = c?.pass ?? 0;
  const marginal = c?.marginal ?? 0;
  const fail = c?.fail ?? 0;
  const stale = c?.stale ?? 0;
  const unverified = c?.unverified ?? 0;
  const total = c?.total ?? (pass + marginal + fail + stale + unverified);
  return { pass, marginal, fail, stale, unverified, total };
}

function pillarBadge(p: ReadinessPillar): { label: string; tone: string } {
  const c = normCounts(p.counts);
  const blockingFail =
    p.blocking_fail ?? p.requirements.filter((r) => r.status === "fail" && (r.gate ?? "block") === "block").length;
  if (blockingFail > 0) return { label: `${blockingFail} red`, tone: "err" };
  if (!p.ok) {
    if (c.stale > 0) return { label: `${c.stale} stale`, tone: "warn" };
    if (p.stale_analyses.length > 0) {
      return { label: `${p.stale_analyses.length} ${p.stale_analyses.length === 1 ? "run" : "runs"} stale`, tone: "warn" };
    }
    if (c.unverified > 0) return { label: `${c.unverified} unverified`, tone: "warn" };
    return { label: "blocked", tone: "warn" };
  }
  if (c.total === 0) return { label: "0 checks", tone: "neutral" };
  if (c.marginal > 0 || c.fail > 0) {
    return { label: `${c.pass + c.marginal}/${c.total} ready`, tone: "warn" };
  }
  return { label: `${c.pass}/${c.total} green`, tone: "ok" };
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
  onSelect: (req: ReqRow) => void;
}) {
  const badge = pillarBadge(pillar);
  const c = normCounts(pillar.counts);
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
        <PillarBar counts={c} />
        <div className="pcol-counts num">
          <span className="ok-text">{c.pass} pass</span>
          {c.marginal > 0 && <span className="warn-text">{c.marginal} marg</span>}
          {c.fail > 0 && <span className="err-text">{c.fail} fail</span>}
          {c.stale > 0 && <span className="warn-text">{c.stale} stale</span>}
          {c.unverified > 0 && <span className="faint">{c.unverified} unv</span>}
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
                aria-pressed={isSel}
                onClick={() => onSelect(r)}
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
                  <span className="pr-val num">{isNum(r.value) ? fmtQ(r.value, r.unit) : "–"}</span>
                  <span className="pr-thr num faint">
                    {r.expression ? `${r.op} ${r.threshold_ref ? r.threshold_ref : fmtQ(r.threshold, r.unit)}` : r.verification}
                  </span>
                </div>

                {r.expression && isNum(r.value) && isNum(r.threshold) && (
                  <MarginBar value={r.value} threshold={r.threshold} band={r.margin?.band ?? 0} op={r.op} status={r.status} />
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
  const reqQuery = query.get("req");

  const selected = useMemo(() => {
    if (!data || !reqQuery) return null;
    for (const pl of data.pillars) {
      const hit = pl.requirements.find((r) => r.id === reqQuery);
      if (hit) return { req: hit, pillarLabel: pl.label };
    }
    return null;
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
  const totalReqs = (rc.pass ?? 0) + (rc.marginal ?? 0) + (rc.fail ?? 0) + (rc.stale ?? 0) + (rc.unverified ?? 0);
  const issueReqs = (rc.fail ?? 0) + (rc.stale ?? 0) + (rc.unverified ?? 0) + (rc.marginal ?? 0);
  const verdictLabel = error
    ? `Refresh failed — cached readiness (${data.counts.pillars_green}/${data.counts.pillars_total} pillars)`
    : data.ready
      ? `Ready to issue · ${data.counts.pillars_green}/${data.counts.pillars_total} pillars green`
      : `Blocked · ${redPillars}/${data.counts.pillars_total} pillars blocked`;

  return (
    <div className="page readiness-page">
      {error && <ErrorBox error={`Refresh failed (${error}) — showing cached readiness state.`} />}
      <header className="rg-bar">
        <div className="rg-left">
          <div className="rg-eyebrow">
            <span className="strong">{p.name}</span>
            <Tag tone="neutral">{p.working_issue && p.working_issue !== "draft" ? `Working ${p.working_issue}` : `Variant ${p.active_variant}`}</Tag>
            {p.current_issue && <span className="faint small num">Last record {p.current_issue}</span>}
          </div>
          <div className="rg-headline-row">
            <h1 className="rg-title">Release readiness</h1>
            <span className={`rg-verdict ${error ? "err" : data.ready ? "ok" : "err"} num`}>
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
            label="Filter pillar requirements"
            value={filter}
            onChange={setFilter}
            options={[
              { v: "all", l: "All", n: totalReqs },
              { v: "issues", l: "Not green", n: issueReqs },
            ]}
          />
          <Link to="/issues/freeze" className="btn primary">Freeze / Issue Revision →</Link>
        </div>
      </header>

      <div
        className="pillars-grid"
        role="region"
        aria-label="Verification pillars"
        style={{ ["--pillar-cols" as string]: Math.min(Math.max(data.pillars.length, 1), 6) }}
      >
        {data.pillars.map((pillar) => (
          <PillarColumn
            key={pillar.id}
            pillar={pillar}
            onlyIssues={filter === "issues"}
            selectedId={selected?.req.id ?? null}
            onSelect={(req) => setQuery("req", req.id)}
          />
        ))}
      </div>

      <EvidenceDrawer
        req={selected?.req ?? null}
        pillarLabel={selected?.pillarLabel ?? ""}
        onClose={() => setQuery("req", null)}
      />
    </div>
  );
}
