# 快速开始

本页用一条记忆跑通“启动 → 写入 → 召回”。Mems 仍处于研发实验阶段，尚未发布正式版本；请使用可丢弃的本地开发数据。

## 环境要求

- Python 3.12+ 和 uv
- Docker Compose，用于 PostgreSQL、Redis 和 Qdrant
- Node.js 仅在构建可选控制台或文档站时需要

## 1. 安装和配置

在仓库根目录运行：

```bash
uv sync
cp .env.example .env
```

检查 `.env` 中的本地数据库、Redis 和 Qdrant 地址。默认 Embedding 使用 sentence-transformers，首次使用可能下载模型；也可改用 `OPENAI_EMBEDDING_*` 配置的 OpenAI-compatible 服务。

先不需要 L2 蒸馏时，将 `LLM_PROVIDER` 留空即可。需要蒸馏时设置 `LLM_PROVIDER=openai`，并配置独立的 `OPENAI_LLM_*`。Embedding 与蒸馏的配置互不替代。

## 2. 启动依赖并初始化

```bash
docker compose up -d
uv run python scripts/init_db.py
```

等待依赖就绪后再初始化。首次初始化会创建当前空结构；重复执行保留兼容数据。API 与 worker 启动只校验结构，不会自动建表或升级旧库。

## 3. 启动并检查 API

```bash
uv run python -m mems.main
```

服务保持运行。在另一个终端检查：

```bash
curl http://localhost:8210/v1/mems/health
curl http://localhost:8210/v1/mems/status
```

health 返回 200 表示进程已启动；status 用于确认数据库、Redis、Qdrant 和流水线状态。交互接口文档位于 `http://localhost:8210/docs`。status 不调用模型，不能验证真实模型输出质量。

## 4. 写入第一条记忆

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
```

预期返回 HTTP 201，包含 `id`、`l1_id` 和 `persisted_to_l1=true`。L0 暂不可用时，持久化仍可成功，`hot_cache_written=false` 表示缓存未写入。向量和 L2 知识由后台异步产生。

## 5. 召回

```bash
curl -X POST http://localhost:8210/v1/memories/search \
  -H "Content-Type: application/json" \
  -d '{
    "tenant_id": "acme",
    "user_id": "user-42",
    "agent_id": "demo-agent",
    "query": "我喜欢什么？"
  }'
```

预期返回 HTTP 200 和 `results`。写入与查询使用相同 identity；本例未传 namespace，两者都选择默认分区。召回内容是候选，调用方自行决定是否放入 prompt。

可选脚本 `uv run python scripts/demo.py` 会写演示数据，并展示状态与手动再蒸馏；再蒸馏需要启用 LLM，且只有存在归档来源时才会处理数据。

## 重置本地开发数据（破坏性操作）

结构不兼容时，停止 API 和全部 worker，先预览再执行：

```bash
uv run python scripts/reset_dev_state.py
uv run python scripts/reset_dev_state.py --yes
```

它会清空配置目标内的 Mems SQL 表、Redis 键、向量集合与 L3 归档，重新创建空结构；详见[数据库初始化与重置](./development/database.md)。项目不提供旧库升级或回填脚本。

## 下一步

- 准备业务接入：[接入总览](./integration/overview.md)和[身份与分区](./integration/identity-model.md)
- 浏览画像与摘要：[读取 L2 知识](./api/knowledge-read.md)
- 查看系统数据：[只读控制台](./api/console.md)
- 参与开发：[贡献指南](./development/contributing.md)
