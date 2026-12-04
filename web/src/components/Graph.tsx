// Interactive dependency graph: parameters -> analyses -> outputs -> requirements.
// React Flow for pan/zoom/minimap, dagre for the layered layout.
import React, { memo, useEffect, useMemo, useRef } from "react";
import dagre from "@dagrejs/dagre";
import {
  Background, BackgroundVariant, Controls, Handle, MarkerType, MiniMap, Position, ReactFlow, ReactFlowProvider,
  useReactFlow, type Edge, type Node, type NodeProps,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import type { Graph as G, GraphNode } from "../types";
import { statusLabel, tone } from "./ui";

const SIZE: Record<GraphNode["kind"], [number, number]> = {
  input: [224, 72], file: [228, 72], analysis: [244, 78], output: [224, 72], requirement: [242, 78],
};

const KIND_LABEL: Record<GraphNode["kind"], string> = {
  input: "input", file: "file", analysis: "analysis", output: "output", requirement: "requirement",
};

const NODE_STATUS: Record<string, string> = {
  stale: "Stale",
  upstream: "Upstream stale",
  never_run: "Never run",
  fail: "Not met",
  marginal: "Marginal",
  unverified: "Unknown",
  baseline: "Baseline",
};

type NData = GraphNode & { selected?: boolean; dim?: boolean; compact?: boolean; wave?: number } & Record<string, unknown>;

const DNode = memo(function DNode({ data }: NodeProps<Node<NData>>) {
  const t = data.kind === "input" ? "accent" : data.kind === "file" ? "neutral" : tone(data.status);
  return (
    <div className={`gnode k-${data.kind} t-${t}${data.selected ? " sel" : ""}${data.dim ? " dim" : ""}${data.wave !== undefined ? ` wave${data.wave === 0 ? " origin" : ""}` : ""}`}
      style={data.wave !== undefined ? ({ "--d": data.wave } as React.CSSProperties) : undefined}
      title={`${data.label}: ${statusLabel(data.status)}`}>
      <Handle type="target" position={Position.Left} isConnectable={false} />
      <div className="gn-top">
        <span className="gn-dot" />
        <span className="gn-kind">{KIND_LABEL[data.kind]}</span>
        {(data.kind === "analysis" || data.kind === "requirement") && data.status !== "ok" && data.status !== "pass" && (
          <span className="gn-st">{NODE_STATUS[data.status] ?? statusLabel(data.status)}</span>
        )}
      </div>
      <div className="gn-label">{data.label}</div>
      {!data.compact && data.sub && <div className="gn-sub">{data.sub}</div>}
      <Handle type="source" position={Position.Right} isConnectable={false} />
    </div>
  );
});

const nodeTypes = { d: DNode };

export function layout(g: G, compact = false): { nodes: Node<NData>[]; edges: Edge[] } {
  const dg = new dagre.graphlib.Graph();
  dg.setGraph({ rankdir: "LR", nodesep: compact ? 12 : 22, ranksep: compact ? 64 : 96, marginx: 24, marginy: 24 });
  dg.setDefaultEdgeLabel(() => ({}));
  for (const n of g.nodes) {
    const [w, h] = SIZE[n.kind];
    dg.setNode(n.id, { width: w, height: compact ? h - 12 : h });
  }
  for (const e of g.edges) dg.setEdge(e.source, e.target);
  dagre.layout(dg);
  const nodes: Node<NData>[] = g.nodes.map((n) => {
    const p = dg.node(n.id);
    const [w, h] = SIZE[n.kind];
    return {
      id: n.id, type: "d", data: { ...n, compact }, position: { x: p.x - w / 2, y: p.y - (compact ? h - 12 : h) / 2 },
      width: w, height: compact ? h - 12 : h, draggable: false, connectable: false,
    };
  });
  const edges: Edge[] = g.edges.map((e) => ({
    id: e.id, source: e.source, target: e.target, type: "default", animated: e.stale,
    className: e.stale ? "ge stale" : "ge",
    markerEnd: { type: MarkerType.ArrowClosed, width: 14, height: 14, color: e.stale ? "var(--warn)" : "var(--line-strong)" },
  }));
  return { nodes, edges };
}

function neighbours(g: G, id: string): Set<string> {
  const keep = new Set([id]);
  // walk both directions so the whole lineage of the selected node stays lit
  const walk = (start: string, dir: "up" | "down") => {
    const stack = [start];
    while (stack.length) {
      const cur = stack.pop()!;
      for (const e of g.edges) {
        const nxt = dir === "down" ? (e.source === cur ? e.target : null) : (e.target === cur ? e.source : null);
        if (nxt && !keep.has(nxt)) { keep.add(nxt); stack.push(nxt); }
      }
    }
  };
  walk(id, "up"); walk(id, "down");
  return keep;
}

interface Props {
  graph: G; selected?: string | null; onSelect?: (n: GraphNode | null) => void; compact?: boolean; focusKey?: string;
  /** node id -> hops from a changed input; those nodes pulse in a wave, their edges animate */
  ripple?: Record<string, number>; className?: string;
}

const LEGIBLE = 0.78; // below this zoom node labels get hard to read; the minimap gives the overview

function Inner({ graph, selected, onSelect, compact, focusKey, ripple }: Props) {
  const base = useMemo(() => layout(graph, compact), [graph, compact]);
  const lit = useMemo(() => (selected ? neighbours(graph, selected) : null), [graph, selected]);
  const nodes = useMemo(() => base.nodes.map((n) => ({
    ...n, data: { ...n.data, selected: n.id === selected, dim: !!lit && !lit.has(n.id), wave: ripple?.[n.id] },
  })), [base, selected, lit, ripple]);
  const edges = useMemo(() => base.edges.map((e) => {
    const rip = !!ripple && e.source in ripple && e.target in ripple;
    return {
      ...e, animated: e.animated || rip,
      className: `${e.className}${rip ? " ripple" : ""}${lit && !(lit.has(e.source) && lit.has(e.target)) ? " dim" : ""}`,
    };
  }), [base, lit, ripple]);
  const rf = useReactFlow();
  // Fit the selected node and its direct neighbours (a readable zoom); the rest of its lineage stays lit.
  const fitIds = useMemo(() => {
    if (!selected || compact) return undefined;
    const ids = new Set([selected]);
    for (const e of graph.edges) { if (e.source === selected) ids.add(e.target); if (e.target === selected) ids.add(e.source); }
    return [...ids].map((id) => ({ id }));
  }, [graph, selected, compact]);
  const firstFit = useRef(true);
  useEffect(() => {
    const dur = compact || firstFit.current ? 0 : 240;
    const t = setTimeout(async () => {
      await rf.fitView({ padding: 0.14, duration: dur, maxZoom: 1.15, nodes: fitIds });
      // Whole-graph fit on a big project shrinks labels below legibility: hold a readable zoom
      // around the middle of the graph instead, and let the minimap carry the overview.
      if (!compact && !fitIds && rf.getZoom() < LEGIBLE) {
        const ns = base.nodes;
        const xs = ns.map((n) => n.position.x), ys = ns.map((n) => n.position.y);
        const stale = ns.filter((n) => n.data.kind === "analysis" && n.data.status !== "ok" && n.data.status !== "baseline");
        const focus = stale.length ? stale : ns;
        const cx = focus.reduce((a, n) => a + n.position.x + (n.width ?? 0) / 2, 0) / focus.length;
        const cy = (Math.min(...ys) + Math.max(...ys)) / 2;
        rf.setCenter(Math.max(cx, Math.min(...xs) + 500), cy, { zoom: LEGIBLE, duration: dur });
      }
      firstFit.current = false;
    }, 30);
    return () => clearTimeout(t);
  }, [rf, focusKey, base, fitIds, compact]);
  return (
    <ReactFlow nodes={nodes} edges={edges} nodeTypes={nodeTypes} fitView={!fitIds} minZoom={0.15} maxZoom={2.2}
      proOptions={{ hideAttribution: true }} nodesDraggable={false} nodesConnectable={false} elementsSelectable={!compact}
      panOnDrag={!compact} zoomOnScroll={!compact} zoomOnPinch={!compact} zoomOnDoubleClick={!compact} preventScrolling={!compact}
      onNodeClick={(_, n) => onSelect?.(n.data as unknown as NData)} onPaneClick={() => onSelect?.(null)}>
      <Background variant={BackgroundVariant.Lines} gap={28} className="gbg" />
      {!compact && <Controls showInteractive={false} position="bottom-right" />}
      {!compact && (
        <MiniMap pannable zoomable position="bottom-left" className="gmini" style={{ width: 168, height: 110 }}
          nodeColor={(n) => {
            const d = n.data as unknown as NData;
            const t = d.kind === "input" ? "accent" : d.kind === "file" ? "neutral" : tone(d.status);
            return { ok: "var(--ok)", warn: "var(--warn)", err: "var(--err)", accent: "var(--accent)" }[t] ?? "var(--text-3)";
          }} maskColor="rgba(6,9,13,0.55)" />
      )}
    </ReactFlow>
  );
}

export function DepGraph(props: Props) {
  return (
    <div className={`depgraph${props.compact ? " compact" : ""}${props.className ? " " + props.className : ""}`}>
      <ReactFlowProvider><Inner {...props} /></ReactFlowProvider>
    </div>
  );
}
