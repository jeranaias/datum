// Progressive-disclosure slide-over drawer with keyboard focus trap and Escape / backdrop dismiss.
import { useEffect, useRef } from "react";
import { Link, enc } from "../router";
import type { ReqRow } from "../types";
import { fmtQ, Word } from "../human";
import { MarginBar } from "./charts";
import { EvidenceChain } from "./EvidenceChain";
import { Hash, Tag } from "./ui";

interface Props {
  req: ReqRow | null;
  pillarLabel: string;
  onClose: () => void;
}

const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

export function EvidenceDrawer({ req, pillarLabel, onClose }: Props) {
  const panelRef = useRef<HTMLDivElement>(null);
  const prevFocus = useRef<HTMLElement | null>(null);

  useEffect(() => {
    if (!req) return;
    prevFocus.current = document.activeElement as HTMLElement | null;
    const panel = panelRef.current;
    const first = panel?.querySelector<HTMLElement>(FOCUSABLE);
    first?.focus();

    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        onClose();
        return;
      }
      if (e.key === "Tab" && panel) {
        const items = Array.from(panel.querySelectorAll<HTMLElement>(FOCUSABLE));
        if (items.length === 0) return;
        const firstEl = items[0];
        const lastEl = items[items.length - 1];
        if (e.shiftKey && document.activeElement === firstEl) {
          e.preventDefault();
          lastEl.focus();
        } else if (!e.shiftKey && document.activeElement === lastEl) {
          e.preventDefault();
          firstEl.focus();
        }
      }
    };
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
      prevFocus.current?.focus();
    };
  }, [req, onClose]);

  if (!req) return null;

  const fails = req.failures ?? [];
  const runId = req.chain?.[0]?.run?.id ?? null;
  const multiFiles = req.evidence.flatMap((ev) =>
    Object.entries(ev.files ?? {}).map(([path, sha]) => ({ id: ev.id, path, sha }))
  );

  return (
    <div className="drawer-backdrop" role="presentation" onClick={onClose}>
      <aside
        ref={panelRef}
        className="drawer"
        role="dialog"
        aria-modal="true"
        aria-labelledby="drawer-req-title"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="drawer-head">
          <div className="drawer-title-wrap">
            <div className="drawer-eyebrow">
              <span>{pillarLabel}</span>
              <span className="num">{req.id}</span>
              {req.waivable === false && <Tag tone="err">Non-waivable gate</Tag>}
              {req.gate && req.gate !== "block" && <Tag tone="neutral">{req.gate}</Tag>}
            </div>
            <h2 id="drawer-req-title" className="drawer-title">{req.title}</h2>
          </div>
          <div className="drawer-head-r">
            <Word of="req" status={req.status} />
            <button type="button" className="btn ghost icon drawer-close" aria-label="Close evidence drawer" onClick={onClose}>
              <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true">
                <path d="M3 3l8 8M11 3l-8 8" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
              </svg>
            </button>
          </div>
        </div>

        <div className="drawer-body">
          <section className={`drawer-green s-${req.status}`}>
            <span className="drawer-k">{req.status === "pass" ? "Margin status" : "What turns it green"}</span>
            <p className="drawer-green-txt">{req.what_turns_green || req.detail || "Up to date"}</p>
          </section>

          <section className="drawer-metric">
            <div className="drawer-vals">
              <div>
                <span className="drawer-k">Measured</span>
                <div className="drawer-big num">{req.value !== null ? fmtQ(req.value, req.unit) : "–"}</div>
              </div>
              <div className="r">
                <span className="drawer-k">Requirement</span>
                <div className="drawer-thr num">
                  {req.expression ? `${req.op} ${req.threshold_ref ? req.threshold_ref : fmtQ(req.threshold, req.unit)}` : `by ${req.verification}`}
                </div>
              </div>
            </div>
            <MarginBar value={req.value} threshold={req.threshold} band={req.margin.band} op={req.op} status={req.status} />
            {req.detail && <p className="faint small drawer-detail">{req.detail}</p>}
          </section>

          {fails.length > 0 && (
            <section className="drawer-sec">
              <div className="drawer-sec-h">
                <span className="drawer-k">Failing checks ({fails.length})</span>
              </div>
              <ul className="drawer-fails">
                {fails.slice(0, 15).map((f, idx) => (
                  <li key={idx}>{f.text}</li>
                ))}
                {fails.length > 15 && <li className="faint">+{fails.length - 15} more on the backing run</li>}
              </ul>
            </section>
          )}

          <section className="drawer-sec">
            <div className="drawer-sec-h">
              <span className="drawer-k">Evidence chain</span>
            </div>
            <EvidenceChain req={req} chain={req.chain ?? []} evidence={req.evidence} compact />
          </section>

          {multiFiles.length > 0 && (
            <section className="drawer-sec">
              <div className="drawer-sec-h">
                <span className="drawer-k">Hashed evidence files ({multiFiles.length})</span>
              </div>
              <div className="drawer-files">
                {multiFiles.map((f) => (
                  <div key={`${f.id}-${f.path}`} className="drawer-file-row">
                    <span className="num small">{f.path}</span>
                    <Hash value={f.sha} n={14} />
                  </div>
                ))}
              </div>
            </section>
          )}
        </div>

        <div className="drawer-foot">
          <Link to={`/requirements/${enc(req.id)}`} className="btn" onClick={onClose}>Full requirement</Link>
          {runId && <Link to={`/runs/${enc(runId)}`} className="btn" onClick={onClose}>Backing run ({runId})</Link>}
          <span className="spacer" />
          <Link to="/issues/freeze" className="btn accent-outline" onClick={onClose}>Freeze &amp; waive</Link>
        </div>
      </aside>
    </div>
  );
}
