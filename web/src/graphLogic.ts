// Pure graph indexing, DAG validation, ripple BFS, route safety, and issue/pillar geometry helpers.
// Zero DOM/React/CSS imports so Node 22 native test runner can test production logic directly.
import type { Graph, GraphEdge, GraphNode, IssueSummary, PillarCounts, Ripple } from "./types";

export interface GraphIndex {
  nodeMap: Map<string, GraphNode>;
  validEdges: GraphEdge[];
  down: Map<string, string[]>;
  up: Map<string, string[]>;
}

/** Build deduplicated O(V+E) graph index and prune dangling edges whose endpoints do not exist in nodes. */
export function buildGraphIndex(graph: Graph): GraphIndex {
  const nodeMap = new Map<string, GraphNode>();
  for (const n of graph.nodes) {
    if (!nodeMap.has(n.id)) nodeMap.set(n.id, n);
  }
  const down = new Map<string, string[]>();
  const up = new Map<string, string[]>();
  const validEdges: GraphEdge[] = [];
  for (const e of graph.edges) {
    if (!nodeMap.has(e.source) || !nodeMap.has(e.target)) continue;
    validEdges.push(e);
    let dList = down.get(e.source);
    if (!dList) {
      dList = [];
      down.set(e.source, dList);
    }
    dList.push(e.target);
    let uList = up.get(e.target);
    if (!uList) {
      uList = [];
      up.set(e.target, uList);
    }
    uList.push(e.source);
  }
  return { nodeMap, validEdges, down, up };
}

/** Return the full upstream + downstream lineage set for `id`, or null if `id` is not in the graph. */
export function findLineage(index: GraphIndex, id: string): Set<string> | null {
  if (!index.nodeMap.has(id)) return null;
  const keep = new Set<string>([id]);
  const walk = (adj: Map<string, string[]>) => {
    const stack = [id];
    while (stack.length > 0) {
      const cur = stack.pop()!;
      const nexts = adj.get(cur);
      if (!nexts) continue;
      for (const nxt of nexts) {
        if (!keep.has(nxt)) {
          keep.add(nxt);
          stack.push(nxt);
        }
      }
    }
  };
  walk(index.up);
  walk(index.down);
  return keep;
}

/** Breadth-first downstream reach from any origin node in the graph in O(V+E) time. */
export function simulateRipple(
  graph: Graph,
  originId: string,
  precomputed?: GraphIndex,
  state: "live" | "resolved" = "live",
): Ripple | null {
  const index = precomputed ?? buildGraphIndex(graph);
  const origin = index.nodeMap.get(originId);
  if (!origin) return null;
  const depth: Record<string, number> = { [originId]: 0 };
  let frontier = [originId];
  while (frontier.length > 0) {
    const next: string[] = [];
    for (const cur of frontier) {
      for (const m of index.down.get(cur) ?? []) {
        if (!(m in depth)) {
          depth[m] = depth[cur] + 1;
          next.push(m);
        }
      }
    }
    frontier = next;
  }
  const analyses: string[] = [];
  const outputs: string[] = [];
  const requirements: string[] = [];
  for (const nid of Object.keys(depth)) {
    const node = index.nodeMap.get(nid);
    if (!node) continue;
    const colon = nid.indexOf(":");
    const stripped = colon >= 0 ? nid.slice(colon + 1) : nid;
    if (node.kind === "analysis") analyses.push(stripped);
    else if (node.kind === "output") outputs.push(stripped);
    else if (node.kind === "requirement") requirements.push(stripped);
  }
  return {
    state,
    node: originId,
    kind: origin.kind === "file" ? "file" : "param",
    id: origin.ref,
    from: origin.sub,
    to: "if modified",
    unit: "",
    time: null,
    actor: null,
    note: "",
    detail: "",
    depth,
    analyses,
    outputs,
    requirements,
    others: [],
  };
}

export interface PillarSegment {
  key: "pass" | "marginal" | "stale" | "fail" | "unverified";
  n: number;
  cls: string;
  x: number;
  width: number;
  rx: number;
}

/** Normalize pillar counts and allocate bounded non-negative SVG segment rects within `totalWidth`. */
export function computePillarSegments(
  counts: Partial<PillarCounts> | null | undefined,
  totalWidth = 200,
  gapSize = 1.5,
): { total: number; segments: PillarSegment[]; label: string } {
  const safeN = (v: unknown) => (typeof v === "number" && Number.isFinite(v) && v > 0 ? v : 0);
  const raw: { key: PillarSegment["key"]; n: number; cls: string }[] = [
    { key: "pass", n: safeN(counts?.pass), cls: "pb-ok" },
    { key: "marginal", n: safeN(counts?.marginal), cls: "pb-warn" },
    { key: "stale", n: safeN(counts?.stale), cls: "pb-stale" },
    { key: "fail", n: safeN(counts?.fail), cls: "pb-err" },
    { key: "unverified", n: safeN(counts?.unverified), cls: "pb-unv" },
  ];
  const nonZero = raw.filter((s) => s.n > 0);
  const sum = nonZero.reduce((acc, s) => acc + s.n, 0);
  if (sum === 0 || totalWidth <= 0) {
    return { total: 0, segments: [], label: "No requirements in pillar" };
  }

  const gap = nonZero.length > 1 ? gapSize : 0;
  const usable = Math.max(0, totalWidth - gap * (nonZero.length - 1));
  const minWidth = Math.min(3, usable / nonZero.length);
  const rawWidths = nonZero.map((s) => Math.max(minWidth, (s.n / sum) * usable));
  const rawTotal = rawWidths.reduce((a, w) => a + w, 0);
  const scale = rawTotal > usable && rawTotal > 0 ? usable / rawTotal : 1;

  let x = 0;
  const segments: PillarSegment[] = [];
  for (let i = 0; i < nonZero.length; i++) {
    const isLast = i === nonZero.length - 1;
    const scaled = rawWidths[i] * scale;
    const width = Math.max(0, isLast ? Math.min(scaled, Math.max(0, totalWidth - x)) : scaled);
    if (width > 0) {
      segments.push({
        key: nonZero[i].key,
        n: nonZero[i].n,
        cls: nonZero[i].cls,
        x,
        width,
        rx: i === 0 || isLast ? 2.5 : 1,
      });
    }
    x += width + gap;
  }

  const label = `${nonZero.map((s) => `${s.n} ${s.key}`).join(", ")} (${sum} total)`;
  return { total: sum, segments, label };
}

/** Derive canonical issue badge/mode classification consistently across list stats, cards, and detail. */
export function issueMode(i: Pick<IssueSummary, "imported" | "signed_off" | "waiver_id" | "waiver">): "imported" | "waived" | "issued" {
  if (i.imported || i.signed_off === false) return "imported";
  if (i.waiver_id || i.waiver) return "waived";
  return "issued";
}

export function blockerKey(b: { kind: string; id: string }): string {
  return `${b.kind}:${b.id}`;
}

/** Auto-increment next unused issue name, preserving zero-padding. */
export function nextIssueName(existing: string[]): string {
  const known = new Set(existing);
  const last = existing[existing.length - 1];
  const m = last ? /^(.*?)(\d+)$/.exec(last) : null;
  if (m) {
    const prefix = m[1];
    const width = m[2].length;
    let num = Number(m[2]) + 1;
    while (true) {
      const candidate = `${prefix}${String(num).padStart(width, "0")}`;
      if (!known.has(candidate)) return candidate;
      num += 1;
    }
  }
  if (!known.has("A.1")) return "A.1";
  let n = 2;
  while (known.has(`A.${n}`)) n += 1;
  return `A.${n}`;
}

export function decodeSegment(seg: string): string {
  try {
    return decodeURIComponent(seg);
  } catch {
    return seg;
  }
}

/** True only for same-app relative routes starting with a single `/`. Rejects `//host` and `scheme:` URLs. */
export function isSafeInternalHref(href: string | null | undefined): href is string {
  if (!href) return false;
  if (!href.startsWith("/") || href.startsWith("//")) return false;
  // Reject backslashes or ASCII control characters that browsers normalize into protocol-relative URLs.
  if (href.startsWith("/\\") || /[\u0000-\u001f\u007f]/.test(href)) return false;
  return true;
}

export function normalizeRoute(to: string): string {
  const trimmed = (to || "/").trim();
  if (trimmed.startsWith("//") || /^[a-zA-Z][a-zA-Z\d+.-]*:/.test(trimmed)) return "/";
  const withSlash = trimmed.startsWith("/") ? trimmed : `/${trimmed}`;
  return isSafeInternalHref(withSlash) ? withSlash : "/";
}

/** Validate project-relative file path for evidence attachment (no absolute paths or .. segments). */
export function validateProjectRelPath(raw: string): string | null {
  const s = raw.trim();
  if (!s) return null;
  if (s.startsWith("/") || s.startsWith("\\") || /^[A-Za-z]:/.test(s)) {
    return "Use a project-relative path, not an absolute path.";
  }
  const parts = s.split(/[\\/]+/);
  if (parts.some((p) => p === "..")) {
    return "Path must stay inside the project root (no '..' segments).";
  }
  return null;
}

/** Compute non-initial change count consistently across list and detail views. */
export function changeCount(history: readonly { source: string }[] | null | undefined): number {
  if (!history || history.length === 0) return 0;
  return history.filter((h) => h.source !== "initial").length;
}
