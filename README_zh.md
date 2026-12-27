# Mems

[![Tests](https://github.com/DingdongMatch/mems/actions/workflows/tests.yml/badge.svg)](https://github.com/DingdongMatch/mems/actions/workflows/tests.yml)
[![Lint](https://github.com/DingdongMatch/mems/actions/workflows/lint.yml/badge.svg)](https://github.com/DingdongMatch/mems/actions/workflows/lint.yml)
[![Type Check](https://github.com/DingdongMatch/mems/actions/workflows/typecheck.yml/badge.svg)](https://github.com/DingdongMatch/mems/actions/workflows/typecheck.yml)

> 面向 AI Agent 的分层记忆基础设施。

Mems 保存记忆、召回相关证据，并把原始内容提炼为画像、事实、事件与摘要。会话上下文、提示词、任务状态和最终决策由调用方管理。

**当前处于研发实验阶段，尚未发布正式版本。** API、配置和数据库结构可能变化。开发数据视为可丢弃数据，结构变化后直接重建；项目不提供数据库升级、迁移或历史数据回填脚本。包中的版本号仅标识开发构建，不代表稳定发布。

**Alpha 部署边界：**公开记忆 API 不提供内置身份认证或授权，不要直接暴露给不可信网络。应放在已认证的网关之后，并由调用方应用授权 identity 与 namespace。控制台访问令牌只保护控制台。当前文档中的部署方式面向本地单机实验，生产运维和多副本行为尚未验证。

[English](README.md) · [文档站](https://dingdongmatch.github.io/mems/zh/)

## 工作方式

| 层级 | 保存什么 | 存储 |
| --- | --- | --- |
| L0：热缓存 | 带过期时间的近期记忆快照 | Redis |
| L1：情景记忆账本 | 原始记忆文本与结构化来源消息 | PostgreSQL，Qdrant 保存向量副本 |
| L2：蒸馏知识 | 画像、事实、事件、摘要及来源引用 | PostgreSQL，Qdrant 保存向量副本 |
| L3：归档 | 可长期读取、可手动再蒸馏的原始记录 | JSONL 文件 |

写入时先在同一事务中提交 L1 和 Outbox 事件，再尝试更新 L0 缓存。后台 worker 同步向量，在启用 LLM 时蒸馏知识，并归档较早的记录。召回结合 L0/L1/L2 的词法与向量候选；持久化记录以 SQL 为准。

召回固定使用一种混合排序：L2 向量命中为其 L1 来源提供支持；有价值的 L2 结果可获补充保护；明确冲突的具名主体会降权。L0/L1/L2 仍在同一精确 identity 分区内参与词法与向量召回。LoCoMo 回归中该算法优于旧 source-only 混排，但这不是普遍最优的独立证明。

租户、用户、Agent 与可选 namespace 路径共同选择一个精确分区。调用方必须先完成身份和业务授权，再请求 Mems。

## 本地运行

需要 Python 3.12+、uv 和 Docker Compose。只有构建可选控制台或文档站时才需要 Node.js。

```bash
uv sync
cp .env.example .env
# 检查 .env 中的本地存储与模型配置。
docker compose up -d
uv run python scripts/init_db.py
uv run python -m mems.main
```

在另一个终端验证：

```bash
curl http://localhost:8210/v1/mems/health
curl http://localhost:8210/v1/mems/status
```

打开 `http://localhost:8210/docs`。health 检查进程存活，status 查看存储健康与流水线指标。

默认 Embedding 使用 sentence-transformers，首次使用可能下载模型。使用 OpenAI-compatible Embedding 时，单独配置 `OPENAI_EMBEDDING_*`。`LLM_PROVIDER` 留空即禁用蒸馏；需要蒸馏时设置 `LLM_PROVIDER=openai` 和 `OPENAI_LLM_*`。不开启 L2 蒸馏也可以写入和召回。

默认配置面向本地单机实验。Outbox worker 可通过 `uv run python -m mems.worker` 独立运行；多副本部署与生产运维仍需验证。

## 写入与召回

```bash
curl -X POST http://localhost:8210/v1/memories \
  -H "Content-Type: application/json" \
  -d '{
    "tenant_id": "acme",
    "user_id": "user-42",
    "agent_id": "demo-agent",
    "session_id": "demo-session",
    "content": "我喜欢 Rust，偏好简洁的回答。"
  }'

curl -X POST http://localhost:8210/v1/memories/search \
  -H "Content-Type: application/json" \
  -d '{
    "tenant_id": "acme",
    "user_id": "user-42",
    "agent_id": "demo-agent",
    "query": "我喜欢什么？"
  }'
```

写入返回 HTTP 201 和资源 Location。召回返回排序后的候选，由调用方决定如何使用。两次请求须传相同 identity 与 namespace；省略 namespace 只选择该身份的默认分区。

完整脚本示例可运行 `uv run python scripts/demo.py`。脚本会写入演示数据；其中手动再蒸馏需要启用 LLM，且已有归档来源。

## 其他能力

| 需求 | 入口 |
| --- | --- |
| 读取一条原始记忆，包括已归档记录 | `GET /v1/memories/{id}` |
| 直接浏览已有画像和来源摘要，不调用 LLM | [GET /v1/knowledge](docs/src/zh/api/knowledge-read.md) |
| 使用当前模型重新提取归档来源 | [POST /v1/redistillation-runs](docs/src/zh/api/redistill.md) |
| 消费尽力发布的 L0 写入事件 | [可选 Redis Stream 输出](docs/src/zh/integration/l0-pipeline.md) |
| 观察系统健康与流水线进度 | [只读控制台](console/README.md) |

模型变化不会自动调度再蒸馏，需要手动触发；去重依据为内容、模型、流程和上下文指纹。再蒸馏用于更新 L2 知识，与数据库结构变更是两件独立的事。

需要控制台时，在 `console/` 中执行 `npm ci` 和 `npm run build`，重启 API 后打开[控制台](http://localhost:8210/console/)。租户范围和访问令牌见控制台说明。

## 开发数据库生命周期

首次执行 `uv run python scripts/init_db.py`。重复执行会校验当前结构并保留兼容的数据；`--check` 仅做只读校验。API 和 worker 启动时只检查结构。

结构发生不兼容变化后，先停止 API 和全部 worker，预览目标，再清空本地开发状态：

```bash
uv run python scripts/reset_dev_state.py
uv run python scripts/reset_dev_state.py --yes
```

重置会删除全部 `mems_` 前缀 SQL 表（包括已废弃的旧表），再创建当前空结构；同时清理 Redis 的 `mems:*` 键及配置的事件流、Qdrant 的 `agent_*` 集合和配置的 L3 目录内容。其他表、键和集合保留。仅允许 development/test 环境，任一步失败即停止；跨存储删除无法整体回滚。

详细说明见[数据库初始化与重置](docs/src/zh/development/database.md)。

## 开发与文档

```bash
uv run pytest
uv run ruff check src/ tests/ scripts/
uv run mypy src/
npm --prefix docs ci
npm --prefix docs run build
```

SQL 测试需要名称以 `_test` 结尾的专用 PostgreSQL 库；Redis、Qdrant、Embedding 和 LLM 使用 Fake。测试验证行为、隔离和事务，不代表真实模型的提取质量或生产性能。Mems 已完成 OmniMemEval 的 LoCoMo User Memory 全量评测，1,540 题全部完成，LLM-as-Judge 为 70.97%。单跳问答为 90.73%，时间推理为 32.09%。该结果只适用于本次模型和评测配置，不构成质量或性能保证。详见[评测结果与边界](docs/src/zh/quality/benchmarks.md)。

建议按[快速开始](docs/src/zh/quick-start.md) → [接入总览](docs/src/zh/integration/overview.md) → API 指南阅读。内部实现与协议草案放在文档站的设计章节。

## 开源协议

[Apache License 2.0](LICENSE)。
