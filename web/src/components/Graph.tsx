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
import { buildGraphIndex, findLineage, type GraphIndex } from "../graphLogic";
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
  const statusText = data.kind === "input" || data.kind === "file" ? KIND_LABEL[data.kind] : statusLabel(data.status);
  return (
    <div className={`gnode k-${data.kind} t-${t}${data.selected ? " sel" : ""}${data.dim ? " dim" : ""}${data.wave !== undefined ? ` wave${data.wave === 0 ? " origin" : ""}` : ""}`}
      style={data.wave !== undefined ? ({ "--d": data.wave } as React.CSSProperties) : undefined}
      title={`${data.label}: ${statusText}`}>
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

export function layout(g: G, compact = false, precomputed?: GraphIndex): { nodes: Node<NData>[]; edges: Edge[]; index: GraphIndex } {
  const index = precomputed ?? buildGraphIndex(g);
  const dg = new dagre.graphlib.Graph();
  dg.setGraph({ rankdir: "LR", nodesep: compact ? 12 : 22, ranksep: compact ? 64 : 96, marginx: 24, marginy: 24 });
  dg.setDefaultEdgeLabel(() => ({}));
  const uniqueNodes = Array.from(index.nodeMap.values());
  for (const n of uniqueNodes) {
    const [w, h] = SIZE[n.kind] ?? [224, 72];
    dg.setNode(n.id, { width: w, height: compact ? h - 12 : h });
  }
  for (const e of index.validEdges) dg.setEdge(e.source, e.target);
  dagre.layout(dg);
  const nodes: Node<NData>[] = uniqueNodes.map((n) => {
    const p = dg.node(n.id);
    const [w, h] = SIZE[n.kind] ?? [224, 72];
    const px = p && Number.isFinite(p.x) ? p.x : 0;
    const py = p && Number.isFinite(p.y) ? p.y : 0;
    const hh = compact ? h - 12 : h;
    return {
      id: n.id, type: "d", data: { ...n, compact }, position: { x: px - w / 2, y: py - hh / 2 },
      width: w, height: hh, draggable: false, connectable: false,
    };
  });
  const edges: Edge[] = index.validEdges.map((e) => ({
    id: e.id, source: e.source, target: e.target, type: "default", animated: e.stale,
    className: e.stale ? "ge stale" : "ge",
    markerEnd: { type: MarkerType.ArrowClosed, width: 14, height: 14, color: e.stale ? "var(--warn)" : "var(--line-strong)" },
  }));
  return { nodes, edges, index };
}

interface Props {
  graph: G; selected?: string | null; onSelect?: (n: GraphNode | null) => void; compact?: boolean; focusKey?: string;
  /** node id -> hops from a changed input; those nodes pulse in a wave, their edges animate */
  ripple?: Record<string, number>; className?: string;
}

const LEGIBLE = 0.78; // below this zoom node labels get hard to read; the minimap gives the overview

function Inner({ graph, selected, onSelect, compact, focusKey, ripple }: Props) {
  const base = useMemo(() => layout(graph, compact), [graph, compact]);
  const resolvedSelected = selected && base.index.nodeMap.has(selected) ? selected : null;
  const lit = useMemo(() => (resolvedSelected ? findLineage(base.index, resolvedSelected) : null), [base.index, resolvedSelected]);
  const prevNodesRef = useRef<Map<string, { node: Node<NData>; base: Node<NData>; selected: boolean; dim: boolean; wave: number | undefined }>>(new Map());
  const prevEdgesRef = useRef<Map<string, { edge: Edge; base: Edge; animated: boolean; className: string }>>(new Map());

  const nodes = useMemo(() => {
    const nextMap = new Map<string, { node: Node<NData>; base: Node<NData>; selected: boolean; dim: boolean; wave: number | undefined }>();
    const out = base.nodes.map((n) => {
      const nextSelected = n.id === resolvedSelected;
      const nextDim = !!lit && !lit.has(n.id);
      const nextWave = ripple?.[n.id];
      const prev = prevNodesRef.current.get(n.id);
      if (prev && prev.base === n && prev.selected === nextSelected && prev.dim === nextDim && prev.wave === nextWave) {
        nextMap.set(n.id, prev);
        return prev.node;
      }
      const node: Node<NData> = {
        ...n,
        data: { ...n.data, selected: nextSelected, dim: nextDim, wave: nextWave },
      };
      nextMap.set(n.id, { node, base: n, selected: nextSelected, dim: nextDim, wave: nextWave });
      return node;
    });
    prevNodesRef.current = nextMap;
    return out;
  }, [base.nodes, resolvedSelected, lit, ripple]);

  const edges = useMemo(() => {
    const nextMap = new Map<string, { edge: Edge; base: Edge; animated: boolean; className: string }>();
    const out = base.edges.map((e) => {
      const rip = !!ripple && e.source in ripple && e.target in ripple;
      const nextAnimated = Boolean(e.animated || rip);
      const nextClassName = `${e.className}${rip ? " ripple" : ""}${lit && !(lit.has(e.source) && lit.has(e.target)) ? " dim" : ""}`;
      const prev = prevEdgesRef.current.get(e.id);
      if (prev && prev.base === e && prev.animated === nextAnimated && prev.className === nextClassName) {
        nextMap.set(e.id, prev);
        return prev.edge;
      }
      const edge: Edge = { ...e, animated: nextAnimated, className: nextClassName };
      nextMap.set(e.id, { edge, base: e, animated: nextAnimated, className: nextClassName });
      return edge;
    });
    prevEdgesRef.current = nextMap;
    return out;
  }, [base.edges, lit, ripple]);
  const rf = useReactFlow();
  // Fit the selected node and its direct neighbours (a readable zoom); the rest of its lineage stays lit.
  const fitIds = useMemo(() => {
    if (!resolvedSelected || compact) return undefined;
    const ids = new Set<string>([resolvedSelected]);
    for (const target of base.index.down.get(resolvedSelected) ?? []) ids.add(target);
    for (const source of base.index.up.get(resolvedSelected) ?? []) ids.add(source);
    return [...ids].map((id) => ({ id }));
  }, [base.index, resolvedSelected, compact]);
  const firstFit = useRef(true);
  useEffect(() => {
    let cancelled = false;
    const dur = compact || firstFit.current ? 0 : 240;
    const t = window.setTimeout(async () => {
      if (cancelled) return;
      const ns = base.nodes;
      if (ns.length === 0) {
        firstFit.current = false;
        return;
      }
      await rf.fitView({ padding: 0.14, duration: dur, maxZoom: 1.15, nodes: fitIds });
      if (cancelled) return;
      // Whole-graph fit on a big project shrinks labels below legibility: hold a readable zoom
      // around the middle of the graph instead, and let the minimap carry the overview.
      if (!compact && !fitIds && rf.getZoom() < LEGIBLE) {
        let minX = Infinity, minY = Infinity, maxY = -Infinity;
        for (const n of ns) {
          if (n.position.x < minX) minX = n.position.x;
          if (n.position.y < minY) minY = n.position.y;
          if (n.position.y > maxY) maxY = n.position.y;
        }
        const stale = ns.filter((n) => n.data.kind === "analysis" && n.data.status !== "ok" && n.data.status !== "baseline");
        const focus = stale.length ? stale : ns;
        const cx = focus.reduce((a, n) => a + n.position.x + (n.width ?? 0) / 2, 0) / focus.length;
        const cy = (minY + maxY) / 2;
        if (Number.isFinite(cx) && Number.isFinite(cy) && Number.isFinite(minX)) {
          rf.setCenter(Math.max(cx, minX + 500), cy, { zoom: LEGIBLE, duration: dur });
        }
      }
      firstFit.current = false;
    }, 30);
    return () => {
      cancelled = true;
      window.clearTimeout(t);
    };
  }, [rf, focusKey, base.nodes, fitIds, compact]);

  return (
    <ReactFlow nodes={nodes} edges={edges} nodeTypes={nodeTypes} minZoom={0.15} maxZoom={2.2}
      nodesDraggable={false} nodesConnectable={false} elementsSelectable={!compact}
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
    <div className={`depgraph${props.compact ? " compact" : ""}${props.className ? " " + props.className : ""}`}
      aria-label={props.compact ? "Dependency graph preview" : "Interactive dependency graph"}>
      <ReactFlowProvider><Inner {...props} /></ReactFlowProvider>
    </div>
  );
}
