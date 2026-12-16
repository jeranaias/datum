// Shapes returned by the Datum API (src/datum/api/views.py).

export type Value = number | string | boolean | null | Value[] | { [k: string]: Value };
export type AnalysisStatus = "ok" | "stale" | "upstream" | "never_run" | "baseline" | "unverified";
export type ReqStatus = "pass" | "marginal" | "fail" | "stale" | "unverified";

export interface Actor { kind: "person" | "agent"; name: string; model: string | null; label: string }
/** Server-resolved identity from GET /me (authority is decided server-side, never from client labels). */
export type VerifiedActor =
  | { kind: "person"; human: true; actor: Actor }
  | { kind: "agent"; human: false; actor: Actor };
export interface Tol { abs: number | null; rel: number | null; text: string }

export interface DomainSpec { id: string; label: string; order: number; description: string }
export interface IssuePolicy { block_unverified_requirements: boolean; min_waiver_chars: number }

export interface Project {
  schema_version?: number;
  name: string; description: string; current_issue: string | null; working_issue: string;
  active_variant: string; variants: string[]; issues: string[];
  runner: { priority: string; threads: number; timeout_s: number | null; allow_agent_runs: boolean };
  domains?: DomainSpec[];
  policy?: IssuePolicy;
}

export type ReqStatusCounts = Record<ReqStatus, number>;

export interface Counts {
  analyses: Record<AnalysisStatus, number> & { total: number };
  requirements: ReqStatusCounts;
  parameters: number; runs: number; decisions_pending: number;
}

export interface RunSummary {
  id: string; analysis: string; time: string; actor: Actor; issue: string | null; variant: string | null;
  duration_s: number | null; n_inputs: number; n_outputs: number; latest: boolean;
  status: AnalysisStatus | "superseded"; outputs: Record<string, Value>;
}

export interface GraphNode {
  id: string; kind: "input" | "file" | "analysis" | "output" | "requirement"; label: string; status: string;
  sub: string; ref: string;
}
export interface GraphEdge { id: string; source: string; target: string; stale: boolean }
export interface Graph { nodes: GraphNode[]; edges: GraphEdge[] }

export interface FeedItem { time: string; kind: string; title: string; detail: string; link: string; actor: string | null }

export interface Source { param: string; owner: string; run: string | null; value: Value; status: string; unit: string }
export interface Evidence {
  id: string; requirement: string; result: string; file: string | null; sha256: string | null;
  files?: Record<string, string>;
  run: string | null; note: string; actor: Actor; time: string;
  failures?: FailureItem[]; metrics?: Record<string, Value>; source_kind?: string;
}
export interface FailureItem {
  text: string; label: string; error: string; output: string | null;
  value?: Value; expected?: Value; unit?: string; value_label?: string; expected_label?: string;
}
export interface ReqRow {
  id: string; title: string; expression: string | null; op: string; threshold: number | null; unit: string;
  verification: string; margin?: Tol & { band?: number }; describe: string; status: ReqStatus;
  value: number | null; slack: number | null; detail: string; notes: string; sources: Source[]; evidence: Evidence[];
  threshold_ref: string | null; provisional: string;
  domain?: string; gate?: "block" | "warn" | "info"; waivable?: boolean; block_unverified?: boolean | null;
  what_turns_green?: string; failures?: FailureItem[]; chain?: ChainLink[];
}
export interface ChainInput {
  name: string; label?: string; kind: "param" | "file"; used: Value; current: Value; status: string; detail: string; unit: string;
  owner: string | null;
}
export interface ChainLink {
  param: string; param_label?: string; owner: string; owner_label?: string; value: Value; unit: string; status: string; run: RunSummary | null;
  inputs: ChainInput[]; causes: string[]; issues?: string[]; working_issue?: string;
}
export interface ReqStory {
  word: string; met: boolean; why: string; threshold_text: string; provisional: string;
  next: { title: string; primary?: { label: string; href?: string; action?: string }; card: string; person_only: boolean } | null;
}
export interface ReqDetail extends ReqRow {
  story: ReqStory;
  chain: ChainLink[];
  history: { label: string; time: string | null; status: string; value: number | null }[];
}

export interface HistoryEntry { time: string; value: Value; source: string; actor: string | null; note: string }
export interface ParamRow {
  id: string; name: string; unit: string; value: Value; base_value: Value; variant_values: Record<string, Value>;
  owner: string; owner_status: string; tolerance: Tol; description: string; history: HistoryEntry[];
  consumers: string[]; stale_consumers: string[]; requirements: string[];
}
export type NumericParamRow = ParamRow & { value: number };
export interface ParamDetail extends ParamRow {
  consumer_detail: {
    analysis: string; status: string; run: string | null; used: Value; current: Value; check: string; detail: string;
    runs: { run: string; time: string; used: Value; variant: string | null }[];
  }[];
  issues: { name: string; time: string; value: Value }[];
  runs: { id: string; time: string; value: Value; actor: Actor; variant: string | null }[];
  decisions: DecisionSummary[];
  active_variant: string;
}

export interface Check {
  analysis: string; kind: string; name: string; status: string; used: Value; current: Value; tolerance: string;
  detail: string;
}
export interface AnalysisRow {
  name: string; title: string; command: string | null; status: AnalysisStatus; run: RunSummary | null;
  domain?: string; kind?: "analysis" | "check" | "review" | "gate"; files_glob?: string[]; tolerate_exit_codes?: number[];
  consumes: string[]; produces: string[]; files: string[]; artefacts: string[]; causes: string[];
  stale_inputs: string[]; n_runs: number; manual: boolean;
  reader: { adapter: string; file: string; map: Record<string, string> } | null;
}
export interface AnalysisDetail extends AnalysisRow {
  description: string; cwd: string; checks: Check[]; runs: RunSummary[];
  latest_outputs: { name: string; value: Value; unit: string; owned: boolean }[];
  upstream: string[]; downstream: string[]; requirements: string[];
  file_status: { path: string; exists: boolean; sha256: string | null }[];
}

export interface RunDetail extends Omit<RunSummary, "outputs"> {
  inputs: { name: string; used: Value; current: Value; unit: string; status: string; tolerance: string; owner: string | null }[];
  files: { path: string; label?: string; used: string; current: string | null; status: string }[];
  outputs: { name: string; value: Value; unit: string; owned: boolean }[];
  failures: FailureItem[];
  artefacts: { path: string; sha256: string }[];
  command: string | null; exit_code: number | null; notes: string; log: string; source_sha256: string | null;
  previous: string | null; issues: string[];
}

export interface StaleCell { status: string; used: Value; current: Value; detail: string; kind: string; tolerance: string }
export interface PlanItem { name: string; status: string; command: string | null; collect?: boolean; adapter?: string | null; manual: boolean; why: string[] }
export interface StaleData {
  rows: { name: string; status: AnalysisStatus; causes: string[]; run: string | null }[];
  cols: { id: string; kind: "param" | "file"; unit: string; owner: string | null }[];
  cells: Record<string, StaleCell>;
  details: (Check & { analysis: string })[];
  affected_requirements: string[];
  plan: PlanItem[];
}

export interface DecisionSummary {
  id: string; title: string; status: "proposed" | "approved" | "rejected"; proposed_by: Actor; proposed_at: string;
  approved_by: Actor | null; approved_at: string | null; set: Record<string, Value>; affects: string[]; evidence: string[];
}
export interface RefLink { ref: string; kind: string; link: string | null; label: string; status: string | null }
export interface DecisionDetail extends DecisionSummary {
  change: string; rationale: string; resolution_note: string; evidence_links: RefLink[]; affected: RefLink[];
  changes: { param: string; to: Value; from: Value; unit: string; current: Value; downstream: string[] }[]; impact: string[];
  affected_requirements?: string[];
}

export interface WaivedBlocker {
  id: string; kind: "requirement" | "analysis"; domain: string; status: string;
  value: Value; threshold: Value; detail: string;
}
export interface WaiverRecord {
  id: string; issue: string; blockers: WaivedBlocker[]; reason: string;
  scope: string; mitigation: string; expires: string | null;
  actor: Actor; time: string; sha256: string;
}
export interface ImportedRecord {
  record: string; sha256: string | null; record_time: string | null; note: string;
}
export interface IssueSummary {
  name: string; variant: string; time: string; actor: Actor; parent: string | null; waiver: string | null;
  waiver_id?: string | null; waiver_record?: WaiverRecord | null;
  blocked_unverified?: string[]; gate_summary?: Record<string, ReqStatusCounts>;
  imported?: ImportedRecord | null; signed_off?: boolean;
  counts: Partial<ReqStatusCounts>; n_runs: number; n_files: number; manifest: string; stale: string[]; failing: string[];
}
export interface IssueDetail extends IssueSummary {
  requirements: { id: string; status: string; title: string; describe: string }[];
  parameters: { id: string; value: Value; unit: string; parent: Value; changed: boolean; owner: string | null }[];
  runs: { analysis: string; run: string; sha256: string | null }[];
  files: { path: string; sha256: string }[];
  artefacts: { path: string; sha256: string; produced_by: string | null; kind: string }[];
}
export interface DomainPrecheck {
  id: string; label: string; order: number; ok: boolean;
  counts: ReqStatusCounts;
  stale: string[]; stale_requirements: string[]; failing: string[];
  blocked_unverified: string[]; non_waivable: string[];
}
export interface Precheck {
  variant: string; stale: string[]; stale_requirements: string[]; failing: string[]; marginal: string[];
  unverified: string[]; ok: boolean;
  blocked_unverified?: string[];
  non_waivable: string[];
  waivable_blockers: WaivedBlocker[];
  /** @deprecated Prefer `waivable_blockers` (kept only for backwards-compatible fixtures). */
  blockers?: WaivedBlocker[];
  by_domain?: Record<string, DomainPrecheck>;
}
export type PillarCounts = ReqStatusCounts & { total: number };
export interface PillarSummary {
  id: string; label: string; order: number; status: string; ok: boolean; counts: PillarCounts; blockers: number;
}
export interface ReadinessPillar {
  id: string; label: string; order: number; description: string; status: string; ok: boolean;
  counts: PillarCounts;
  blocking_fail: number;
  blockers: number;
  stale_analyses: { name: string; label: string; status: string; why: string[] }[];
  non_waivable: string[];
  requirements: ReqRow[];
}
export interface ReadinessData {
  project: Project;
  ready: boolean;
  headline: string;
  counts: { pillars_green: number; pillars_total: number; blockers: number; non_waivable: number; requirements: ReqStatusCounts };
  pillars: ReadinessPillar[];
  waivers: WaiverRecord[];
  precheck: Precheck;
}

export interface Labels {
  params: Record<string, { label: string; unit: string; owner: string }>;
  analyses: Record<string, { label: string; owner: string; baseline: string | null }>;
  requirements: Record<string, { label: string; provisional: string }>;
  files?: Record<string, string>;
}

export interface Summary {
  project: Project; counts: Counts; feed: FeedItem[]; latest_runs: RunSummary[];
  pending_decisions: DecisionSummary[]; issues: IssueSummary[];
  stale: { name: string; status: string; causes: string[]; why: string[] }[];
  requirements: ReqRow[]; graph: Graph; ripple: Ripple | null; labels: Labels;
}

export interface Ripple {
  state: "live" | "resolved" | "preview"; node: string; kind: "param" | "file"; id: string; from: Value; to: Value; unit: string;
  time: string | null; actor: string | null; note: string; detail: string;
  depth: Record<string, number>; analyses: string[]; outputs: string[]; requirements: string[]; others: string[];
}

export interface TradeSide { label: string; kind: string; name: string; variant: string; time: string | null }
export interface Trade {
  a: TradeSide; b: TradeSide;
  rows: {
    id: string; title: string; describe: string; unit: string; op: string; threshold: number | null;
    margin?: Tol & { band?: number };
    a: { value: number | null; status: string }; b: { value: number | null; status: string };
    delta: number | null; better: "a" | "b" | null;
  }[];
  params: { id: string; unit: string; a: Value; b: Value; delta: number | null; owner: string }[];
}

export interface Me { mode: string; actor: Actor; human: boolean; version: string }
