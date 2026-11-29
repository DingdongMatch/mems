import {
  agents,
  archiveBatches,
  pipelineLayers,
  services,
  traceRecords,
} from "../data/mock";
import type {
  AgentDto,
  AgentProfile,
  ArchiveBatch,
  ConsoleEnvelope,
  KnowledgeItem,
  OutboxItem,
  OverviewResponse,
  Page,
  PipelineLayer,
  PipelineResponse,
  ServicesResponse,
} from "../data/types";

const apiBase = (import.meta.env.VITE_API_BASE_URL ?? "/v1/console").replace(
  /\/$/,
  "",
);
export const useMock = import.meta.env.VITE_USE_MOCK === "true";
const tokenKey = "mems-console-token";
export const setConsoleToken = (token: string) => {
  if (token) sessionStorage.setItem(tokenKey, token);
  else sessionStorage.removeItem(tokenKey);
};
export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
    public requestId?: string,
  ) {
    super(message);
  }
}

type Params = Record<
  string,
  string | number | boolean | string[] | undefined | null
>;
export const tenantParams = (tenant?: string | null): Params =>
  tenant == null ? { tenant_is_null: true } : { tenant_id: tenant };
export function buildQuery(params: Params = {}) {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === "") continue;
    if (Array.isArray(value)) value.forEach((part) => query.append(key, part));
    else query.set(key, String(value));
  }
  return query.size ? "?" + query.toString() : "";
}

async function request<T>(path: string, params?: Params): Promise<T> {
  const token = sessionStorage.getItem(tokenKey);
  const response = await fetch(apiBase + path + buildQuery(params), {
    headers: {
      Accept: "application/json",
      ...(token ? { Authorization: "Bearer " + token } : {}),
    },
    credentials: "same-origin",
    cache: "no-store",
    signal: AbortSignal.timeout(15_000),
  });
  if (!response.ok) {
    const messages: Record<number, string> = {
      401: "请输入控制台访问令牌",
      403: "当前 identity 超出控制台授权范围",
      404: "资源不存在或控制台未启用",
      422: "筛选或分页参数无效，请重置后重试",
      503: "服务暂不可用，请检查控制台配置和数据库连接",
    };
    throw new ApiError(
      messages[response.status] ?? "控制台接口请求失败：" + response.status,
      response.status,
      response.headers.get("x-request-id") ?? undefined,
    );
  }
  return response.json() as Promise<T>;
}

export const formatTime = (value?: string | null) =>
  value ? new Date(value).toLocaleString("zh-CN", { hour12: false }) : "—";
export const formatCount = (value?: number | null) =>
  value == null ? "—" : value.toLocaleString("zh-CN");
export const scopeLabel = (
  tenant: string | null,
  user: string | null,
  namespace: string[] = [],
) =>
  "组织: " +
  (tenant ?? "未指定 tenant") +
  " · user: " +
  (user ?? "未指定") +
  " · " +
  (namespace.length ? namespace.join(" / ") : "默认分区");
const mapAgent = (item: AgentDto): AgentProfile => ({
  key: item.key,
  name: item.agent_id,
  agentId: item.agent_id,
  tenantId: item.tenant_id,
  userId: item.user_id,
  namespaceSegments: item.namespace_segments,
  scope: scopeLabel(item.tenant_id, item.user_id, item.namespace_segments),
  namespace: item.namespace_segments.join(" / ") || "默认分区",
  summary: item.summary ?? "暂无 L2 长期摘要",
  sourceIds: item.source_l1_ids.map((id) => "L1 #" + id),
  sourceCount: item.source_count,
  summaryCount: item.summary_count,
  l1Count: item.l1_count,
  l2Count: item.l2_count,
  version:
    item.version == null ? "画像版本未记录" : "画像最高版本 v" + item.version,
  updatedAt: formatTime(item.updated_at ?? item.last_activity_at),
});
type LayerDto = Omit<PipelineLayer, "stateValue"> & { state_value: string };
const mapLayer = (item: LayerDto): PipelineLayer => ({
  ...item,
  stateValue: item.state_value,
});
const mockMeta = (): ConsoleEnvelope => ({
  generated_at: new Date().toISOString(),
  status: "healthy",
  organization_id: "acme",
  all_tenants: false,
  checks: { database: { status: "healthy" } },
});
const mockPage = <T>(items: T[]): Page<T> => ({
  ...mockMeta(),
  items,
  next_cursor: null,
  has_more: false,
});
const mockMemory = {
  l1_total: 12400,
  l1_new: 1284,
  pending_vector: 14,
  failed_vector: 1,
  pending_distill: 8,
  pending_archive: 2,
  archive_batches: 842,
  archive_records: 9500,
  archive_batches_new: 53,
  recent_failures: 0,
};
const mockOutbox = {
  vector_sync: { pending: 14, claimed: 1 },
  distill_agent: { pending: 8 },
  archive_agent: { pending: 2 },
};

export const consoleApi = {
  getAgents: async (params: Params = {}): Promise<Page<AgentProfile>> => {
    if (useMock)
      return mockPage(
        agents.filter((item) => item.name.includes(String(params.query ?? ""))),
      );
    const response = await request<Page<AgentDto>>("/agents", params);
    return { ...response, items: response.items.map(mapAgent) };
  },
  getAgentKnowledge: (
    agent: AgentProfile,
    params: Params = {},
  ): Promise<Page<KnowledgeItem>> => {
    if (useMock)
      return Promise.resolve(
        mockPage([
          {
            id: 1,
            kind: "summary",
            summary: agent.summary,
            source_l1_ids: agent.sourceIds.map((id) =>
              Number(id.replace(/\D/g, "")),
            ),
            version: null,
            first_seen_at: null,
            last_verified_at: null,
          },
        ]),
      );
    return request(
      "/agents/" +
        encodeURIComponent(agent.agentId ?? agent.name) +
        "/knowledge",
      {
        ...tenantParams(agent.tenantId),
        user_id: agent.userId,
        namespace: agent.namespaceSegments,
        ...params,
      },
    );
  },
  getPipeline: async (params: Params = {}): Promise<PipelineResponse> => {
    if (useMock)
      return {
        ...mockMeta(),
        layers: pipelineLayers,
        traces: traceRecords,
        memory_counts: mockMemory,
        outbox_by_type_status: mockOutbox,
        oldest_pending_at: null,
        l0_available: true,
      };
    const response = await request<
      Omit<PipelineResponse, "layers"> & { layers: LayerDto[] }
    >("/pipeline", params);
    return { ...response, layers: response.layers.map(mapLayer) };
  },
  getArchives: async (params: Params = {}): Promise<Page<ArchiveBatch>> => {
    if (useMock) return mockPage(archiveBatches);
    const response = await request<
      Page<{
        id: number;
        agent_id: string;
        tenant_id: string | null;
        user_id: string | null;
        namespace_segments: string[];
        record_count: number;
        archived_at: string;
        status: string;
        source_pointer_complete: boolean | null;
      }>
    >("/archives", params);
    return {
      ...response,
      items: response.items.map((item) => ({
        id: String(item.id),
        agent: item.agent_id,
        count: item.record_count,
        time: formatTime(item.archived_at),
        status: item.status === "completed" ? "完成" : item.status,
        scope: scopeLabel(
          item.tenant_id,
          item.user_id,
          item.namespace_segments,
        ),
        sourcePointerComplete: item.source_pointer_complete,
      })),
    };
  },
  getOutbox: (params: Params = {}): Promise<Page<OutboxItem>> =>
    useMock ? Promise.resolve(mockPage([])) : request("/outbox-events", params),
  getOutboxEvent: (id: number): Promise<OutboxItem> =>
    request("/outbox-events/" + id),
  getServices: (): Promise<ServicesResponse> =>
    useMock
      ? Promise.resolve({
          ...mockMeta(),
          services,
          configuration: {
            environment: "demo",
            archive_schedule: "03:00",
            archive_days: 30,
          },
        })
      : request("/services"),
  getOverview: async (): Promise<OverviewResponse> => {
    if (useMock)
      return {
        ...mockMeta(),
        window: "24h",
        agents,
        layers: pipelineLayers,
        traces: traceRecords,
        memory_counts: mockMemory,
        knowledge_counts: { profile: 42, fact: 30, summary: 19, event: 10 },
        outbox_counts: mockOutbox,
      };
    const response = await request<
      Omit<OverviewResponse, "agents" | "layers"> & {
        agents: AgentDto[];
        layers: LayerDto[];
      }
    >("/overview");
    return {
      ...response,
      agents: response.agents.map(mapAgent),
      layers: response.layers.map(mapLayer),
    };
  },
};
