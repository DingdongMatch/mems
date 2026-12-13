# Mems 控制台设计方案

状态：首期前后端已实现（v0.4，全局观测）\
日期：2026-11-29\
关联原型：../prototypes/mems-console.html

## 1. 产品定位与首期边界

Mems 控制台是面向内部运维的全局只读观测工具，用于回答三个问题：系统现在是否健康、记忆处理到哪一步、每个 Agent 已经沉淀了什么知识。它展示 Mems 的 L0–L3 状态、Outbox 处理进度、归档批次和 Agent 的 L2 画像摘要。

首期范围已经收敛为：

- 默认观测所有 tenant（含 NULL tenant）。CONSOLE_TENANT_ID 可限制到单个 tenant；查询可在授权范围内收窄。公开记忆 API 的身份隔离不变。
- 五个只读菜单：系统总览、Agent 画像、记忆流水线、归档观测、服务状态。
- 画像详情默认只显示 L2 摘要、identity 范围、更新时间和来源 L1 ID；Summary 暂无版本列，返回 version=null，目录中的版本只表示有效 Profile 的最高版本；不默认展开 L1 原文、messages、事实明细、事件明细或冲突日志。
- 不提供手动蒸馏、记忆编辑、删除、重放和归档操作。现有记忆 API 继续服务外部调用方，控制台首期不暴露写入口。
- 页面数据来自服务端读模型，明确区分正常、降级、无数据和加载失败状态。

控制台不接管 Agent 会话上下文、任务计划或临时变量，也不把运行时状态写入 Mems。

## 2. 现有能力与本次补齐

- 已有 GET /v1/mems/status 和 GET /v1/mems/health，可提供依赖健康、部分队列和 L2 统计。
- 已有 /v1/memories、/v1/memories/search 和 /v1/redistillation-runs。其中再蒸馏接口继续保留给受控的外部调用方，但首期控制台不调用、不包装，也不提供手动触发按钮。
- Outbox 已实现事务入队、claim、租约、重试和死信；本次新增控制台事件分页、聚合计数和归档批次查询。
- 新增只读 SQL 投影仓储，补齐 Agent 目录、摘要读模型、来源 ID 汇总、归档批次和流水线聚合；不加载 L1 原文或 Outbox payload。
- 控制台已有独立 Bearer 认证依赖和服务端可选 tenant 范围限制；生产环境未配置 CONSOLE_ACCESS_TOKEN 时返回 503。当前是内部共享令牌，不是企业 SSO；后续可替换 get_console_principal 接入可信 SSO/OIDC 主体。

## 3. 信息架构与页面职责

| 菜单 | 页面重点 | 主要信息 |
| --- | --- | --- |
| 系统总览 | 快速判断整体健康与积压 | L1 写入量、待处理 Outbox、已提交归档批次、L0–L3 汇总、最近事件、Agent 摘要速览 |
| Agent 画像 | 查看指定 identity 的 L2 知识 | Agent 目录、组织/用户/namespace 范围、L2 摘要、来源 L1 ID、有效画像最高版本和更新时间 |
| 记忆流水线 | 定位一条记忆停在哪一步 | L0–L3 状态、Outbox 类型和状态计数、单条 L1 处理轨迹、重试与死信状态 |
| 归档观测 | 检查长期保存与自动处理 | L3 批次、记录数、归档时间、已提交状态、来源指针验证状态（未采集则为未知） |
| 服务状态 | 判断依赖故障范围 | API、PostgreSQL、Redis、Qdrant、worker、scheduler、Embedding/LLM 配置状态 |

全站显示全局/限定 tenant 范围、数据更新时间和“演示/真实数据”标识。流水线和归档页支持完整 identity 筛选；目录选择会精确绑定 tenant、user、agent 和 namespace，同名 Agent 不跨 tenant 合并。

## 4. 技术选型

| 范围 | 建议 | 选择原因 |
| --- | --- | --- |
| Web 前端 | React + TypeScript + Vite | 适合五个路由的单页管理台，类型边界清楚，静态构建后无需额外 Node 运行时 |
| UI 框架 | Ant Design | 覆盖后台常用的 Card、Statistic、Table、Descriptions、Tag、Timeline/Steps 和响应式 Layout，首版交付速度快且可通过主题 token 定制 |
| 页面路由 | React Router | 共享应用外壳，支持深链接、刷新和浏览器前进/后退 |
| 服务端数据 | TanStack Query | 统一缓存、轮询、加载/错误状态和手动刷新，避免重复维护服务端状态 |
| 图表 | 首期使用 Ant Design 统计与状态组件 | 当前没有历史时序采集，不绘制虚构趋势；后续有真实时序数据时再按需引入 ECharts |
| 样式 | Ant Design ConfigProvider + CSS variables | 用主题 token 统一色板、圆角和密度，保留原型的浅色低饱和视觉与响应式布局 |
| 后端 | 现有 FastAPI + Pydantic v2 | 复用依赖注入、OpenAPI、错误处理和现有状态端点 |
| 数据访问 | Console read service + SQLModel 只读仓储 | 路由只做 HTTP 映射，聚合、筛选和游标分页集中在应用层 |
| 部署 | Vite 静态产物 + 同源反向代理 | 浏览器只访问一个可信 origin，/v1 由网关转发到 FastAPI |

前端已放在独立 console/ 工程，docs/ 继续承担 VitePress 文档站职责。依赖版本按仓库锁文件策略固定，默认连接 /v1/console/* 真实读接口；仅显式 VITE_USE_MOCK=true 时启用演示数据，网络错误不自动回退 mock。

## 5. 工程架构

请求链路：浏览器 → 同源静态服务/可选网关 → FastAPI Console Bearer 认证及可选 tenant 范围限制 → ConsoleQueryService → ConsoleReadRepository 与依赖健康端口 → PostgreSQL、Redis、Qdrant、Scheduler。开发 Vite 端口为 8219，代理到 API 8210；构建后可由 FastAPI 在 /console/ 同源托管。

实际代码组织：

- console/src/main.tsx、console/src/components：路由、布局、identity 选择、加载/错误/认证/降级与分页组件。
- console/src/pages：Overview、Profiles、Pipeline、Archives、Services 五个页面。
- console/src/api/client.ts、console/src/data/types.ts：类型契约、错误映射、请求封装及显式 mock 切换。
- src/mems/interfaces/api/console.py：八个只读路由与安全错误映射。
- src/mems/domain/console.py：ConsolePrincipal、ConsoleScope 与响应 DTO。
- src/mems/application/console_search_service.py：聚合读用例、筛选、游标分页和 DTO 组装。
- src/mems/domain/ports.py：ConsoleReadRepository 与 ConsoleHealthPort 只读端口。
- src/mems/infrastructure/persistence/repositories/console_read.py：SQL 聚合、identity 过滤和游标查询。
- src/mems/interfaces/api/console_dependencies.py：认证、全局/限定 tenant 范围与精确 identity 校验与查询服务装配。
- src/mems/infrastructure/external/console_health.py：依赖检查、当前进程 Worker/Scheduler 观测，不发送模型推理请求。
- src/mems/interfaces/api/console_static.py：静态资源及五个页面深链接；缺失资源保持 404。

ConsolePrincipal 声明全局观测权限或单个 tenant 限制；请求中的 tenant_id/tenant_is_null、user_id、agent_id、namespace 只能在授权范围内收窄。响应 all_tenants 区分全局范围和 NULL tenant。全局模式按 agent_id 查询必须明确 tenant_id 或 tenant_is_null=true，前端自动携带完整 identity。前端不接收或生成内部 canonical namespace。列表查询使用一次聚合查询或有界的多次查询，避免 N+1；首期不新增监控数据库。

## 6. 新增接口设计

统一前缀为 /v1/console。响应时间戳使用 UTC ISO 8601；列表使用 cursor + limit，limit 有服务端硬上限。namespace 以重复 query 参数传入路径段；指定 agent 时，省略 namespace 只查询该 identity 默认分区，省略 user_id 精确匹配 NULL。未指定 agent 的目录/汇总覆盖授权范围内的全部 tenant/user/namespace，不支持单独按 namespace 扩大查询。

### 6.1 首期只读接口

| 接口 | 用途与主要参数 | 返回摘要 |
| --- | --- | --- |
| GET /v1/console/overview | window、可选 user_id/agent_id 筛选 | generated_at、L1 总量/新增量、待同步/待蒸馏/待归档、Outbox 按状态和类型计数、近期死信、L2 摘要计数、依赖状态 |
| GET /v1/console/agents | query、user_id、limit、cursor | Agent identity、namespace 摘要、L1/L2 计数、最近活动时间；返回授权观测范围内记录，tenant 保持独立 |
| GET /v1/console/agents/{agent_id}/knowledge | user_id、namespace、type=profile 或 summary、limit、cursor | L2 摘要项、更新时间、source_l1_ids；Summary.version=null，Profile 返回真实版本；不返回 L1 原始 messages、事实/事件明细 |
| GET /v1/console/pipeline | 可选 user_id、agent_id、namespace | L0 可用性、L1 vector/archive 状态数、待蒸馏数、Outbox 类型/状态汇总、最老待处理时间 |
| GET /v1/console/outbox-events | status、event_type、identity 筛选、limit、cursor | 事件 ID、类型、聚合对象、状态、attempts、创建/下次可用时间、死信标记；默认不返回 payload 和原始异常 |
| GET /v1/console/outbox-events/{event_id} | 事件 ID | 当前状态、owner 是否存在、租约/重试时间、通用错误类别；不暴露凭据、原文和任意 payload |
| GET /v1/console/archives | identity、时间范围、limit、cursor | 批次 ID、时间范围、记录数、已提交状态、archived_at、来源指针验证状态（未采集为 null）；不返回服务器路径或归档原文 |
| GET /v1/console/services | 当前观测范围 | 依赖健康、当前进程任务状态、非敏感配置；不返回独立 Worker 实例数 |

新增 GET /v1/console/services，返回依赖健康、当前 API 进程 Worker/Scheduler、Embedding/LLM 配置状态及非敏感配置；通过依赖注入复用既有端口，不经 HTTP 请求 status/health。总览和流水线复用只读 SQL 聚合，提供 Outbox 分布、滚动窗口写入数和归档统计，不宣称已有历史趋势。Redis 不支持安全的全局分页目录，首期只展示 L0 健康状态，不用全量扫描伪造活跃会话数。

典型响应结构：

- overview：status、generated_at、all_tenants、window、memory_counts、outbox_counts、knowledge_counts、checks。
- agents：items[{organization_id, user_id, agent_id, namespace_segments, l1_count, summary_count, source_count, last_activity_at}]、next_cursor。
- knowledge：items[{id, kind, summary, source_l1_ids, first_seen_at, last_verified_at, version}]、next_cursor。
- pipeline：layers[{layer, total, pending, failed}]、outbox_by_type_status、oldest_pending_at。

### 6.2 明确不进入首期的接口

控制台首期不新增 POST /v1/console/redistill-jobs，也不把现有同步 POST /v1/redistillation-runs 包装成按钮。若后续出现运营触发需求，再单独设计持久化 job、幂等键、审计记录和权限等级；该需求不影响首期只读接口。

Outbox 当前只保留事件最新状态。首期详情 API 展示已有字段；若未来需要逐次 claim、续租、失败和重试的完整时间线，再新增 mems_outbox_attempt/history 表。

### 6.3 错误约定

- 401：未认证；403：超出配置的 tenant 范围；404：资源不存在或对当前主体不可见。
- 422：identity、namespace、时间范围或分页参数不合法；500：通用错误正文和 request_id；503：生产认证未配置，或事件详情的数据库不可用。应用层尚未实现 429 限流，可在同源网关部署。
- 单个依赖不可用时，返回部分数据和对应 checks 状态；未知计数用 null，不用 0 伪装正常。

## 7. 身份、安全与隐私

1. 当前使用 CONSOLE_ACCESS_TOKEN 共享 Bearer 令牌，生产必须配置；前端由认证入口录入，保存在当前标签页 sessionStorage，不打包到 VITE_*。如需每位操作员身份，可在 get_console_principal 接入企业 OIDC/SSO；可信网关必须剥离客户端伪造身份头。
2. ConsolePrincipal 声明全局只读权限或限定 tenant；首期不声明已实现多角色授权。CONSOLE_TENANT_ID 未配置即拥有全局观测范围，配置后请求参数只能收窄，不能越出该 tenant。
3. 首期角色以只读运维为主，默认不给“查看记忆原文”权限。手动蒸馏、编辑和删除不属于首期角色能力。
4. 画像摘要可能包含个人或客户信息。列表只展示必要摘要、实际存在的画像版本和来源 L1 ID；控制台读取日志不记录正文、完整 payload、canonical namespace、密钥或原始堆栈；HTTP body 调试开启时也不采集控制台正文，cursor query 参数脱敏。
5. 控制台访问、画像查看和未来的操作入口都应记录主体、目标 identity、时间和 request_id；审计记录按相同组织范围保护。
6. 前端、API 同源部署，生产不启用宽泛 CORS；身份过滤、分页上限和可查询时间范围全部由服务端执行。

## 8. 实时性与性能

- MVP 用 TanStack Query 轮询：overview/status 每 15 秒，详情列表每 30 秒或手动刷新；窗口失焦时暂停或降低频率。
- 使用 cursor 分页，不一次加载全部 Agent、Outbox 或归档记录；筛选条件变化时重置 cursor。
- 总览只返回 UI 使用的字段，不把 Outbox payload、L1 messages 或 L3 文件传给浏览器。
- 首期不引入 WebSocket。后续若轮询负载或实时性要求明确，再评估只发送事件 ID 和状态提示的 SSE。
- 用 EXPLAIN 和生产级数据规模验证索引；必要时为 outbox 状态、类型、available_at、id 及知识 identity/时间字段增加索引。

## 9. 实施阶段与验收

阶段 A–C 的首期实现已完成，详细接口与运行方式见 console/README.md 和 docs/src/zh/api/console.md。以下保留分阶段验收口径；企业 SSO、历史时序采集、深色主题及生产容量评估不作为当前已实现能力。

阶段 A：身份与数据契约。确定 Bearer/可替换 SSO 信任边界、全局/限定 tenant 范围、只读权限；补充 ConsolePrincipal、Pydantic schemas、读仓储协议和 fixtures。验收：越权 identity 返回 403/404，namespace 精确匹配，不搜索子路径。

阶段 B：只读后端。实现 overview、agents、knowledge、pipeline、outbox-events、archives，复用 status/health。验收：聚合和页面指标定义一致，分页稳定，无 N+1，无 payload/file path 泄露，DB 降级返回 null 与检查状态。

阶段 C：前端页面。按 HTML 原型拆成五个路由；补充加载骨架、空状态、错误重试、权限不足、浅/深色和移动端布局。验收：导航、刷新、深链接、Agent/identity 筛选工作；所有页面只读。

阶段 D：上线观测。先部署只读版本，监控 API 延时、SQL 查询、轮询负载和授权拒绝。手动蒸馏 job、原文查看和更细粒度审计另立需求评审。

测试覆盖：FastAPI 路由响应与校验、仓储过滤/聚合/游标边界、组织与 identity 越权、部分依赖故障、前端路由/加载/空态/轮询/筛选交互，以及生产静态构建。

## 10. 已确认的产品决策

- 观测范围：内部全局只读控制台；CONSOLE_TENANT_ID 未设置时观测所有 tenant（含 NULL），设置后限定到一个 tenant。
- 全局 Outbox 包含无组织归属的 distill_due 触发器，tenant 范围查询不包含该类事件。
- 操作范围：首版只读，不提供手动蒸馏入口；现有外部再蒸馏 API 不在控制台中包装。
- 画像默认内容：L2 摘要、identity 范围、更新时间和来源 L1 ID 足够；Summary 不伪造版本，目录可显示有效 Profile 最高版本；不默认展示事实、事件、冲突或 L1 原文。
