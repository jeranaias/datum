// Authored inline SVG telemetry rail and uniform 1.5px stroke pillar icons (zero emojis, zero external assets).
import type { PillarCounts } from "../types";
import { computePillarSegments } from "../graphLogic";

export function PillarIcon({ id }: { id: string }) {
  const common = {
    width: 16,
    height: 16,
    viewBox: "0 0 18 18",
    fill: "none",
    stroke: "currentColor",
    strokeWidth: 1.5,
    strokeLinecap: "round" as const,
    strokeLinejoin: "round" as const,
    "aria-hidden": true as const,
    className: "pillar-ic",
  };
  if (id === "aircraft") {
    // Delta planform
    return (
      <svg {...common}>
        <path d="M9 2.2 15.6 13.8 10.6 12.6 9 15.4 7.4 12.6 2.4 13.8 9 2.2Z" />
        <path d="M9 2.6v9.8" opacity="0.55" />
      </svg>
    );
  }
  if (id === "model") {
    // XYZ dynamics triad
    return (
      <svg {...common}>
        <path d="M9 2.5v7.5m0 0 6 3.5m-6-3.5-6 3.5" />
        <path d="M7.2 4.3 9 2.5l1.8 1.8" />
        <circle cx="9" cy="10" r="1.4" fill="currentColor" stroke="none" />
      </svg>
    );
  }
  if (id === "drawings") {
    // Drafting sheet + caliper callout
    return (
      <svg {...common}>
        <rect x="2.5" y="3" width="13" height="12" rx="1.6" />
        <path d="M5.2 6.8h7.6M5.2 10.2h4.4" />
        <path d="M11 10.2h2.2v2.3H11z" />
      </svg>
    );
  }
  if (id === "build") {
    // Isometric assembly cube
    return (
      <svg {...common}>
        <path d="M9 2.2 15.2 5.6v6.8L9 15.8 2.8 12.4V5.6L9 2.2Z" />
        <path d="M9 9v6.8M9 9l6.2-3.4M9 9 2.8 5.6" />
      </svg>
    );
  }
  // Neutral precision reticle for custom domains (never implies pass/checked status)
  return (
    <svg {...common}>
      <circle cx="9" cy="9" r="5.6" />
      <circle cx="9" cy="9" r="1.6" fill="currentColor" stroke="none" />
    </svg>
  );
}

export function PillarBar({ counts }: { counts: PillarCounts }) {
  const W = 200;
  const H = 6;
  const { total, segments, label } = computePillarSegments(counts, W, 1.5);
  if (total === 0) {
    return (
      <svg className="pillar-bar" viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" role="img" aria-label={label}>
        <rect x="0" y="0" width={W} height={H} rx="3" className="pb-empty" />
      </svg>
    );
  }

  return (
    <svg className="pillar-bar" viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" role="img" aria-label={label}>
      <rect x="0" y="0" width={W} height={H} rx="3" className="pb-track" />
      {segments.map((s) => (
        <rect key={s.key} x={s.x} y="0" width={s.width} height={H} rx={s.rx} className={s.cls} />
      ))}
    </svg>
  );
}
