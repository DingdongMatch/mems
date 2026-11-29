import type {
  AgentProfile,
  ArchiveBatch,
  PipelineLayer,
  ServiceStatus,
  TraceRecord,
} from "./types";

export const agents: AgentProfile[] = [
  {
    key: "support",
    name: "agent-support",
    scope: "组织: acme · user: u-2048 · 默认分区",
    namespace: "默认分区",
    summary:
      "偏好简洁、可执行的答复；涉及排障时希望先给结论，再附复现步骤与证据。",
    sourceIds: ["L1 #8421", "L1 #8360"],
    sourceCount: 42,
    summaryCount: 8,
    version: "L2 版本 v3",
    updatedAt: "2026-11-28 14:31",
  },
  {
    key: "research",
    name: "agent-research",
    scope: "组织: acme · user: u-1190 · namespace: projects/research",
    namespace: "projects/research",
    summary:
      "关注论文与原始资料的可追溯性；偏好先比较证据质量，再给出综合判断。",
    sourceIds: ["L1 #8418", "L1 #8391"],
    sourceCount: 67,
    summaryCount: 5,
    version: "L2 版本 v5",
    updatedAt: "2026-11-28 14:28",
  },
  {
    key: "sales",
    name: "agent-sales",
    scope: "组织: acme · user: u-332 · namespace: accounts/enterprise",
    namespace: "accounts/enterprise",
    summary:
      "沟通风格直接、重视下一步行动；客户方案需要突出价值、风险和落地节奏。",
    sourceIds: ["L1 #8402", "L1 #8324"],
    sourceCount: 31,
    summaryCount: 6,
    version: "L2 版本 v2",
    updatedAt: "2026-11-28 14:12",
  },
];

export const pipelineLayers: PipelineLayer[] = [
  {
    layer: "L0",
    title: "热缓存",
    technology: "Redis",
    count: "46",
    description: "活跃会话快照",
    state: "TTL 正常",
    stateValue: "在线",
    color: "accent",
  },
  {
    layer: "L1",
    title: "记忆账本",
    technology: "SQL + Qdrant",
    count: "12.4k",
    description: "情景记忆 · 向量副本",
    state: "同步待办",
    stateValue: "14 条",
    color: "blue",
  },
  {
    layer: "L2",
    title: "知识层",
    technology: "蒸馏",
    count: "3.1k",
    description: "画像 · 事实 · 事件 · 摘要",
    state: "蒸馏任务",
    stateValue: "运行中",
    color: "purple",
  },
  {
    layer: "L3",
    title: "长期档案",
    technology: "JSONL",
    count: "842",
    description: "可追溯、可再蒸馏",
    state: "最近归档",
    stateValue: "03:00",
    color: "green",
  },
];

export const traceRecords: TraceRecord[] = [
  {
    id: "8421",
    agent: "agent-support",
    step: "向量同步",
    status: "完成",
    steps: [
      "L1 主记录已提交 · 14:32:07",
      "Outbox 已 claim · vector_sync / worker-01",
      "Qdrant 副本已同步 · 14:32:08",
      "L2 蒸馏 / L3 归档 · 按计划继续",
    ],
  },
  {
    id: "8418",
    agent: "agent-research",
    step: "定向蒸馏",
    status: "处理中",
    steps: [
      "L1 主记录已提交 · 14:31:44",
      "Outbox 已 claim · distill_agent / worker-01",
      "结构化提取处理中 · 预计稍后完成",
      "提交后更新 L2 版本与来源指针",
    ],
  },
  {
    id: "8402",
    agent: "agent-sales",
    step: "向量同步",
    status: "等待重试",
    steps: [
      "L1 主记录已提交 · 14:28:10",
      "向量同步暂时失败 · 第 2 次尝试",
      "事件退避后重新进入 pending",
      "超过最大尝试次数后进入死信",
    ],
  },
];

export const archiveBatches: ArchiveBatch[] = [
  {
    id: "batch-20261127-01",
    agent: "agent-support",
    count: 42,
    time: "今天 03:02",
    status: "完成",
  },
  {
    id: "batch-20261127-02",
    agent: "agent-research",
    count: 18,
    time: "今天 03:04",
    status: "重试中",
  },
  {
    id: "batch-20261126-08",
    agent: "agent-sales",
    count: 31,
    time: "昨天 03:01",
    status: "完成",
  },
  {
    id: "batch-20261126-07",
    agent: "agent-support",
    count: 26,
    time: "昨天 03:00",
    status: "完成",
  },
];

export const services: ServiceStatus[] = [
  {
    name: "Mems API",
    status: "正常",
    value: "HTTP 200",
    note: "健康检查通过 · 约 38 ms",
  },
  {
    name: "PostgreSQL",
    status: "正常",
    value: "已连接",
    note: "SQL 指标可读取",
  },
  { name: "Redis · L0", status: "正常", value: "已连接", note: "缓存读写可用" },
  { name: "Qdrant", status: "正常", value: "已连接", note: "向量集合可访问" },
  {
    name: "Outbox Worker",
    status: "运行中",
    value: "1 个实例",
    note: "租约续期正常 · 无死信",
  },
  {
    name: "Scheduler",
    status: "运行中",
    value: "归档计划已注册",
    note: "每日 03:00",
  },
  {
    name: "Embedding",
    status: "正常",
    value: "可用",
    note: "向量生成配置已加载",
  },
  {
    name: "LLM 蒸馏",
    status: "按配置",
    value: "可选能力",
    note: "未配置时写入与查询仍可工作",
    tone: "neutral",
  },
];

export const recentEvents = [
  {
    time: "14:32:08",
    label: "向量副本同步完成",
    detail: "agent-support · L1 记忆 #8421",
    tone: "success",
  },
  {
    time: "14:31:52",
    label: "高价值记忆进入定向蒸馏",
    detail: "agent-research · importance 0.91",
    tone: "info",
  },
  {
    time: "14:30:19",
    label: "归档批次等待重试",
    detail: "agent-sales · 第 2 次尝试",
    tone: "warning",
  },
];
