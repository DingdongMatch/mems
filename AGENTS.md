# Mems 开发指南

> 本文件用于 AI 辅助开发，帮助理解项目结构和开发规范。

---

## 1. 项目概述

**Mems** 是面向 AI Agent 的记忆基础设施。通过四层冷热解耦架构，提供低成本检索、结构化进化和跨世纪保存的记忆基座。

Mems 的核心理念：

```text
Mems 存储和召回记忆，不管理运行时状态
Mems 记忆随模型进化：L3 归档可再蒸馏，模型升级后无损升级 L2
```

会话上下文、任务目标、活动计划、临时变量由调用方自行管理。

### 核心架构

```
 用户入口 → L0 (Redis 热缓存) → L1 (SQL + Qdrant 记忆账本)
                                     ├→ L2 (画像/事实/事件/摘要/冲突日志)
                                     └→ L3 (JSONL 归档)
        └── L3 → L2 再蒸馏（手动，模型升级后触发，版本链升级）
```

### 技术栈

| 组件 | 技术 |
|------|------|
| Web 框架 | FastAPI |
| ORM | SQLModel |
| 向量数据库 | Qdrant |
| 缓存 | Redis |
| 调度器 | APScheduler |
| 包管理 | uv |

---

## 2. 项目结构

```
src/mems/
├── main.py               # FastAPI 入口 + lifespan（含进程内 Outbox worker）
├── config.py             # pydantic-settings 配置（从 .env 读取）
├── worker.py             # 独立 Outbox worker 入口 python -m mems.worker
│
├── domain/               # 领域层：实体/聚合/值对象/领域服务与端口（不依赖基础设施）
│   ├── identity.py       # MemoryIdentity / TimeRange / Importance 值对象
│   ├── memory.py         # L0 WorkingMemory / L1 EpisodicMemory 聚合
│   ├── knowledge.py      # L2 Profile/Fact/Event/Summary/ConflictLog 实体
│   ├── archive.py        # L3 ArchiveBatch 聚合
│   ├── outbox.py         # OutboxEvent 值对象与事件类型
│   ├── events.py         # L0 管道集成事件
│   ├── ports.py          # 仓储/外部服务/UoW/HealthCheck/Outbox 端口（Protocol）
│   └── services/         # 蒸馏策略、排序、对账等纯领域服务
│
├── application/          # 应用服务与用例编排（只依赖 domain）
│   ├── commands.py       # 命令/结果/读模型
│   ├── write_service.py  # RememberMemory 用例
│   ├── query_service.py  # RecallMemories 编排器
│   ├── status_service.py # 状态与监控
│   ├── distill_service.py# L1→L2 蒸馏
│   ├── archive_service.py# L1→L3 归档
│   ├── redistill_service.py # 再蒸馏纯函数辅助
│   ├── vector_sync_service.py # vector_sync Outbox 处理器
│   └── retrievers.py     # 按来源召回检索器
│
├── infrastructure/       # 基础设施实现
│   ├── external/         # Redis/Qdrant/Embedding/LLM/调度器/时钟/JSONL 适配器
│   └── persistence/      # SQLModel 模型、mapper、仓储、UoW、健康检查
│
└── interfaces/           # 接口与组合根
    ├── api/              # FastAPI 路由、请求 schema、依赖注入
    └── bootstrap.py      # 后台服务装配、触发器、OutboxWorker

docs/
├── package.json          # VitePress 文档站脚本
└── src/
    ├── .vitepress/       # 文档站配置与主题
    ├── *.md              # 英文文档（root locale）
    └── zh/               # 中文文档
```

---

## 3. 开发规范

### 3.1 新增 API 路由

1. 在 `interfaces/api/` 创建新路由文件
2. 注册到 `main.py` 的 `app.include_router()`
3. 使用依赖注入获取 session、仓储、端口与服务

```python
# interfaces/api/example.py
from fastapi import APIRouter, Depends
from sqlmodel import Session

from mems.infrastructure.persistence.database import get_session

router = APIRouter(prefix="/example", tags=["Example"])

@router.post("")
async def create_example(session: Session = Depends(get_session)):
    ...
```

### 3.1.1 当前公开 API 约定

- `POST /v1/mems/write`: 先持久化 L1 主记录与 Outbox，再尽力写 L0 热缓存 — 只接收 `content` / `messages` / identity 字段，不接收运行时状态
- `POST /v1/mems/query`: 跨 L0/L1/L2 混合召回——L0 活跃会话快照 + L1/L2 向量与
  SQL 候选；词法打分使用 CJK bigram + ASCII 整词，各来源 base 归一化到 0-1 后
  叠加意图与新鲜度加分，同分按创建时间倒序
- `POST /v1/mems/redistill`: 手动触发 L3→L2 再蒸馏，用当前 `OPENAI_MODEL`
  升级 L2；`tenant_id` / `user_id` / `agent_id` 必填，`namespace` 省略时只处理
  该 identity 的默认分区；缺少请求体或空 `{}` 返回 422；按「内容指纹 + 模型名」
  去重，模型更换后旧数据自动进入待重蒸队列
- `GET /v1/mems/status`: 查看系统与流水线状态
- `GET /v1/mems/health`: 轻量健康检查

推荐对外接入流与文案统一遵循：

- `Remember -> Recall`
- 对外表述优先与 `README.md`、`README_zh.md`、Swagger、文档站保持一致
- 如果修改公开 API、首页文案或系统定位，需同步检查 README、`src/mems/main.py` 的 OpenAPI 描述，以及 `docs/src/` 文档站内容
- 如果新增或修改 API 模型字段，需检查 `AGENTS.md` 中的模型说明

### 3.1.2 Memory Identity Model

当前公开 memory API 支持以下 identity 字段：

- `tenant_id`: 可选租户 / 组织边界
- `user_id`: 多用户 Agent 场景下建议显式传入
- `agent_id`: Agent 边界
- `session_id`: 可选会话来源标识

推荐原则：

- `tenant_id / user_id / agent_id` 是硬边界
- `session_id` 是可选的动作溯源标识，Mems 不依赖它做上下文管理
- 默认不要只靠 `agent_id` 做多用户隔离
- API 支持可选 `namespace: list[str]`，由调用方传递通用业务上下文路径段，例如 `["projects", "prj_abc123"]`；它不是权限声明
- Mems 将经过验证的 identity 与请求 `namespace` 组合，生成不可变的 `MemoryNamespace`；完整内部 namespace 不由客户端指定
- 规范 namespace JSON 键（包括 identity、版本标记与分隔符）最多 512 UTF-8 字节；write/query/redistill 超限统一返回 422，默认分区同样适用
- 写入和查询按 identity 与完整 namespace 精确匹配；省略 namespace 使用该 identity 的默认分区，不隐式搜索子路径

### 3.1.3 核心模型说明

**MemsWriteRequest**
```python
class MemsWriteRequest(BaseModel):
    tenant_id: str | None
    user_id: str | None
    agent_id: str
    session_id: str | None
    namespace: list[str] = Field(default_factory=list)  # 通用分区上下文路径段
    content: str | None       # 直接记忆文本，默认上限 32000 字符
    messages: list[MemsMessage]  # 来源消息，默认最多 100 条、单条 32000 字符
    ttl_seconds: int
    importance_score: float = 0.5  # 记忆重要度（0-1），用于蒸馏优先级
```

规则：
- `content` 和 `messages` 至少提供一个
- `namespace` 是通用路径段，不是 DSH 专属字段；调用方应用必须先授权，再从可信业务上下文生成它
- 项目共享记忆仍须使用代表共享所有者的 identity；仅传相同 namespace 不会跨越 identity 边界
- 如果同时提供，`content` 作为记忆文本用于检索/蒸馏，`messages` 作为结构化原文保留
- `importance_score` 达到 `DISTILL_HIGH_IMPORTANCE_THRESHOLD`（默认 0.8）时，
  写入后立即对该 agent 做 batch=1 的定向蒸馏；否则走全局阈值检查
- 没有 `active_plan`、`temp_variables`、`metadata` 字段
- 请求体默认上限 1 MiB，超限返回 413；字段超限返回 422
- 写响应包含 `hot_cache_written`；L0 不可用时 L1 仍成功，响应为 degraded success

**MemsL1Episodic**（数据库表）
```python
class MemsL1Episodic(SQLModel, table=True):
    tenant_id / user_id / agent_id / session_id / namespace (canonical key)
    content: str                     # 记忆文本（用于检索和蒸馏）
    messages_json: list[dict]        # 结构化来源消息（用于回放和审计）
    vector_id: str                   # 向量副本 id
    importance_score: float
    is_distilled / is_archived
    vector_status / archive_status
    created_at
```

**MemsL0Working**（Redis 快照）
```python
class MemsL0Working(BaseModel):
    tenant_id / user_id / agent_id / session_id
    namespace: str  # MemoryNamespace 的服务端生成规范键
    content: str | None
    short_term_buffer: list[dict]
    expires_at: datetime
```

**MemsQueryRequest** 同样支持 `namespace: list[str]`，用于精确查询对应分区；
省略时使用该 identity 的默认分区，不隐式扩展到子路径；写入与查询需使用相同路径。

**RedistillRequest**
```python
class RedistillRequest(BaseModel):
    tenant_id: str
    user_id: str
    agent_id: str
    namespace: list[str] = Field(default_factory=list)
    start_date: datetime | None
    end_date: datetime | None
    min_importance: float = 0.0
    batch_size: int | None
```

规则：三个 identity 字段必填；空请求体或 `{}` 返回 422；省略 `namespace`
只处理默认分区，不隐式搜索子路径；实际批量取请求值与
`REDISTILL_BATCH_SIZE` 的较小值，配置是硬上限；失败尝试也占批次额度。

**RedistillResponse**：attempted 为尝试数，failed 为处理失败数，processed 为已提交成功数；失败不写进度。完成的运行返回 200，但处理失败或 LLM 禁用时 success=false，并保留已提交计数；未处理的接口异常返回通用 500。

**QueryResultItem**
```python
class QueryResultItem(BaseModel):
    source: str        # l0_hot / l1_episodic / l2_profile / l2_fact / l2_event / l2_summary
    content: str
    score: float
    created_at: datetime | None
    source_l1_ids: list[int]
    session_id: str | None
    tenant_id / user_id
```

### 3.1.4 控制台只读 API

- GET /v1/console/overview、/agents、/agents/{agent_id}/knowledge、/pipeline、
  /outbox-events、/outbox-events/{event_id}、/archives、/services。
- 控制台为全局只读观测：CONSOLE_TENANT_ID 未设置时读取所有 tenant（含 NULL），
  设置后限制到该 tenant；tenant_id query 可收窄，tenant_is_null=true 仅选择 NULL
  tenant，二者同时提供返回 422，超出配置范围返回 403。
  全局模式按 agent_id 筛选或读画像时须明确 tenant_id 或 tenant_is_null=true；
  前端携带完整 tenant/user/agent/namespace，user_id 省略精确匹配 NULL，
  namespace 省略只查默认分区。公开记忆 API 的 identity 隔离语义不变。
- 画像详情默认为 type=summary；显式 type=profile 只返回有效画像项，
  不返回 L1 原文/messages、事实/事件/冲突明细或 L3 文件路径。
- 列表返回 generated_at、status、organization_id、all_tenants、checks、items、next_cursor、
  has_more；limit=1..100。cursor 绑定筛选条件，切换筛选时须清空 cursor。
- Outbox 只投影安全字段；aggregate_id 是不可逆引用摘要，不返回原始聚合键、
  payload、owner 标识或原始异常。全局 distill_due 仅纳入全局观测，不纳入 tenant 指标。
- 所有 SQL 聚合通过 ConsoleReadRepository 端口；健康检查复用依赖注入的端口，
  不调用自己 HTTP 接口、不使用全局 status 指标替代收窄后的 tenant 指标。
- 数据库不可用时列表与汇总返回 HTTP 200 + degraded，计数为 null；
  无法区分“不存在/不可读取”的事件详情返回 503，不伪装为 404。
- CONSOLE_ACCESS_TOKEN 配置后使用 Bearer 认证；production 未配置令牌时返回 503。
  企业 SSO 可替换 get_console_principal 依赖，不能接受客户端声明组织权限。
- Summary 模型没有版本列，summary.version 返回 null；目录 version 是有效 Profile
  最高版本。L0 数量、独立 worker 心跳、归档来源完整率未采集时不伪造数值。
- 控制台响应不记录 body（即使启用了 HTTP body 调试）；审计只记录主体、
  identity、namespace 摘要和 request_id。控制台没有写接口。
- 前端构建在 console/dist，API 启动时若存在构建产物则提供 /console/ 和五个 SPA
  深链接。开发 Vite 使用 8219，/v1 代理到 8210，默认真实数据。

### 3.2 新增数据库模型

在 `infrastructure/persistence/models.py` 中添加 SQLModel 类，并在
`infrastructure/persistence/mappers.py` 中补充领域对象与 ORM 的映射：

```python
class MyModel(SQLModel, table=True):
    __tablename__ = "my_model"
    id: Optional[int] = Field(default=None, primary_key=True)
    name: str = Field(index=True)
```

### 3.3 新增服务

应用用例服务放在 `application/`，只通过构造器注入领域端口；基础设施适配器
放在 `infrastructure/external/` 或 `infrastructure/persistence/`：

- **同步函数**: 直接实现
- **异步函数**: 使用 `async def`
- **单例服务**: 使用模块级单例（如 `redis_service`）

```python
# application/example_service.py
class ExampleService:
    def __init__(self):
        self._cache = {}

    async def process(self, data):
        ...

example_service = ExampleService()

async def get_example_service() -> ExampleService:
    return example_service
```

### 3.4 配置管理

配置通过 `config.py` 的 `Settings` 类管理：

```python
# config.py
class Settings(BaseSettings):
    MY_CONFIG: str = "default"

settings = Settings()
```

使用时导入：
```python
from mems.config import settings
```

### 3.5 状态端点注意事项

状态端点 `GET /v1/mems/status` 使用 FastAPI 依赖注入获取 Redis、VectorService、Outbox 和 Session。
DB 不健康时跳过 SQL 指标并返回 `null`，端点仍为 HTTP 200；`recent_failures`
统计最近 24 小时进入死信状态的 Outbox 事件。新增健康检查项也应通过 `Depends` 注入。

---

## 4. 核心模块说明

### 4.1 数据库连接

```python
# 获取 session
session: Session = Depends(get_session)
```

应用服务通过 `UnitOfWork` 端口统一 commit/rollback，仓储不再各自提交事务；
健康检查走 `HealthCheckPort`（`SqlDatabaseHealthCheck`）。

### 4.2 Redis 服务

```python
# 获取 redis 服务
redis: RedisService = Depends(get_redis_service)  # 测试环境自动注入 FakeRedisService
l0 = await redis.write(tenant_id=..., user_id=..., agent_id=..., session_id=..., messages=..., content=...)
l0 = await redis.read(agent_id=..., session_id=..., tenant_id=..., user_id=...)
```

L0 Redis key 统一复用服务端生成的 `MemoryNamespace` 与 `session_id`，避免适配器重复实现 key 规则。

### 4.3 Embedding 服务

```python
embedding_service = await get_embedding_service()
vectors = await embedding_service.embed(["text"])
```

### 4.4 向量服务

```python
vector_service = await get_vector_service()  # 使用 Depends 注入以保证测试覆盖
await vector_service.upsert_episodic("collection_name", memory, vector)
await vector_service.upsert_summary("collection_name", summary, vector)
results = await vector_service.search("collection_name", query_vector, filters={...})
```

payload 构造下沉到向量适配器，应用层只传领域对象，不感知 Qdrant 数据形状。

### 4.5 Outbox 与 Worker

- `domain/outbox.py` 定义 `OutboxEvent` 与 `OutboxEventType`
  （`vector_sync` / `vector_delete` / `archive_agent` / `distill_agent` / `distill_due`）。
- `mems_outbox` 表 + `OutboxRepository` 端口承载事务性副作用；写入 L1 时把
  `vector_sync` 与蒸馏触发事件与主记录在同一事务提交。
- `interfaces/bootstrap.py` 中的 `OutboxWorker` 原子 claim 事件（`pending`→
  `claimed`，带 owner 与租约超时），按事件类型分发给处理器，成功 `done`、
  失败指数退避后回到 `pending` 重试；处理期间定期续租，owner 丢失时取消任务。
  蒸馏部分失败或候选被锁时不会误标完成。成功批次有剩余候选则续批；合并到已 claim 事件的写入通过 payload 唤醒标记保留，续批不消耗失败重试额度。L2 Profile/Fact 使用 active 部分唯一约束，
  单值 Fact 额外使用事务级范围锁，唯一冲突在 savepoint 回滚后确定性重试。
- 默认在 `main.py` lifespan 内启动进程内 worker；`python -m mems.worker`
  可作为独立 worker 水平扩展。

---

## 5. 自动化流水线

### 5.1 L0→L1 自动双写

用户调用 `/v1/mems/write` 时，L1 主记录与 `vector_sync`、蒸馏触发事件先在
同一事务提交，再尽力写 L0 缓存；L0 失败返回 degraded success，不回滚 L1。
向量副本由 Outbox worker 异步最终一致；L0 查询使用 Identity 级 ZSET 有界召回。

### 5.2 蒸馏任务

- **阈值触发**: 普通写入 enqueue `distill_due` 事件（按 `aggregate_id=global`
  去重），worker 检查未蒸馏记录；达到 `DISTILL_THRESHOLD`（默认 100）后展开
  为按 agent 的 `distill_agent` 事件
- **高价值即时**: `importance_score >= DISTILL_HIGH_IMPORTANCE_THRESHOLD`
  （默认 0.8）的记录写入后 enqueue `distill_agent`（batch=
  `DISTILL_IMMEDIATE_BATCH_SIZE`，默认 1），不等待全局阈值
- **无定时任务**: 蒸馏不依赖 cron，由写入路径 enqueue、Outbox worker 消费；
  并发互斥由 Outbox 状态机 claim 承担，不依赖进程内布尔锁
- **批内排序**: 非 force 蒸馏按 `importance_score DESC, created_at ASC` 取批，
  保证高价值优先处理
- **运行前提**: LLM_PROVIDER=openai 且配置可用的 OpenAI-compatible LLM；provider 留空时写入不 enqueue 蒸馏，已有事件无副作用完成，手动再蒸馏不调用 LLM。空/无提取字段的响应视为失败，不标记来源已蒸馏
- **来源顺序**: Profile 与单值 Fact 按原始 created_at 对账，旧来源不能覆盖更新值；同值合并证据且验证时间不回退

```python
# application/distill_service.py
class DistillApplicationService:
    async def distill(self, agent_id, batch_size, force, min_importance) -> DistillResponse:
        ...
```

### 5.3 归档任务

- **定时触发**: 每天 3:00 AM，调度器 enqueue `archive_agent` 事件；worker 执行
  JSONL 文件写入与 `mark_archived`，同一 SQL 事务 enqueue `vector_delete`。向量同步持有 L1 行锁直到远端 upsert 完成，避免归档删除后副本复活；召回对 SQL 已过滤的向量候选进行有界分页补取。

```python
# interfaces/bootstrap.py
async def trigger_archive_automatically(agent_id: str = None) -> Dict:
    ...
```

### 5.4 再蒸馏任务（手动）

- **触发方式**: `POST /v1/mems/redistill`
- **输入输出**: 读取 L3 JSONL 归档，复用 `DistillApplicationService.process_source`
  走提取 + 确定性对账 + 版本链升级 L2；`source_id` 保留原始 L1 id，并记录
  `l3_path/l3_line` 兜底证据指针
- **对账收敛**: LLM 只做结构化提取，`ReconciliationService` 是唯一确定性对账
  入口，不再有 LLM 对账与代码对账的双重逻辑
- **去重**: 表 `mems_redistill_progress(content_hash, model)`，唯一键
  `(content_hash, model)`，`model` = 运行时 `settings.OPENAI_MODEL`
- **过滤**: 支持 agent / created_at 时间范围 / min_importance，单次上限
  `REDISTILL_BATCH_SIZE`（默认 100）
- **容错**: LLM 失败或损坏行跳过并记日志、不标记进度，下次可重试

---

## 6. 调度器使用

### 6.1 注册定时任务

当前调度器只负责归档任务（蒸馏为阈值触发，无定时任务）：

```python
from mems.infrastructure.external.scheduler import scheduler_service
from mems.interfaces.bootstrap import trigger_archive_automatically

# 在 main.py lifespan 中注册
scheduler_service.add_archive_job(trigger_archive_automatically, hour=3, minute=0)
scheduler_service.start()
```

### 6.2 任务函数签名

```python
async def my_job(agent_id: str = None) -> Dict[str, Any]:
    """任务函数必须返回 Dict"""
    return {"status": "ok"}
```

---

## 7. 常见模式

### 7.1 批量处理

```python
async def batch_process(items: List, batch_size: int = 50):
    for i in range(0, len(items), batch_size):
        batch = items[i:i + batch_size]
        await process_batch(batch)
```

### 7.2 错误处理

```python
try:
    result = await service.operation()
except Exception as e:
    logger.error(f"Operation failed: {e}")
    raise HTTPException(status_code=500, detail=str(e))
```

### 7.3 事务处理

```python
uow: UnitOfWork = ...  # 通过构造器注入
try:
    repository.add(record)
    uow.commit()
except Exception:
    uow.rollback()
    raise
```

### 7.4 第三方 Agent 接入时序

Mems 不管理会话上下文。推荐时序：

1. `POST /v1/mems/query` — 召回相关记忆
2. 调用方自行组装 prompt 并生成回答
3. `POST /v1/mems/write` — 将值得记住的内容写入系统

先记再查或先查再记都可以，由调用方决定。

---

## 8. 测试

```bash
# 启动测试所需的 PostgreSQL（本地开发）
docker compose up -d postgres

# 运行测试
uv run pytest

# 代码检查
uv run ruff check src/ tests/ scripts/

# 类型检查
uv run mypy src/

# 文档站构建检查
cd docs && npm run build
```

SQL 层测试需要专用 PostgreSQL 数据库，默认连接
`postgresql+psycopg://mems:***@localhost:5432/mems_test`。本地可通过
`docker compose up -d postgres` 启动，GitHub Actions 的 Tests workflow 通过
PostgreSQL service 提供相同环境。Redis、向量库、Embedding 和 LLM 仍使用
`tests/conftest.py` 中的 Fake 实现，无需启动对应服务。

测试夹具只会对名称以 `_test` 结尾的数据库执行 `drop_all/create_all`；若外部
`DATABASE_URL` 指向其他数据库，测试会拒绝运行，避免误删开发或生产数据。
测试默认关闭 Outbox worker（`OUTBOX_WORKER_ENABLED=False`），需要验证最终一致时
手动 `worker.run_once()` 排空。新增端点时也需要使用 `Depends` 注入以保证测试覆盖。

---

## 9. 启动服务

```bash
# 开发模式
uv run python -m mems.main

# 或
uvicorn mems.main:app --reload --port 8210
```

应用启动只初始化数据库结构，不会自动清库。开发环境需要全量重建时，先停止应用，
再显式执行 `uv run python scripts/reset_dev_state.py --yes`；该命令删除配置数据库中
的表、清空配置的 Redis DB、删除 L3 归档文件与所有 Qdrant collection，然后重建结构。

---

## 10. 环境变量

详见 `.env.example`，核心配置：

| 配置 | 说明 |
|------|------|
| `DATABASE_URL` | PostgreSQL 连接（`postgresql+psycopg`） |
| `REDIS_HOST/PORT` | Redis 连接 |
| `QDRANT_URL` / `QDRANT_HOST/PORT` | Qdrant 连接 |
| `EMBEDDING_PROVIDER` | embedding 模型 (sentence-transformers/openai) |
| `OPENAI_*` | OpenAI-compatible LLM / embedding 配置 |
| `LLM_PROVIDER` | 可选 LLM provider；留空禁用蒸馏，设为 `openai` 时需配置 `OPENAI_API_KEY` |
| `APP_ENV` | development / test / production |
| `SCHEDULER_ENABLED` | 启用调度器 |
| `OUTBOX_WORKER_ENABLED` | 是否在 lifespan 内启动进程内 Outbox worker |
| `OUTBOX_LEASE_SECONDS` | Outbox claim 租约秒数（默认 300，最小 60） |
| `OUTBOX_MAX_ATTEMPTS` | Outbox 事件最大投递尝试次数（默认 5） |
| `WORKER_POLL_SECONDS` | 独立 worker 轮询间隔 |
| `REDISTILL_BATCH_SIZE` | 每次手动再蒸馏的硬上限（1-1000） |
| `HTTP_REQUEST_MAX_BYTES` | HTTP 请求体字节上限，默认 1 MiB |
| `QUERY_MAX_CHARS` | 查询文本字符上限，默认 8000 |
| `MEMORY_CONTENT_MAX_CHARS` | 记忆正文上限，默认 32000 |
| `MEMORY_MESSAGE_MAX_COUNT` | 单次写入消息条数上限，默认 100 |
| `MEMORY_MESSAGE_CONTENT_MAX_CHARS` | 单条消息正文上限，默认 32000 |
| `LOG_HTTP_BODY_ENABLED` | 是否记录 HTTP 请求/响应 JSON body（默认关闭，含记忆原文） |
| `LOG_HTTP_BODY_MAX_CHARS` | 单条 body 日志最大字符数（默认 2000，超出截断） |

---

## 11. 端口规划

| 服务 | 端口 | 说明 |
|------|------|------|
| Mems API | 8210 | FastAPI 主服务 |
| Mems 控制台开发服务 | 8219 | Vite；正式构建由 8210 /console/ 同源提供 |
| MCP Server | 8210 | MCP 协议服务 (预留) |
| Qdrant | 6333 | 向量数据库 |
| Redis | 6379 | L0 热记忆缓存 |

---

## 12. 开源协议

Licensed under the Apache License, Version 2.0. See [LICENSE](LICENSE) file for details.

---

*最后更新: 2026-11-29*
