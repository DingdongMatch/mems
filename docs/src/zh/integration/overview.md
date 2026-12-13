# 接入总览

Mems 负责记忆的存储、召回、蒸馏和归档。调用方负责用户授权、会话管理、提示词、任务状态与最终回答。项目仍在研发实验阶段，接入代码应跟随当前 API 文档更新。

## 1. 先跑通本地服务

按照[快速开始](../quick-start.md)启动 PostgreSQL、Redis、Qdrant，初始化数据库，再启动 API。默认地址为 `http://localhost:8210`。

- `GET /v1/mems/health`：进程存活，不检查外部依赖。
- `GET /v1/mems/status`：存储健康与流水线指标；不调用 LLM 或 Embedding。
- `/docs`：Swagger 交互文档。

Embedding 用于向量化。LLM 是可选项，`LLM_PROVIDER` 留空时不产生新的蒸馏知识。两种模型使用独立配置，详见 `.env.example`。

默认 API 进程内运行 Outbox worker；实验独立 worker 时，可设置 `OUTBOX_WORKER_ENABLED=false`，再运行 `uv run python -m mems.worker`。归档调度器默认每天 03:00 入队任务。多副本部署仍需验证。

## 2. 设计身份与分区

| 字段 | 作用 | 建议 |
| --- | --- | --- |
| `tenant_id` | 可选租户边界 | 多租户系统从可信登录信息生成 |
| `user_id` | 可选用户边界 | 多用户 Agent 每次显式传入 |
| `agent_id` | Agent 边界 | 必填，不单独承担多用户隔离 |
| `namespace` | identity 内的业务路径 | 写入与读取使用相同路径，例如 ["projects", "p1"] |
| `session_id` | 写入来源会话 | 可选，不是召回过滤条件 |

省略 tenant/user 精确匹配 NULL；省略 namespace 只选择默认分区，不搜索其他用户或子路径。共享记忆必须使用代表共享所有者的 identity，仅有相同 namespace 不会跨越身份边界。完整规范键上限 512 UTF-8 字节。

调用方先完成授权，再传入可信 identity 和 namespace。公开记忆 API 当前不内置认证，应在上层网关或反向代理处理。控制台的 Bearer 令牌与范围配置独立，不能代替记忆 API 的授权。详见[身份与分区](./identity-model.md)。

## 3. 接入记忆循环

通常在生成回答前召回，再把值得记住的新内容写入；先写再查也可以。

```text
需要历史信息 → Recall → 调用方组装 prompt → 生成回答
                                              ↓
                             选择值得记住的内容 → Remember
```

### 写入

```bash
curl -X POST http://localhost:8210/v1/memories \
  -H "Content-Type: application/json" \
  -d '{
    "tenant_id": "acme",
    "user_id": "user-42",
    "agent_id": "demo-agent",
    "session_id": "session-001",
    "namespace": ["projects", "p1"],
    "content": "我喜欢 Rust，偏好简洁的回答。"
  }'
```

成功返回 HTTP 201 和资源 Location。`content` 是检索与蒸馏正文；`messages` 可保留结构化原文。只传 messages 时服务端按角色折叠正文，同时传两者时以 content 为正文。完整字段见[写入记忆](../api/write.md)。

### 召回

```bash
curl -X POST http://localhost:8210/v1/memories/search \
  -H "Content-Type: application/json" \
  -d '{
    "tenant_id": "acme",
    "user_id": "user-42",
    "agent_id": "demo-agent",
    "namespace": ["projects", "p1"],
    "query": "我喜欢什么？",
    "top_k": 5
  }'
```

成功返回 HTTP 200。将 `results` 中选用的正文交给调用方模型，不把 score 当作事实正确率。`top_k` 是条数上限；`max_context_chars` 控制完整正文的字符预算，默认上限 32000。放不下的记录会跳过，不截断，允许空结果。

## 4. 理解写入后的异步处理

```text
写入请求
  → 同一 SQL 事务提交 L1 + Outbox
  → 尝试更新 L0（失败不回滚 L1）

Outbox worker
  → 向量同步到 Qdrant
  → 启用 LLM 时按阈值或高重要度触发蒸馏
  → 消费归档任务，写 L3 并标记 L1 已归档
```

普通记录在全局未蒸馏数达到 `DISTILL_THRESHOLD`（默认 100）后触发按 Agent 的蒸馏。重要度达到 `DISTILL_HIGH_IMPORTANCE_THRESHOLD`（默认 0.8）时直接入队定向批次，默认一条。它们都是后台事件，写入返回不保证 L2 已完成。

L0 是带 TTL 的快照；同会话消息有界追加，不是完整会话上下文。L1 保留原文，向量只是副本。早于 `ARCHIVE_DAYS`（默认 30 天）的 L1 可由归档任务写入 JSONL；归档记录不再参与在线召回，仍可按资源 ID 读取。

## 5. 选择读取方式

| 需求 | 接口 | 结果 |
| --- | --- | --- |
| 按问题找相关记忆 | `POST /v1/memories/search` | 跨 L0/L1/L2 排序候选 |
| 查看一条原始记录 | `GET /v1/memories/{id}` | 精确分区内的 L1 资源，含归档记录 |
| 浏览已有画像与摘要 | `GET /v1/knowledge` | 两类独立分页，不调用模型 |
| 重新处理归档来源 | `POST /v1/redistillation-runs` | 同步运行结果与持久化运行地址 |
| 读取再蒸馏运行 | `GET /v1/redistillation-runs/{id}` | 已保存的状态与计数 |

搜索中的 `source` 表示内容来自快照、原文还是蒸馏知识。`source_l1_ids` 用于追溯证据，`created_at` 的语义随来源变化。搜索不返回独立 confidence，也不把存储置信度、意图或新鲜度叠加到排序中。详细规则见[召回 API](../api/query.md)。

已有摘要是来源摘要列表，不代表完整用户总览。需要展示页面或导出画像时，优先使用[知识读取](../api/knowledge-read.md)。

## 6. 手动再蒸馏

模型或提取流程变化后，可显式请求[再蒸馏](../api/redistill.md)，读取同一分区的 L3 原文，经当前提取与对账更新 L2。去重依据为内容、模型、流程和上下文指纹；模型变化不会自动启动任务。

这是知识处理，不是数据库升级。清空开发状态会删除归档；结构变化后的重置流程见[数据库生命周期](../development/database.md)。

## 7. 排障与验证

| 现象 | 优先检查 |
| --- | --- |
| API 启动拒绝数据库 | 是否执行初始化；结构不兼容时重置开发状态 |
| 写入成功但没有向量 | Outbox worker 是否运行、是否有失败事件 |
| 没有 L2 知识 | LLM_PROVIDER 与模型配置、阈值、worker 状态 |
| 查询为空 | identity/namespace 是否完全一致、词法是否相关、向量是否同步 |
| 再蒸馏跳过 | 是否有归档来源、当前四项指纹是否已经处理 |
| 不同用户数据混在一起 | 调用方是否误用了同一 identity，是否已做业务授权 |

API 响应带 `X-Request-ID`，可关联 JSON 日志。原始记忆与模型内容默认不记日志；`LOG_HTTP_BODY_ENABLED=true` 会记录截断后的 JSON 正文，其中仍可能包含记忆原文。控制台响应正文始终不记录。

接入验证时至少确认：写入与查询分区一致、调用方授权已完成、后台 worker 正常、可空字段能正确处理。自动化 Fake 测试不能替代真实模型与实际数据上的效果验证。
