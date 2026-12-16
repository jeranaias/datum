// Hand-built SVG charts in the OpenTraveler style: crisp 1px lines, tabular numbers, theme tokens.
import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { date, fmt, isNum, parseIsoUtcMs } from "../format";
import { findNearestPointIndex } from "../graphLogic";

export function useWidth<T extends HTMLElement>(): [React.RefObject<T>, number] {
  const ref = useRef<T>(null);
  const [w, setW] = useState(0);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    setW(el.clientWidth);
    const ro = new ResizeObserver(() => setW(el.clientWidth));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  return [ref, w];
}

function minMax(vals: number[]): [number, number] {
  let lo = Infinity;
  let hi = -Infinity;
  for (const v of vals) {
    if (v < lo) lo = v;
    if (v > hi) hi = v;
  }
  return [lo, hi];
}

function niceTicks(lo: number, hi: number, n = 4): number[] {
  if (!Number.isFinite(lo) || !Number.isFinite(hi)) return [];
  if (lo === hi) { lo -= Math.abs(lo) * 0.1 || 1; hi += Math.abs(hi) * 0.1 || 1; }
  const span = hi - lo;
  const step0 = span / n;
  const mag = 10 ** Math.floor(Math.log10(step0));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= step0) ?? 10 * mag;
  if (!Number.isFinite(step) || step <= 0) return [lo, hi];
  const out: number[] = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + step * 1e-9; v += step) out.push(Number(v.toPrecision(12)));
  return out;
}

// ---------------------------------------------------------------- sparkline
export function Spark({ values, w = 96, h = 24, tone = "accent" }: { values: unknown[]; w?: number; h?: number; tone?: string }) {
  const nums = values.filter(isNum);
  if (nums.length < 2) return <span className="spark-empty faint">{nums.length === 1 ? "single value" : "–"}</span>;
  const [lo, hi] = minMax(nums);
  const span = hi - lo || 1;
  const pts = nums.map((v, i) => [2 + (i * (w - 6)) / (nums.length - 1), h - 3 - ((v - lo) / span) * (h - 6)]);
  const d = pts.map((p, i) => (i ? "L" : "M") + p[0].toFixed(1) + "," + p[1].toFixed(1)).join("");
  const last = pts[pts.length - 1];
  return (
    <svg className={`spark t-${tone}`} width={w} height={h} viewBox={`0 0 ${w} ${h}`} aria-hidden="true">
      <path d={`${d}L${last[0]},${h}L2,${h}Z`} className="spark-fill" />
      <path d={d} className="spark-line" />
      <circle cx={last[0]} cy={last[1]} r="2.4" className="spark-dot" />
    </svg>
  );
}

// ---------------------------------------------------------------- margin geometry shared by bar and gauge
interface MarginGeom { lo: number; hi: number; t: number; band: number; goodLow: boolean }
function geom(value: number, threshold: number, band: number, op: string): MarginGeom {
  const safeBand = isNum(band) && band >= 0 ? band : 0;
  const normOp = op.trim();
  const k = Math.max(Math.abs(value - threshold) * 1.4, safeBand * 2.6, Math.abs(threshold) * 0.06, 1e-9);
  return { lo: threshold - k, hi: threshold + k, t: threshold, band: safeBand, goodLow: normOp === "<=" || normOp === "<" || normOp === "≤" };
}

export function MarginBar({ value, threshold, band, op, status }: {
  value: number | null; threshold: number | null; band?: number; op: string; status: string;
}) {
  const normOp = op.trim();
  if (!isNum(value) || !isNum(threshold) || normOp === "==" || normOp === "!=" || normOp === "=" || normOp === "≠") {
    return <div className="mbar empty"><div className="mbar-track" /></div>;
  }
  const g = geom(value, threshold, band ?? 0, normOp);
  const span = g.hi - g.lo || 1;
  const x = (v: number) => Math.min(100, Math.max(0, ((v - g.lo) / span) * 100));
  const tx = x(g.t), bx = x(g.goodLow ? g.t - g.band : g.t + g.band);
  return (
    <div className={`mbar s-${status}`} title={`${fmt(value)} vs ${normOp} ${fmt(threshold)} (margin band ${fmt(g.band)})`}>
      <div className="mbar-track">
        {g.goodLow ? (
          <>
            <span className="z good" style={{ left: 0, width: `${Math.max(0, bx)}%` }} />
            <span className="z band" style={{ left: `${bx}%`, width: `${Math.max(0, tx - bx)}%` }} />
            <span className="z bad" style={{ left: `${tx}%`, right: 0 }} />
          </>
        ) : (
          <>
            <span className="z bad" style={{ left: 0, width: `${Math.max(0, tx)}%` }} />
            <span className="z band" style={{ left: `${tx}%`, width: `${Math.max(0, bx - tx)}%` }} />
            <span className="z good" style={{ left: `${bx}%`, right: 0 }} />
          </>
        )}
        <span className="thr" style={{ left: `${tx}%` }} />
        <span className="mk" style={{ left: `${x(value)}%` }} />
      </div>
    </div>
  );
}

export function Gauge({ value, threshold, band, op, status, unit }: {
  value: number | null; threshold: number | null; band?: number; op: string; status: string; unit: string;
}) {
  const W = 300, H = 196, cx = W / 2, cy = 142, R = 112;
  const a0 = -210, a1 = 30; // degrees, sweep 240
  const polar = (deg: number, r = R) => [cx + r * Math.cos((deg * Math.PI) / 180), cy + r * Math.sin((deg * Math.PI) / 180)];
  const arc = (from: number, to: number, r = R) => {
    const [x0, y0] = polar(from, r), [x2, y2] = polar(to, r);
    return `M${x0.toFixed(2)},${y0.toFixed(2)} A${r},${r} 0 ${to - from > 180 ? 1 : 0} 1 ${x2.toFixed(2)},${y2.toFixed(2)}`;
  };
  if (!isNum(value) || !isNum(threshold)) {
    return (
      <svg className="gauge" viewBox={`0 0 ${W} ${H}`} role="img" aria-label="no value">
        <path d={arc(a0, a1)} className="g-track" />
        <text x={cx} y={cy - 18} className="g-val faint" textAnchor="middle">–</text>
        <text x={cx} y={cy + 6} className="g-sub" textAnchor="middle">no value from a run yet</text>
      </svg>
    );
  }
  const normOp = op.trim();
  const isEquality = normOp === "==" || normOp === "!=" || normOp === "=" || normOp === "≠";
  const g = geom(value, threshold, band ?? 0, normOp);
  const span = g.hi - g.lo || 1;
  const ang = (v: number) => a0 + ((Math.min(g.hi, Math.max(g.lo, v)) - g.lo) / span) * (a1 - a0);
  const ta = ang(g.t), ba = ang(g.goodLow ? g.t - g.band : g.t + g.band), va = ang(value);
  const [nx, ny] = polar(va, R + 9), [nx0, ny0] = polar(va, R - 30);
  const [lx, ly] = polar(a0, R), [hx, hy] = polar(a1, R);
  const [tx1, ty1] = polar(ta, R + 12), [tx2, ty2] = polar(ta, R - 12), [tlx, tly] = polar(ta, R + 26);
  return (
    <svg className={`gauge s-${status}`} viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${fmt(value)} ${unit} against ${normOp} ${fmt(threshold)}`}>
      <path d={arc(a0, a1)} className="g-track" />
      {!isEquality && (g.goodLow ? (
        <>
          <path d={arc(a0, ba)} className="g-good" />
          {g.band > 0 && <path d={arc(ba, ta)} className="g-band" />}
          <path d={arc(ta, a1)} className="g-bad" />
        </>
      ) : (
        <>
          <path d={arc(a0, ta)} className="g-bad" />
          {g.band > 0 && <path d={arc(ta, ba)} className="g-band" />}
          <path d={arc(ba, a1)} className="g-good" />
        </>
      ))}
      <line x1={tx1} y1={ty1} x2={tx2} y2={ty2} className="g-thr" />
      <text x={tlx} y={tly + 4} className="g-thr-l" textAnchor="middle">{fmt(threshold)}</text>
      <line x1={nx0} y1={ny0} x2={nx} y2={ny} className="g-needle" />
      <circle cx={nx0} cy={ny0} r="4.5" className="g-hub" />
      <text x={cx} y={cy - 22} className="g-val" textAnchor="middle">{fmt(value)}</text>
      <text x={cx} y={cy} className="g-sub" textAnchor="middle">{unit || " "}</text>
      <text x={lx} y={ly + 22} className="g-end" textAnchor="middle">{fmt(g.lo, 3)}</text>
      <text x={hx} y={hy + 22} className="g-end" textAnchor="middle">{fmt(g.hi, 3)}</text>
    </svg>
  );
}

// ---------------------------------------------------------------- time-series history chart
export interface HPoint { t: string; v: number | null; label?: string; kind?: "change" | "run" | "issue" | "now"; status?: string }
export interface HMarker { t: string; label: string; kind: "issue" | "run" | "decision" }
export interface HRef { v: number; label: string; kind: "threshold" | "band" | "tol" }

export function HistoryChart({ points, markers = [], refs = [], unit, height = 240, step = true, endNow = true }: {
  points: HPoint[]; markers?: HMarker[]; refs?: HRef[]; unit?: string; height?: number; step?: boolean; endNow?: boolean;
}) {
  const [ref, w] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<number | null>(null);
  const pts = points
    .filter((p) => isNum(p.v))
    .map((p) => ({ ...p, x: parseIsoUtcMs(p.t), y: p.v as number }))
    .filter((p) => Number.isFinite(p.x))
    .sort((a, b) => a.x - b.x);
  const validMarkers = markers
    .map((mk) => ({ ...mk, xMs: parseIsoUtcMs(mk.t) }))
    .filter((mk) => Number.isFinite(mk.xMs));
  const validRefs = refs.filter((r) => isNum(r.v));

  const W = Math.max(w, 280), H = height;
  const m = { l: 56, r: 18, t: 22, b: 30 };
  if (pts.length === 0) return <div ref={ref} className="hchart empty muted">No numeric history yet.</div>;

  let [x0, x1] = minMax([...pts.map((p) => p.x), ...validMarkers.map((mk) => mk.xMs)]);
  if (endNow) x1 = Math.max(x1, x1 + (x1 - x0) * 0.06);
  if (x0 === x1) { x0 -= 86400e3; x1 += 86400e3; }

  let [y0, y1] = minMax([...pts.map((p) => p.y), ...validRefs.map((r) => r.v)]);
  const pad = (y1 - y0) * 0.18 || Math.abs(y1) * 0.05 || 1;
  y0 -= pad; y1 += pad;
  const ticks = niceTicks(y0, y1, 4);
  if (ticks.length > 0) {
    y0 = Math.min(y0, ticks[0]);
    y1 = Math.max(y1, ticks[ticks.length - 1]);
  }
  const xSpan = x1 - x0 || 1;
  const ySpan = y1 - y0 || 1;
  const X = (x: number) => m.l + ((x - x0) / xSpan) * (W - m.l - m.r);
  const Y = (y: number) => m.t + (1 - (y - y0) / ySpan) * (H - m.t - m.b);
  const ptXs = pts.map((p) => X(p.x));
  let d = "";
  pts.forEach((p, i) => {
    if (i === 0) d += `M${ptXs[i]},${Y(p.y)}`;
    else d += step ? `H${ptXs[i]}V${Y(p.y)}` : `L${ptXs[i]},${Y(p.y)}`;
  });
  const lastX = endNow ? X(x1) : ptXs[ptXs.length - 1];
  if (step) d += `H${lastX}`;
  const area = `${d}V${H - m.b}H${ptXs[0]}Z`;
  const days = xSpan / 86400e3;
  const xt = niceTicks(x0, x1, Math.min(6, Math.max(2, Math.floor(W / 140)))).filter((x) => x >= x0 && x <= x1);
  const hp = hover !== null ? pts[hover] ?? null : null;

  return (
    <div ref={ref} className="hchart" onMouseLeave={() => setHover(null)}>
      <svg width={W} height={H} viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`History chart (${pts.length} points)`}
        onMouseMove={(e) => {
          if (ptXs.length === 0) return;
          const r = (e.currentTarget as SVGSVGElement).getBoundingClientRect();
          const mx = e.clientX - r.left;
          const best = findNearestPointIndex(ptXs, mx);
          if (best >= 0) setHover(best);
        }}>
        <defs>
          <linearGradient id="hc-fill" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="var(--accent)" stopOpacity="0.26" />
            <stop offset="100%" stopColor="var(--accent)" stopOpacity="0" />
          </linearGradient>
        </defs>
        {ticks.map((t) => (
          <g key={t}>
            <line x1={m.l} x2={W - m.r} y1={Y(t)} y2={Y(t)} className="hc-grid" />
            <text x={m.l - 8} y={Y(t) + 4} className="hc-ax" textAnchor="end">{fmt(t, 4)}</text>
          </g>
        ))}
        {xt.map((x) => (
          <text key={x} x={X(x)} y={H - 10} className="hc-ax" textAnchor="middle">
            {date(new Date(x).toISOString(), days < 3)}
          </text>
        ))}
        {validRefs.map((r, i) => (
          <g key={`${r.kind}-${r.label}-${i}`}>
            <line x1={m.l} x2={W - m.r} y1={Y(r.v)} y2={Y(r.v)} className={`hc-ref ${r.kind}`} />
            <text x={W - m.r - 4} y={Y(r.v) - 5} className={`hc-ref-l ${r.kind}`} textAnchor="end">{r.label}</text>
          </g>
        ))}
        {validMarkers.map((mk, i) => {
          const mkPos = X(mk.xMs);
          return (
            <g key={`${mk.kind}-${mk.label}-${i}`} className={`hc-mk ${mk.kind}`}>
              <line x1={mkPos} x2={mkPos} y1={m.t - 6} y2={H - m.b} />
              {mk.kind === "issue" && (
                <g transform={`translate(${mkPos},${m.t - 8})`}>
                  <rect x={-17} y={-11} width={34} height={15} rx={4} />
                  <text y={0} textAnchor="middle">{mk.label}</text>
                </g>
              )}
            </g>
          );
        })}
        <path d={area} fill="url(#hc-fill)" />
        <path d={d} className="hc-line" />
        {pts.map((p, i) => (
          <circle key={`${p.t}-${i}`} cx={X(p.x)} cy={Y(p.y)} r={hover === i ? 5 : p.kind === "run" ? 3.2 : 3.8}
            className={`hc-pt ${p.kind ?? "change"} ${p.status ? "s-" + p.status : ""}`} />
        ))}
        {hp && <line x1={X(hp.x)} x2={X(hp.x)} y1={m.t} y2={H - m.b} className="hc-cross" />}
      </svg>
      {hp && (
        <div className="hc-tip" style={{ left: Math.min(Math.max(X(hp.x), 90), W - 90), top: Math.max(Y(hp.y) - 64, 2) }}>
          <b className="num">{fmt(hp.y)}{unit ? ` ${unit}` : ""}</b>
          <span>{hp.label ?? ""}</span>
          <span className="faint">{date(hp.t)}</span>
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------- distribution bar + donut
export function StackBar({ parts }: { parts: { n: number; tone: string; label: string }[] }) {
  const safeParts = parts.map((p) => ({ ...p, n: isNum(p.n) && p.n > 0 ? p.n : 0 }));
  const total = safeParts.reduce((a, p) => a + p.n, 0) || 1;
  return (
    <div className="stackbar" role="img" aria-label={safeParts.map((p) => `${p.n} ${p.label}`).join(", ")}>
      {safeParts.filter((p) => p.n > 0).map((p) => (
        <span key={p.label} className={`sb ${p.tone}`} style={{ width: `${(p.n / total) * 100}%` }} title={`${p.n} ${p.label}`} />
      ))}
    </div>
  );
}

export function Donut({ parts, size = 132, center }: { parts: { n: number; tone: string; label: string }[]; size?: number; center?: ReactNode }) {
  const safeParts = parts.map((p) => ({ ...p, n: isNum(p.n) && p.n > 0 ? p.n : 0 }));
  const total = safeParts.reduce((a, p) => a + p.n, 0);
  const safeTotal = total || 1;
  const r = size / 2 - 9, c = 2 * Math.PI * r;
  let off = 0;
  const [mounted, setMounted] = useState(false);
  useEffect(() => { const t = requestAnimationFrame(() => setMounted(true)); return () => cancelAnimationFrame(t); }, []);
  return (
    <div className="donut" style={{ width: size, height: size }}>
      <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`}>
        <circle cx={size / 2} cy={size / 2} r={r} className="dn-track" />
        {total > 0 && safeParts.filter((p) => p.n > 0).map((p) => {
          const len = (p.n / safeTotal) * c;
          const el = (
            <circle key={p.label} cx={size / 2} cy={size / 2} r={r} className={`dn-seg ${p.tone}`}
              strokeDasharray={`${mounted ? Math.max(len - 2.5, 0.5) : 0} ${c}`} strokeDashoffset={-off}
              transform={`rotate(-90 ${size / 2} ${size / 2})`}><title>{`${p.n} ${p.label}`}</title></circle>
          );
          off += len;
          return el;
        })}
      </svg>
      <div className="dn-center">{center}</div>
    </div>
  );
}
