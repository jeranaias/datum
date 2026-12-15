export interface SiteCounts {
  pillars: number | null;
  analyses: number | null;
  analysesStale: number | null;
  requirements: number | null;
  runs: number | null;
  decisions: number | null;
  issues: number | null;
  adapters: number | null;
  importers: number | null;
  mcpTools: number | null;
  uiSections: number | null;
}

export interface PillarCounts {
  pass?: number;
  marginal?: number;
  fail?: number;
  stale?: number;
  unverified?: number;
  total?: number;
}

export interface RequirementRow {
  id: string;
  title: string;
  status: string;
  value: number | string | null;
  unit: string;
  describe: string;
  waivable: boolean;
  turns_green: string;
  worst_failure?: string | null;
}

export interface PillarRow {
  id: string;
  title: string;
  status: string;
  counts: PillarCounts;
  blockers: number;
  stale_analyses: string[];
  requirements: RequirementRow[];
}

export interface StaleRow {
  analysis: string;
  kind: string;
  input: string;
  detail: string;
}

export interface IssueRow {
  name: string;
  variant: string;
  time: string;
  actor: string;
  manifest_sha256: string;
  pack_rel: string | null;
}

export interface SiteData {
  hasDemoData: boolean;
  commit: string;
  project: {
    name?: string;
    current_issue?: string | null;
    active_variant?: string;
  };
  counts: SiteCounts;
  pillars: PillarRow[];
  staleRows: StaleRow[];
  ripple: Record<string, unknown> | null;
  issues: IssueRow[];
}

export interface DemoBuildStatus {
  built: boolean;
  reason: string | null;
  exitCode?: number;
  generated_at?: string;
  app?: string | null;
  packs?: string[];
}

export function asSiteData(raw: unknown): SiteData {
  if (!raw || typeof raw !== 'object') {
    throw new Error('site.json must be an object');
  }
  const d = raw as Partial<SiteData>;
  if (!d.counts || typeof d.counts !== 'object') {
    throw new Error('site.json is missing counts object');
  }
  return {
    hasDemoData: Boolean(d.hasDemoData),
    commit: typeof d.commit === 'string' && d.commit ? d.commit : 'unavailable',
    project: d.project ?? {},
    counts: d.counts as SiteCounts,
    pillars: Array.isArray(d.pillars) ? d.pillars : [],
    staleRows: Array.isArray(d.staleRows) ? d.staleRows : [],
    ripple: d.ripple ?? null,
    issues: Array.isArray(d.issues) ? d.issues : [],
  };
}

export function asDemoBuildStatus(raw: unknown): DemoBuildStatus {
  if (!raw || typeof raw !== 'object' || typeof (raw as DemoBuildStatus).built !== 'boolean') {
    throw new Error('demo.json is invalid: boolean "built" field is required');
  }
  return raw as DemoBuildStatus;
}

/** Render a live count, or "unknown" when the snapshot did not provide one (never a made-up number). */
export function countText(v: number | null | undefined): string {
  return typeof v === 'number' && Number.isFinite(v) ? String(v) : 'unknown';
}
