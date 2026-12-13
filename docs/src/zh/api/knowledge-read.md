# 读取 L2 用户画像与摘要

`GET /v1/knowledge` 精确读取用户已有的结构化画像和来源摘要。
接口直接读取 SQL，不调用 LLM、Embedding、Redis、向量服务，也不触发蒸馏。
按问题召回相关记忆请使用 [Query](/zh/api/query)。

## 请求

所有输入均为 URL 查询参数，不使用请求体。namespace 每段重复一个同名参数，include 每类重复一个同名参数。可选值请省略，不传字符串 null。

```bash
curl -G http://localhost:8210/v1/knowledge \
  --data-urlencode 'tenant_id=tenant_demo' \
  --data-urlencode 'user_id=user_alice' \
  --data-urlencode 'agent_id=support_agent' \
  --data-urlencode 'include=profiles' \
  --data-urlencode 'include=summaries' \
  --data-urlencode 'profiles_limit=100' \
  --data-urlencode 'summaries_limit=10'
```

| 字段 | 必填 | 默认值 | 说明 |
| --- | --- | --- | --- |
| `user_id` | 是 | — | 用户边界，1–128 字符，不可为空白 |
| `agent_id` | 是 | — | Agent 边界，1–128 字符，不可为空白 |
| `tenant_id` | 否 | `null` | 精确租户，提供时须为 1–128 个非空白字符；省略只查 NULL 租户 |
| `namespace` | 否 | `[]` | 精确分区，最多 16 段，每段不为空白且最多 128 字符 |
| `include` | 否 | `["profiles", "summaries"]` | 要读取的部分，不可为空、重复或包含其他类型 |
| `profiles_limit` / `profiles_cursor` | 否 | `100` / 省略 | 画像分页参数 |
| `summaries_limit` / `summaries_cursor` | 否 | `10` / 省略 | 摘要分页参数 |

两类分页各有 `limit`（1–100）和 `cursor`（可选，最多 4096 字符）。
不接受未知字段，包括 `session_id`。identity 与 namespace 组成的规范键最多为
512 UTF-8 字节。identity 原样精确匹配，不自动去除首尾空白。

调用方必须先完成业务授权，再传入可信 identity 和 namespace。本接口沿用公开记忆
API 的隔离模型，与控制台租户范围、控制台认证相互独立。同一用户的不同 Agent
仍隔离；namespace 省略只查询默认分区，不搜索其他分区或子路径。

## 响应

```json
{
  "tenant_id": "tenant_demo",
  "user_id": "user_alice",
  "agent_id": "support_agent",
  "namespace": [],
  "profiles": {
    "items": [{
      "id": 21,
      "subject_kind": "owner",
      "subject": null,
      "category": "preference",
      "key": "response_style",
      "value": "Concise answers",
      "confidence": 0.95,
      "version": 2,
      "first_seen_at": "2026-11-20T08:00:00Z",
      "last_verified_at": "2026-11-26T09:00:00Z",
      "source_l1_ids": [101, 138]
    }],
    "has_more": false,
    "next_cursor": null
  },
  "summaries": {
    "items": [{
      "id": 35,
      "summary_type": "long_term",
      "content": "The user is developing memory infrastructure.",
      "created_at": "2026-11-26T09:10:00Z",
      "last_verified_at": "2026-11-26T09:10:00Z",
      "source_l1_ids": [138]
    }],
    "has_more": false,
    "next_cursor": null
  }
}
```

只返回 `include` 选中的部分。每部分都包含 `items`、`has_more` 和
`next_cursor`；没有下一页时游标为 null。不计算全局总数。
没有数据时返回 HTTP 200 和空数组。读取不会触发蒸馏，刚写入的内容可能尚未产生 L2。

画像只返回 `active` 条目，按 `category ASC, key ASC, id ASC` 排序，保留
置信度、版本、首次发现时间、最后验证时间和来源 ID，不包含失效的历史版本。
摘要按 `created_at DESC, id DESC` 排序。这里的时间代表摘要生成时间，不保证
来源事件的先后顺序；Summary 没有版本字段。当前摘要是来源材料的摘要列表，
**不代表完整用户总览，也不保证各条是同一摘要的不同版本**。

来源 ID 用于追溯，不返回 L1 原文/messages、L3 路径、向量 ID、同步错误或事实、
事件、冲突明细。时间使用带时区的 ISO 8601。响应设置 `Cache-Control: no-store`。

### 画像主体

`subject_kind` 为 owner、named 或 legacy_unknown，`subject` 为可空展示名。owner 绑定当前完整 identity/namespace；named 表示明确具名主体；legacy_unknown 不推断归属。排序仍为 category/key/id。

## 分页

将对应的 `next_cursor` 放入 `profiles_cursor` 或 `summaries_cursor`。
两个部分独立翻页；只需继续其中一类时，可通过 `include` 只选择它。
未选中的部分不能携带游标。

游标校验 tenant/user/agent、namespace 和类型；切换条件须清空游标重新读取。
允许翻页时调整 limit。每次 SQL 查询仍精确过滤 identity 和 namespace；游标是
分页位置，不代表授权凭证。

数据不变时排序稳定。这是实时查询，不是导出快照；并发蒸馏可能新增摘要或替换
有效画像版本，要刷新完整视图请重新开始分页。

## 错误

- `422`：identity 缺失或非法、分区过长、不支持的字段或类型、非法分页大小、
  损坏的游标或游标与当前分区/类型不匹配。
- `500`：数据库读取失败，返回通用 `detail` 和 `request_id`；不会伪装为空列表成功。
