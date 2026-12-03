// Provenance chain: Requirement -> Analysis run -> Input parameters & files -> Frozen issue.
// Used on both the Dashboard (for live interactive tracing) and RequirementDetail.
import { Link, enc } from "../router";
import { date, fmt } from "../format";
import type { ChainLink, Evidence, ReqRow } from "../types";
import { ActorTag, Chip, Empty, Tag } from "./ui";
import { aLabel, fLabel, fmtQ, pLabel, useLabels, Word } from "../human";

interface Props {
  req: ReqRow;
  chain: ChainLink[];
  evidence?: Evidence[];
  compact?: boolean;
}

export function EvidenceChain({ req, chain, evidence = [], compact = false }: Props) {
  const L = useLabels();
  if (chain.length === 0 && evidence.length === 0) {
    return <Empty title="No evidence yet">Attach a test report or record a run that produces this value.</Empty>;
  }
  return (
    <div className={`evchain${compact ? " compact" : ""}`}>
      {chain.length > 0 && (
        <div className="chain" aria-label={`Evidence chain for ${req.title}`}>
          <div className="ch-col">
            <Link to={`/requirements/${enc(req.id)}`} className={`ch-node req t-${req.status}`}>
              <span className="ch-k">1 · Requirement</span>
              <b>{req.title}</b>
              <span className="num">{fmtQ(req.value, req.unit)} <span className="faint">({req.id})</span></span>
              <Word of="req" status={req.status} small />
            </Link>
          </div>
          <div className="ch-links">
            {chain.map((c) => {
              const issues = c.issues ?? [];
              const paramName = c.param_label || pLabel(L, c.param);
              const ownerName = c.owner_label || aLabel(L, c.owner);
              const fileInputs = c.inputs.filter((i) => i.kind === "file");
              const paramInputs = c.inputs.filter((i) => i.kind !== "file");
              const orderedInputs = [...fileInputs, ...paramInputs];
              return (
                <div key={c.param} className="ch-row">
                  <div className="ch-arrow" aria-hidden="true" />
                  {c.run ? (
                    <Link to={`/runs/${enc(c.run.id)}`} className={`ch-node run t-${c.status}`}>
                      <span className="ch-k">2 · Analysis run</span>
                      <b>{ownerName}</b>
                      <span className="num small">{c.run.id} · {paramName} {fmtQ(c.value, c.unit)}</span>
                      <span className="ch-meta"><ActorTag actor={c.run.actor} compact /> <span className="faint">{date(c.run.time)}</span></span>
                      <Word of="analysis" status={c.status} small />
                    </Link>
                  ) : (
                    <Link to={`/parameters/${enc(c.param)}`} className="ch-node run t-input">
                      <span className="ch-k">2 · Design input</span>
                      <b>{paramName}</b>
                      <span className="num">{fmtQ(c.value, c.unit)}</span>
                    </Link>
                  )}

                  {orderedInputs.length > 0 && (
                    <>
                      <div className="ch-arrow" aria-hidden="true" />
                      <div className="ch-inputs">
                        <span className="ch-k ch-in-head">3 · Input files &amp; values</span>
                        {orderedInputs.slice(0, compact ? 5 : 20).map((i) => {
                          const isFile = i.kind === "file";
                          const label = i.label || (isFile ? fLabel(L, i.name) : pLabel(L, i.name));
                          return (
                            <Link key={i.kind + i.name}
                              to={isFile ? `/analyses/${enc(c.owner)}` : `/parameters/${enc(i.name)}`}
                              className={`ch-in s-${i.status}${isFile ? " is-file" : ""}`} title={`${i.name}: ${i.detail}`}>
                              <span className="ch-in-n">
                                {isFile && <span className="ch-file-badge" aria-hidden="true">FILE</span>}
                                {label}
                              </span>
                              <span className="ch-in-v num">
                                {isFile
                                  ? (i.status === "ok" ? "hash verified" : i.detail)
                                  : i.status === "stale"
                                    ? <>used {fmt(i.used)} <b>→ now {fmt(i.current)}</b></>
                                    : fmtQ(i.used, i.unit)}
                              </span>
                              <span className={`ch-in-s ${i.status}`} aria-hidden="true" />
                            </Link>
                          );
                        })}
                        {compact && orderedInputs.length > 5 && (
                          <Link to={`/requirements/${enc(req.id)}`} className="ch-more small">+{orderedInputs.length - 5} more inputs</Link>
                        )}
                        {c.causes.length > 0 && (
                          <div className="ch-cause warn-text">Upstream waiting on: {c.causes.map((x) => aLabel(L, x)).join(", ")}</div>
                        )}
                      </div>
                    </>
                  )}

                  <div className="ch-arrow" aria-hidden="true" />
                  <div className={`ch-node issue${issues.length ? " t-ok" : " t-neutral"}`}>
                    <span className="ch-k">4 · Issue</span>
                    {issues.length > 0 ? (
                      <div className="ch-issue-list">
                        {issues.map((iss) => (
                          <Link key={iss} to={`/issues/${enc(iss)}`} className="tag ok num">Issue {iss}</Link>
                        ))}
                        <span className="faint small">Frozen &amp; hashed</span>
                      </div>
                    ) : (
                      <div className="ch-issue-list">
                        <Tag tone="warn">{c.working_issue && c.working_issue !== "draft" ? `Working ${c.working_issue}` : "Not yet frozen"}</Tag>
                        <Link to="/issues/freeze" className="small">Freeze issue →</Link>
                      </div>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}
      {evidence.length > 0 && (
        <div className="ev-list">
          {evidence.map((e) => (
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
    </div>
  );
}
