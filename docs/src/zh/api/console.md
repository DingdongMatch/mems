# 控制台 API

Mems 控制台是面向内部运维的全局只读观测工具。前端使用 Ant Design，通过 /v1/console 查询现有 PostgreSQL、Redis、Qdrant 和后台任务状态；不新增监控数据库，也不提供手动蒸馏、编辑、删除或重放入口。

## 启动

先在仓库根目录配置并启动 API。前端开发运行 cd console && npm ci && npm run dev，访问 http://127.0.0.1:8219/console/；/v1 由 Vite 同源代理至 8210。

执行 cd console && npm ci && npm run build 后重启 API，可从 http://127.0.0.1:8210/console/ 同源访问构建产物和页面深链接。CONSOLE_STATIC_PATH 默认 console/dist，可改为绝对路径。前端默认真实数据；只有显式 VITE_USE_MOCK=true 才启用演示数据。

## 访问与组织范围

- CONSOLE_ENABLED=false：控制台 API 返回 404。
- CONSOLE_TENANT_ID：未设置时观测所有 tenant，包括 tenant_id=NULL；设置后限定到指定 tenant；不要设为空字符串。
- CONSOLE_ACCESS_TOKEN：可选的共享 Bearer 访问令牌。配置后，所有控制台 API 都要求 Authorization: Bearer …；生产环境未配置令牌返回 503。令牌仅用于控制台，不改变公开记忆 API 的认证约定。
- 开发环境未设置令牌时允许本地接入。共享令牌的审计主体是 internal-operator；企业 SSO 应替换 get_console_principal 依赖并提供可信操作员身份。
- 全局模式支持 tenant_id 参数收窄到具体 tenant，或 tenant_is_null=true 仅选择 NULL tenant。二者同时提供返回 422。配置了 CONSOLE_TENANT_ID 后，越出该 tenant 的查询返回 403。
- 不带筛选的目录/汇总覆盖授权范围内的所有 tenant、user 和 namespace。全局模式指定 agent_id 时必须明确 tenant_id 或 tenant_is_null=true；前端选择 identity 时自动携带 tenant。user_id 省略精确匹配 NULL，namespace 省略精确选择默认分区。
- namespace 使用重复参数传递，例如 namespace=projects&namespace=demo；需要同时选择 agent_id，不搜索子路径。规范 identity + namespace 最多 512 UTF-8 字节。

控制台只返回 L2 摘要及必要证据 ID；不会返回 L1 正文/messages、Outbox payload、原始异常、owner 标识、内部 namespace 键或 L3 文件路径。aggregate_id 为不可逆的 ref 引用。控制台响应不进入 body 调试日志；读取审计记录主体、identity、namespace 摘要和 request_id。

## 接口

| GET 路径（前缀 /v1/console） | 参数 | 内容 |
| --- | --- | --- |
| /overview | window=24h/7d/30d；identity 筛选 | 滚动窗口写入/归档批次、L0–L3、知识计数、Outbox 分布、近期 L1 状态及 Agent 摘要预览 |
| /agents | query、user_id、agent_id、namespace、limit、cursor | 按完整 identity/namespace 列出目录、L1/L2 计数、去重来源数、最新长期摘要、有效画像最高版本 |
| /agents/{agent_id}/knowledge | user_id、namespace、type=summary/profile、limit、cursor | 默认长期摘要；显式 profile 返回有效画像项的值、来源 ID 和真实版本 |
| /pipeline | user_id、agent_id、namespace | 各层数量、pending/failed、最老 pending、Outbox 类型/状态分布、最近 20 条 L1 状态快照 |
| /outbox-events | status=pending/claimed/done/dead、event_type、identity、limit、cursor | 安全事件元数据与重试/租约时间 |
| /outbox-events/{event_id} | identity 筛选 | 安全事件详情与 lease_until；不可见资源返回 404 |
| /archives | identity、start_date、end_date、limit、cursor | 按 [start_date,end_date) 筛选已提交归档批次，不读取文件正文 |
| /services | 当前观测范围 | 数据依赖健康、当前 API 进程 Worker/Scheduler、Embedding/LLM 配置与非敏感运行配置 |

身份字段不会被拼接成业务权限；控制台的组织授权由服务端主体决定。没有组织归属的全局 distill_due 触发器纳入全局事件列表和统计，但不纳入限定 tenant 的查询。

## 响应与分页

所有集合/汇总包含 generated_at（UTC ISO 8601）、organization_id、all_tenants、status 和 checks。all_tenants=true 表示全局；organization_id=null 且 all_tenants=false 表示仅 NULL tenant。集合另含 items、next_cursor、has_more；limit 默认 20，范围 1–100。cursor 为不透明游标，绑定接口、组织、identity 与筛选条件；更改筛选后必须重置 cursor。

~~~json
{
  "generated_at": "2026-11-29T02:00:00Z",
  "organization_id": "acme",
  "all_tenants": false,
  "status": "healthy",
  "checks": {"database": {"status": "healthy"}},
  "items": [],
  "next_cursor": null,
  "has_more": false
}
~~~

指标定义：

- l1_new：窗口内已提交的 L1 行数；不是 API 请求数。
- pending_vector / failed_vector：未归档 L1 中 vector_status=pending/failed 的数量。
- pending_distill：未蒸馏且未归档的 L1 数量；即使 LLM 关闭也可能大于 0，不代表正在运行。
- pending_archive：未归档且创建时间早于 ARCHIVE_DAYS 截止点的 L1 数量，不等于待归档批次数。
- archive_records：已提交 L3 批次 record_count 之和；archive_batches_new 为窗口内已提交批次数，不计算未采集的“成功率”。
- L2 总量：有效 Profile + 有效 Fact + Event + Summary；版本链中的旧 Profile/Fact 不计为有效知识。
- Agent source_count：当前有效 L2 的不同来源 L1 ID 数量，不等于 L1 总量。
- recent_failures：窗口内 dead_at 进入死信的事件，不是当前重试数。

## 已知观测边界

Redis 只检查连通性，L0 数量为 null。Worker 只观测当前 API 进程 task；未采集独立 Worker 的心跳或实例数。Embedding/LLM 只展示配置状态，不发送推理/计费请求。轨迹是当前持久化状态，不是逐次 claim/重试的历史日志。

Summary 模型尚无版本列，summary.version=null；Agent 目录 version 表示有效 Profile 的最高版本，不是伪造的摘要版本。source_pointer_complete=null 表示未扫描验证 JSONL，不能展示为 100%。

## 降级与错误

数据库检查或 SQL 聚合失败时，集合/汇总仍返回 HTTP 200、status=degraded，未知计数为 null，items 为空，并附 checks.database。其他依赖失败时保留可读取的 SQL 指标。事件详情无法读取数据库时返回 503，避免把不可用伪装为不存在。

401 要求认证；403 为越出配置的 tenant 范围；404 为资源不可见或控制台关闭；422 为非法 identity/namespace、时间范围或 cursor；500 返回通用错误与 request_id，不返回异常正文。查询不会执行模型推理或写事务。
