# 召回记忆

HTTP 处理方法和应用方法统一命名为 `search`，请求/响应模型为 `MemsSearchRequest` 与 `MemsSearchResponse`。

直接查看结构化用户画像与摘要请使用 [读取 L2 知识](/zh/api/knowledge-read)。

## 接口

| 项 | 值 |
| --- | --- |
| URI | `/v1/memories/search` |
| 方法 | `POST` |
| Content-Type | `application/json` |
| 默认地址 | `http://localhost:8210` |

跨 L0 热快照、活跃 L1 情景记录与 L2 蒸馏知识召回记忆。Mems 返回的是
**Memory Candidate**；是否进入 Context、如何排序展示由调用方决定，Mems
不管理会话上下文。

## 请求参数

请求体为 JSON，字段如下：

| 字段 | 类型 | 必填 | 默认 | 约束 | 含义 |
| --- | --- | --- | --- | --- | --- |
| `agent_id` | string | 是 | — | 非空 | Agent 边界；所有召回都按该字段过滤 |
| `query` | string | 是 | — | 非空且不能为纯空白 | 检索文本，用于语义 / 词法检索 |
| `tenant_id` | string | 否 | `null` | — | 租户硬边界；给出时按相等过滤 |
| `user_id` | string | 否 | `null` | — | 用户硬边界；多用户场景必须显式传入 |
| `namespace` | string[] | 否 | `[]` | 最多 16 段，每段非空且不超过 128 字符 | 通用业务上下文的精确存储分区 |
| `top_k` | number | 否 | `5` | 1-100 | 本次最多返回的候选条数 |
| `max_context_chars` | integer 或 null | 否 | 服务端上限（默认 `32000`） | 正数且不超过服务端上限 | 正文字符预算，含记录间两个换行 |

identity 与 namespace 组合后的规范 JSON 键（包括版本标记和路径分隔符）最多为 **512 个 UTF-8 字节**；超过限制返回 HTTP 422。此限制也适用于省略 namespace 时的默认分区。

`namespace` 必须与写入时的路径一致，只选择一个精确分区，不隐含通配或子路径检索。
调用方应用应先授权对应业务上下文。当前请求也**不接受**以下字段（语义见
[记忆召回协议](/zh/introduction/memory-recall-protocol)）：

- `session_id`：写入侧动作溯源，不作为召回过滤/隔离字段；
- `memory_types`：来源过滤，规划中；服务端默认跨 L0/L1/L2 召回；
- `time_range`：L3 归档召回的时间范围，规划中；
- `state` / `messages` / `system_prompt` / `current_plan` / `tools` 等运行时状态：
  明确不做；
- `intent`、`max_tokens` 等：明确不做。

### 请求示例

```json
{
  "tenant_id": "tenant-001",
  "user_id": "user-001",
  "agent_id": "agent-001",
  "query": "用户主要用什么语言开发？",
  "top_k": 5
}
```

```bash
curl -X POST http://localhost:8210/v1/memories/search \
  -H "Content-Type: application/json" \
  -d '{
    "tenant_id": "tenant-001",
    "user_id": "user-001",
    "agent_id": "agent-001",
    "query": "用户主要用什么语言开发？",
    "top_k": 5
  }'
```

## 响应

### HTTP 200

```json
{
  "query": "用户主要用什么语言开发？",
  "results": [
    {
      "source": "l2_profile",
      "content": "category: like\nkey: language\nvalue: Java",
      "score": 1.0,
      "source_l1_ids": [102, 231],
      "created_at": "2026-04-01T10:00:00Z",
      "tenant_id": "tenant-001",
      "user_id": "user-001"
    },
    {
      "source": "l1_episodic",
      "content": "user: 我之前用 Java 写过订单系统\nassistant: 已记住",
      "score": 0.8,
      "source_l1_ids": [102],
      "session_id": "session-007",
      "created_at": "2026-03-20T08:00:00Z",
      "tenant_id": "tenant-001",
      "user_id": "user-001"
    }
  ],
  "total": 2
}
```

### 顶层字段

| 字段 | 类型 | 含义 |
| --- | --- | --- |
| `query` | string | 回显本次请求的检索文本 |
| `results` | array | 排序后的 Memory Candidate 列表，按 `score` 降序 |
| `total` | number | 本次实际返回的条数，等于 `results.length`，恒 ≤ `top_k`；不代表候选池或数据库命中总数 |

### results 项字段

| 字段 | 类型 | 含义 |
| --- | --- | --- |
| `source` | string | 来源类型：`l0_hot` / `l1_episodic` / `l2_profile` / `l2_fact` / `l2_event` / `l2_summary` |
| `content` | string | 可读记忆文本 |
| `score` | number | 归一化 RRF 分与可选重叠惩罚；只用于本次召回内排序 |
| `created_at` | string \| null | 时间上下文；L0 无此值，L2 Profile/Fact 实际为 `last_verified_at`（详见下文） |
| `source_l1_ids` | number[] | 证据链路：本条记忆对应的 L1 记录 id（L2 结果用于溯源，L1 结果通常为其自身 id） |
| `session_id` | string \| null | 来源会话；仅 L0/L1 结果有值 |
| `tenant_id` | string \| null | 身份上下文 |
| `user_id` | string \| null | 身份上下文 |

服务端根据经过验证的 identity 和可选 `namespace` 路径段生成不可变
`MemoryNamespace`。完整内部 namespace 不作为查询参数。调用方应用应在请求前授权 identity
和业务上下文；Mems 使用它们限定存储查询。

> `id`（稳定记忆标识）与 `confidence`（可信度分项）属于 MRP 目标字段，当前
> 尚未返回。

### 各来源的 content 与时间语义

| source | content 是什么 | created_at 含义 |
| --- | --- | --- |
| `l0_hot` | 该会话活跃快照的记忆文本 | 无（不返回） |
| `l1_episodic` | 原始记忆文本（由消息折叠而成或写入的 content） | 记录创建时间 |
| `l2_profile` | 带标签的 subject/category/key/value 字段 | `last_verified_at`（最近验证时间） |
| `l2_fact` | 事实文本（subject/predicate/object 拼接） | `last_verified_at` |
| `l2_event` | 带标签的 subject/action/object/time_hint 字段 | 记录创建时间，不是事件发生时间 |
| `l2_summary` | 摘要内容 | 摘要创建时间 |

## 检索行为

所有来源精确匹配 tenant、user、agent 和完整 namespace，包括空值 identity。
每路候选数与输出数独立，取 `max(QUERY_CANDIDATE_K, top_k)`，默认 64。

- L1 向量和精确 BM25 使用等权 RRF 融合，默认 `sum(1/(10+rank))`。
- L2 先融合全量有效画像/事实、事件、摘要 BM25、全部 L2 知识向量和完整实体匹配，
  再作为**一路**与 L1 向量、L1 BM25、L0 BM25 全局融合。不预截断到最近记录，
  不叠加置信度、重要度、意图、新鲜度或验证衰减加分。
- L2 向量命中后按完整 tenant/user/agent/namespace 回查当前 SQL
  来源，已失效画像/事实不会返回。Outbox 同步是最终一致；新 L2 记录在写入事务内
  入队向量同步事件。
- 事件 `time_hint` 同时进入检索和正文；`created_at` 仍为记录创建时间，不作事件发生时间。
- 实体来自画像/事实/事件中明确的 named 主体与事实 object，使用 NFKC、大小写折叠、统一空白、
  词边界和通用称谓/代词排除。先索引候选词再验证完整实体，不推断别名或关系跳转。
- 每请求最多生成一次查询向量，两路复用，兼容无 `memory_type` 的旧 L1 payload。
  SQL 过滤孤儿/归档向量，有界分页补取；两路 Qdrant 查询并行执行。向量同分按 UUID，词法及融合按来源类型/ID。
- 完全相同记录或正文去重，同分优先持久来源，不合并被删记录来源。
  同源但正文互补的事实保留。混合模式按候选池最大分归一化，再减去
  `0.15 × 与已选结果最大的来源集合 Jaccard`。纯 L1 模式关闭重叠惩罚。
  不自动补取 L2 来源原文。

`max_context_chars` 按 Python Unicode 码点计数，含正文之间两个换行，不含元数据。
省略或 null 使用服务端上限。按排名放入完整记录，放不下则跳过并继续，不截断正文，
允许空结果。`total` 等于实际返回数量。字符数、UTF-8 字节数均不等于模型 token 数；
score 仅为本次排序信号，不是概率或事实正确性。

### 服务端模式与数据库词法索引

默认 `QUERY_RETRIEVAL_MODE=source_hybrid` 在基础排序上做三项调整。

1. 在实体候选截取前，按完整 L2 分区统计每个命名实体的匹配文档数 `df`。每个完整匹配贡献 `1 / sqrt(df)`，求和后除以该文档实体总数。这个值同时决定实体排序和该路在 L2 内部的 RRF 投票权重。
2. L2 向量命中在该路排第 `r`（从 1 开始），当前 SQL 记录有 `n` 个不同来源时，给每个来源 `1 / ((QUERY_RRF_CONSTANT + r) * n)` 分。已有 L1 候选只取最高一票。没有来源则不投票，不额外调用模型或补取原文。
3. 若 L2 BM25 第一条进入融合池，且来源为空或未被暂排前 top_k 中的 L1 完全覆盖，则给该知识增加 `1 / (QUERY_RRF_CONSTANT + 1)` 分。最终仍受来源惩罚、去重和整条字符预算约束，不预留固定位置。

另有两种服务端实验模式，均沿用 `source_hybrid` 的来源投票。

- `protected_hybrid` 按实际字符预算、来源惩罚及去重规则预选，再检查 L2 内部融合前两条。第一条未入选、正文可单独放入预算、与已选正文不同且能补充同分区新来源的知识，额外获得 `1 / (QUERY_RRF_CONSTANT + 1)` 分。重新选择时沿用原有限制，不保证入选。
- `subject_hybrid` 在预选前增加主体判断。若查询仅完整命中同分区 L2 候选中的一个明确具名主体，则其他具名主体的直返分（含词法首条加分）减半，且不能获得补充票。仅使用具名画像、事实和事件的主体，保留 L1 来源投票。不从说话人、事实对象、摘要、owner 或未知记录推断主体。无匹配或匹配多人时不降权。姓名匹配不能单独确定事件角色。

`hybrid` 保留原等权分层 RRF，对照时关闭以上三项调整。`l1_hybrid` 只保留 L1 向量和 BM25。修改配置后重启 API 即可，无需修改请求或重建数据。

`QUERY_LEXICAL_BACKEND=indexed` 使用事务性派生投影及 PostgreSQL 原生 GIN 数组索引。
索引未完成或版本不匹配时明确回退扫描；`scan` 是正确性参考和运维回退。
以上为服务端配置，不是请求字段。

ASCII 整词和连续 CJK bigram 保留文档词频，查询词去重；BM25 固定 `k1=1.2、b=0.75`。
L1 和有效 L2 为独立语料组。OR 命中文档全部评分后再取候选；N 和平均长度包含
组内所有有效文档（含零词项）。就绪状态、统计、DF 和评分在同一 SQL 语句快照读取，
随后回查业务原表获取正文及来源。面向单个 identity＋namespace 分区万条以内；
统计仍聚合分区元数据，高频词可能命中并评分大量文档。
详见[词法索引说明](/zh/development/lexical-index)。

## 错误

| 场景 | HTTP | 说明 |
| --- | --- | --- |
| 缺少 `agent_id` / `query` | `422` | FastAPI 校验失败，响应体为 `detail` 数组 |
| `query` 为空白字符串 | `422` | 服务端 strip 后拒绝 |
| `top_k` 超出 1-100 | `422` | 校验失败 |
| `max_context_chars` 非正数或超过服务端上限 | `422` | 预算校验失败 |
| 内部服务异常 | `500` | `detail` 返回通用内部错误，诊断详情记录在服务端日志中 |

> Redis 故障时跳过 L0，继续召回持久化的 L1/L2。Embedding 或向量检索故障时
> 跳过向量候选，基于 SQL 的 L2 来源仍参与召回；SQL 故障返回通用 HTTP 500。

归档的 L1 向量副本由事务性 Outbox 删除。清理完成前，查询会用 SQL 核验候选，
并在有界扫描预算内补取后续向量页，避免归档命中占满最初的候选窗口。

## 注意

- Query 返回的是候选，Context 组装、prompt 构建与最终 Memory Selection 由调用方完成；
- 需要对召回结果做证据展示时，使用 `source_l1_ids` 追溯 L1 原文；
- 完全相同的返回正文会在 L0 与持久来源之间去重；
- 当前无鉴权头；请在网关层完成认证。
