# 归档再蒸馏

## 接口

| 项 | 值 |
| --- | --- |
| URI | `/v1/redistillation-runs` |
| 方法 | `POST` |
| Content-Type | `application/json` |
| 默认地址 | `http://localhost:8210` |

手动触发 L3 归档记录（JSONL）→ L2 的再蒸馏：用当前 `OPENAI_LLM_MODEL` 把归档原文
重新走「LLM 结构化提取 + 确定性对账 + L2 版本链升级」，实现记忆随模型进化。

再蒸馏是**手动维护动作**，与在线召回无关；`/v1/memories/search` 不会因为执行过
再蒸馏而改变召回行为，除非 L2 记录本身发生变化。

运行同步执行并持久化到 SQL。可访问响应头 Location，或使用 `GET /v1/redistillation-runs/{id}` 携带相同 identity 与 namespace 查询参数读取结果，不调用模型。进程中断后仍为 running 的记录表示最后持久化状态，不会自动恢复执行。

时间区间包含两端；start_date > end_date 返回 422，相等允许；不带时区的时间按 UTC 解释。

## 请求参数

请求体为 JSON。`tenant_id`、`user_id`、`agent_id` 为必填项；缺少请求体或发送
空对象（`{}`）会返回 HTTP 422。再蒸馏始终限制在所选择的 identity 与分区内。

| 字段 | 类型 | 必填 | 默认 | 约束 | 含义 |
| --- | --- | --- | --- | --- | --- |
| `tenant_id` | string | 是 | — | — | 租户边界 |
| `user_id` | string | 是 | — | — | 用户边界 |
| `agent_id` | string | 是 | — | — | 只处理该 agent 的归档记录 |
| `namespace` | string 数组 | 否 | `[]` | 最多 16 个非空路径段，每段最多 128 字符 | 精确分区路径；省略时仅选择该 identity 的默认分区，不搜索所有子路径 |
| `start_date` | string | 否 | `null` | ISO-8601 | 只处理 `created_at >= start_date` 的记录 |
| `end_date` | string | 否 | `null` | ISO-8601 | 只处理 `created_at <= end_date` 的记录 |
| `min_importance` | number | 否 | `0.0` | 0-1 | 只处理 `importance_score >= min_importance` 的记录；为 0 时不过滤 |
| `batch_size` | number | 否 | `REDISTILL_BATCH_SIZE` | 1-1000 | 最多尝试的有效记录数（含失败）；服务层会将其限制在 `REDISTILL_BATCH_SIZE`（默认 100）以内 |

identity 与 namespace 组合后的规范 JSON 键（包括版本标记和路径分隔符）最多为 **512 个 UTF-8 字节**；超过限制返回 HTTP 422。此限制也适用于省略 namespace 时的默认分区。

> `start_date` / `end_date` 针对归档记录自身的 `created_at`（即原 L1 写入时间），
> 不是文件归档时间。无时区的时间串按 UTC 处理。

### 请求示例

```json
{
  "tenant_id": "acme",
  "user_id": "user-42",
  "agent_id": "demo-agent",
  "namespace": ["projects", "prj_demo"],
  "start_date": "2026-01-01T00:00:00Z",
  "end_date": "2026-06-30T23:59:59Z",
  "min_importance": 0.3,
  "batch_size": 100
}
```

```bash
curl -X POST http://localhost:8210/v1/redistillation-runs \
  -H "Content-Type: application/json" \
  -d '{
    "tenant_id": "acme",
    "user_id": "user-42",
    "agent_id": "demo-agent",
    "batch_size": 100
  }'
```

## 响应

### HTTP 201

```json
{
  "id": "35b027b1-d8b8-4b28-bc15-b5f398af3b36",
  "status": "completed",
  "tenant_id": "tenant_demo",
  "user_id": "user_alice",
  "agent_id": "support_agent",
  "namespace": [],
  "model": "configured-model",
  "created_at": "2026-12-07T00:00:00Z",
  "completed_at": "2026-12-07T00:00:01Z",
  "error_code": null,
  "success": true,
  "attempted": 37,
  "failed": 0,
  "processed": 37,
  "created": 12,
  "updated": 8,
  "skipped": 17,
  "message": "Re-distilled 37 records with configured-model (attempted 37, failed 0, created 12, updated 8, skipped 17)"
}
```

### 字段含义

| 字段 | 类型 | 含义 |
| --- | --- | --- |
| `id` | string | 持久化运行 UUID |
| `status` | string | running / completed / partially_failed / failed |
| `model` | string | 本次提取模型 |
| `tenant_id` / `user_id` / `agent_id` / `namespace` | identity | 精确运行分区 |
| `created_at` / `completed_at` | ISO-8601 / null | 运行创建与完成时间 |
| `error_code` | string / null | 运行级失败代码 llm_unavailable / run_failed |
| `success` | boolean | 无处理失败时为 true；单条或运行失败时为 false；LLM 禁用返回 503，不创建运行 |
| `attempted` | number | 本次尝试处理的有效记录数；失败也占批次额度 |
| `failed` | number | 本次处理失败的记录数；失败不写进度，可重试 |
| `processed` | number | 本次实际进入再蒸馏并成功的记录数（不含 skipped） |
| `created` | number | 新建的 L2 记录数（Profile/Fact/Event/Summary） |
| `updated` | number | 更新/增强的已有 L2 记录数 |
| `skipped` | number | 跳过的记录数（已用当前模型处理过，或记录缺少 `content`） |
| `message` | string | 结果摘要或错误信息 |

## 读取运行

`GET /v1/redistillation-runs/{run_id}` 读取已持久化结果，不会调用 LLM。
查询参数必须提供 `tenant_id`、`user_id` 和 `agent_id`。运行使用非默认分区时，
还需重复传入 `namespace` 查询参数。运行不存在或分区不匹配返回 `404`。
若进程中断前最后持久化状态为 `running`，接口会原样返回，不会自动恢复运行。

```bash
curl 'http://localhost:8210/v1/redistillation-runs/35b027b1-d8b8-4b28-bc15-b5f398af3b36?tenant_id=acme&user_id=user-42&agent_id=demo-agent'
```

## 行为说明

### 数据来源

- 归档 JSONL 位于 `ARCHIVE_STORAGE_PATH`（默认 `storage/l3_archive/`）；
- 批次元数据读取自 `mems_l3_archive` 表；
- 单行记录包含原 L1 的 identity、content、messages、`created_at`、
  `importance_score` 等字段。

### 去重与版本链

- 以「内容指纹 + 模型名 + 流程指纹 + 上下文指纹」去重，唯一键 `(content_hash, model, pipeline_version, context_fingerprint)`；
- 已用当前模型处理过的记录会跳过；更换模型后，下一次手动运行会因模型指纹不同而
  重新处理旧记录，不会自动启动任务；
- 再蒸馏进度写入 `mems_redistill_progress`，同时记录 `l3_path` / `l3_line`
  兜底证据指针；
- 画像和单值事实按原始 created_at 对账；旧来源不会覆盖更新的值，等时来源允许模型升级修正。
- L2 新记录保留原 L1 id 到 `source_l1_ids`，冲突经确定性对账写入
  `mems_l2_conflict_log`，版本链向前（`supersedes` + `version`）。

### 容错

- 单条记录在处理阶段失败（如 LLM 错误）会记录日志并跳过，**不标记进度**，
  下次可重试；
- JSON 语法损坏、UTF-8 非法或非对象 JSON 行会记录日志并跳过；
- 归档文件缺失、路径不安全或不可读取时，记录日志并跳过；
- 每条成功记录独立 commit；后续失败保留已提交的进度和计数。
- 完成的运行返回 HTTP 201，包含持久化运行 ID 和 Location；单条来源失败时 status=partially_failed、success=false。运行级异常返回 HTTP 500 并保留已提交计数；LLM 禁用在创建运行前返回 HTTP 503。

### 前置条件

- 需要 LLM_PROVIDER=openai 和可用的 OpenAI-compatible LLM（`OPENAI_LLM_API_KEY` 等）；
- 需要至少一个已归档批次；没有任何归档时返回
  `processed=0` 与提示消息。

## 错误

| 场景 | HTTP | 说明 |
| --- | --- | --- |
| 缺少请求体、空 `{}` 或缺少 identity | `422` | `tenant_id`、`user_id`、`agent_id` 为必填项 |
| 参数类型/范围非法 | `422` | 校验失败（如 `min_importance` 越界、日期格式错误） |
| 未处理的接口异常 | `500` | 通用内部错误响应，诊断详情记录在服务端日志 |
| 完成批次中有来源失败 | 201（success=false） | status=partially_failed，保留已提交计数 |
| LLM 禁用 | 503 | 不创建运行，不调用模型 |
| 运行级失败 | 500 | 返回失败运行 ID、Location 和已提交计数 |

> 单条处理失败通过 success=false 和 failed 显式报告；损坏行计入 skipped。

## 注意

- 再蒸馏是手动动作，没有定时任务；模型升级后建议主动执行一次；
- 在线召回**不会**自动触发再蒸馏，也不会自动 fallback 到 L3；
- 需要先有归档（默认每天 3:00 检查符合 `ARCHIVE_DAYS` 年龄条件的记录）；
- 再蒸馏会调用 LLM，成本与耗时按记录数线性增长，建议配合 `batch_size` 与
  `min_importance` 使用。

提取与证据规则见[蒸馏契约](../development/distillation.md)。
