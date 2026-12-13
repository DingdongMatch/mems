export type AgentKey = string;

export interface AgentProfile {
  key: AgentKey;
  name: string;
  scope: string;
  namespace: string;
  summary: string;
  sourceIds: string[];
  sourceCount: number;
  summaryCount: number;
  version: string;
  updatedAt: string;
  agentId?: string;
  tenantId?: string | null;
  userId?: string | null;
  namespaceSegments?: string[];
  l1Count?: number;
  l2Count?: number;
}

export interface PipelineLayer {
  layer: string;
  title: string;
  technology: string;
  count: string;
  description: string;
  state: string;
  stateValue: string;
  color: "accent" | "blue" | "purple" | "green";
}

export interface TraceRecord {
  id: string;
  agent: string;
  tenant_id?: string | null;
  user_id?: string | null;
  namespace_segments?: string[];
  step: string;
  status: string;
  steps: string[];
}

export interface ArchiveBatch {
  id: string;
  agent: string;
  count: number;
  time: string;
  status: string;
  scope?: string;
  sourcePointerComplete?: boolean | null;
}

export interface ServiceStatus {
  name: string;
  status: string;
  value: string;
  note: string;
  tone?: "success" | "warning" | "neutral";
}

export interface ConsoleEnvelope {
  generated_at: string;
  status: string;
  organization_id: string | null;
  all_tenants: boolean;
  checks: Record<string, { status: string; detail?: string; value?: string }>;
}

export interface Page<T> extends ConsoleEnvelope {
  items: T[];
  next_cursor: string | null;
  has_more: boolean;
}

export interface AgentDto {
  key: string;
  tenant_id: string | null;
  user_id: string | null;
  agent_id: string;
  namespace_segments: string[];
  summary: string | null;
  source_count: number;
  source_l1_ids: number[];
  summary_count: number;
  l1_count: number;
  l2_count: number;
  version: number | null;
  updated_at: string | null;
  last_activity_at: string | null;
}

export interface KnowledgeItem {
  id: number;
  kind: "profile" | "summary";
  subject_kind?: "owner" | "named" | "legacy_unknown" | null;
  subject?: string | null;
  summary: string;
  source_l1_ids: number[];
  version: number | null;
  first_seen_at: string | null;
  last_verified_at: string | null;
}

export interface OutboxItem {
  id: number;
  event_type: string;
  aggregate_id: string;
  tenant_id: string | null;
  user_id: string | null;
  agent_id: string | null;
  namespace_segments: string[];
  status: string;
  attempts: number;
  available_at: string;
  created_at: string;
  dead: boolean;
  dead_at: string | null;
  owner_present: boolean;
  last_error_category: string | null;
  lease_until?: string | null;
}

export type MemoryCounts = Record<string, number | null>;
export type OutboxCounts = Record<string, Record<string, number>>;

export interface PipelineResponse extends ConsoleEnvelope {
  layers: PipelineLayer[];
  traces: TraceRecord[];
  memory_counts: MemoryCounts;
  outbox_by_type_status: OutboxCounts;
  oldest_pending_at: string | null;
  l0_available: boolean | null;
}

export interface OverviewResponse extends ConsoleEnvelope {
  window: string;
  agents: AgentProfile[];
  layers: PipelineLayer[];
  traces: TraceRecord[];
  memory_counts: MemoryCounts;
  knowledge_counts: MemoryCounts;
  outbox_counts: OutboxCounts;
}

export interface ServicesResponse extends ConsoleEnvelope {
  services: ServiceStatus[];
  configuration: Record<string, string | number | boolean | null>;
}
