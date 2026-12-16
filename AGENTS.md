# Mems 开发指南

> 本文件用于 AI 辅助开发，帮助理解项目结构和开发规范。

---

## 1. 项目概述

**Mems** 是面向 AI Agent 的记忆基础设施。通过四层冷热解耦架构，提供低成本检索、结构化进化和长期归档的记忆基座。

当前项目处于研发实验阶段，尚未发布正式版本。API、配置与数据库结构允许不兼容变更；
开发数据可丢弃，不维护旧库升级、迁移和历史回填脚本。结构变化后显式重置开发状态。
包版本与 ExtractionV2 等内部标记不代表稳定产品发布。

Mems 的核心理念：

```text
Mems 存储和召回记忆，不管理运行时状态
Mems 记忆随模型进化：L3 归档可再蒸馏，模型变化后手动更新 L2 并保留适用的版本链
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
│   ├── search_service.py  # RecallMemories 编排器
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

- `POST /v1/memories`: 先持久化 L1 主记录与 Outbox，再尽力写 L0 热缓存 — 只接收 `content` / `messages` / identity 字段，不接收运行时状态；返回 201，包含 id / l1_id 和精确分区的 Location。
- `GET /v1/memories/{memory_id}`：按 identity / namespace 精确读取 L1 资源（含已归档记录）；不存在或分区不匹配返回 404，不返回内部向量 ID 或异常。
- `GET /v1/knowledge`：SQL 精确读取有效 L2 画像和来源摘要；user_id /
  agent_id 必填，tenant_id 省略精确匹配 NULL；namespace 省略只查默认分区。
  参数均在 URL，namespace/include 用重复同名参数；include 默认 profiles/summaries，
  两类独立游标分页，profiles_limit/summaries_limit=1..100，默认分别 100/10；
  profiles_cursor / summaries_cursor 分别续页；
  游标绑定 identity/namespace/类型，切换条件须清空。不触发蒸馏或调用外部服务。
  空数据 200，读取失败 500；已有摘要不代表完整用户总览。
- `POST /v1/memories/search`: 跨 L0/L1/L2 混合召回——L0 活跃会话快照 + L1/L2 向量与
  SQL 候选。PostgreSQL GIN 投影 + 精确 BM25（ASCII 整词/连续 CJK bigram，k1=1.2/b=0.75），
  L2 先融合 BM25/全部 L2 知识向量/完整实体，再作为一路全局 RRF（默认常数 10）。
  默认 source_hybrid 按分区内完整实体 DF 的平方根倒数降权，候选截取前计算。
  每条 L2 向量按 1/((常数+名次)×来源数) 支持同分区已有 L1 候选，同来源取最大值。
  L2 BM25 第一条若来源为空或未被暂排前 top_k 中的 L1 完全覆盖，可获一票直返加分。
  protected_hybrid 先按预算和去重规则预选，再从 L2 内部融合前两名中给至多一条
  未入选且补充新来源的知识加一票。subject_hybrid 在此基础上先按分区识别查询唯一命中
  的 named 主体，其他具名主体的直返分减半，且不获补充票。L1 说话人不作主体推断。
  hybrid 保留原等权分层融合，不启用这三项策略。
  每路候选 max(64, top_k)，不再叠加置信度/重要度/意图/新鲜度加分；同分按稳定类型/ID。
  QUERY_RETRIEVAL_MODE=l1_hybrid 仅查 L1；QUERY_LEXICAL_BACKEND=scan 为参考/回退。
  索引未就绪或版本不匹配自动扫描；SQL 失败仍通用 500。每请求最多一次查询 Embedding。
  正文按完全相同记录/文本去重，不合并被删来源；混合模式来源 Jaccard 惩罚 0.15，不补取来源。
  max_context_chars 可选/null 使用服务端上限 32000，正数且不超上限，否则 422；按 Unicode
  码点含记录间两个换行，整条放不下则跳过，不截断。top_k 仍默认 5、范围 1–100，total 为实际数。
- `POST /v1/redistillation-runs`: 手动触发 L3→L2 再蒸馏，用当前 `OPENAI_LLM_MODEL`
  升级 L2；`tenant_id` / `user_id` / `agent_id` 必填，`namespace` 省略时只处理
  该 identity 的默认分区；缺少请求体或空 `{}` 返回 422；按「内容指纹 + 模型名 + 流程指纹 + 上下文指纹」
  去重，模型更换后旧数据可显式重蒸馏。同步执行并写入 mems_redistillation_run；
  完成返回 201 + Location，来源部分失败 status=partially_failed；LLM 禁用返回 503，
  运行级失败返回 500，保留已提交计数和失败运行地址。日期区间含两端，start_date > end_date
  返回 422，相等允许，无时区时间按 UTC 解释。
- `GET /v1/redistillation-runs/{run_id}`：按相同 identity/namespace 查询持久化运行，
  不调用 LLM；不存在或分区不匹配返回 404。进程中断后 running 表示最后持久化状态，不自动恢复。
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
- 规范 namespace JSON 键（包括 identity、版本标记与分隔符）最多 512 UTF-8 字节；write/query/redistill/knowledge/read 超限统一返回 422，默认分区同样适用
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

**MemsSearchRequest** 同样支持 `namespace: list[str]`，用于精确查询对应分区；
省略时使用该 identity 的默认分区，不隐式扩展到子路径；写入与查询需使用相同路径。

**MemsKnowledgeReadRequest**：tenant_id 可选，user_id / agent_id 必填，namespace 默认 []；
include 只允许 profiles / summaries 且不可重复或为空；URL 参数分别为
profiles_limit/profiles_cursor 与 summaries_limit/summaries_cursor；无请求体。
不接受 session_id。响应只包含选中部分，每部分包含 items / has_more / next_cursor；
画像兼容增加 subject_kind/subject；公开 id/category/key/value/confidence/version/first_seen_at/last_verified_at/source_l1_ids，
摘要公开 id/summary_type/content/created_at/last_verified_at/source_l1_ids。
画像按 category/key/id 升序，摘要按 created_at/id 降序。只读实时分页，不保证并发更新下快照一致。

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

**RedistillationRunResponse**：包含 id/status/model/identity/namespace/created_at/completed_at/error_code，
以及 RedistillResponse 的 success/attempted/failed/processed/created/updated/skipped/message。
attempted 为尝试数，failed 为来源失败数，processed 为已提交成功数；失败不写来源进度。
完成返回 201，来源部分失败 success=false/status=partially_failed；LLM 禁用返回 503，
运行异常返回 500 并保留计数与运行 Location。读取运行 GET 返回 200，即使资源 status=failed。

**SearchResultItem**
```python
class SearchResultItem(BaseModel):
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

### 3.2.1 派生词法索引

- mems_lexical_document 以来源类型/ID 唯一，包含精确分区、独立 L1/L2 语料组、terms、
  TF、长度、规范化实体、候选词、摘要与版本。terms/entity_terms 使用原生 GIN，分区
  B-tree 覆盖长度；业务原表是权威数据。不索引 archived L1、非 active 画像/事实或冲突日志。
- 词法索引维护必须在来源行变更的同一事务（含 savepoint）中调用 sync_projection；
  仅向量同步状态或来源合并不重分词，来源从业务表实时 hydrate。
- mems_lexical_state 保存就绪状态与分词版本；不得把部分投影当完整语料。空库初始化
  即 ready；未就绪或版本不匹配时扫描回退，不在启动时修复或回填。
- 不提供旧数据回填/切换 CLI。索引不兼容或直接 SQL 实验后，停止全部写入进程并
  重置开发状态。lexical_validation.py 提供只读一致性校验，不修补派生数据。
- 纯核心在 domain/services/retrieval.py，不导入配置/数据库/模型；通过核心、SQL 索引
  和事务测试验证检索行为。SQL 测试仅使用专用 _test 库。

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

### 4.3 Embedding 与 LLM 服务

```python
embedding_service = await get_embedding_service()
vectors = await embedding_service.embed(["text"])
```

Embedding 与 LLM 分别由 `infrastructure/external/embedding.py` 和 `llm.py` 中的
Provider 实现。LLM 使用 `get_llm_provider()` 工厂、异步 `get_llm_service()`
单例入口与 `close_llm_service()` 清理；OpenAI SDK 客户端由 Provider 实例延迟创建
并复用，只读取 `OPENAI_LLM_*` 配置。`LLM_PROVIDER` 留空时返回
`DisabledLLMProvider`，不需要密钥，也不创建客户端，直接调用 `chat()` 会报错。

```python
from mems.infrastructure.external.llm import get_llm_service

llm = await get_llm_service()
reply = await llm.chat([{"role": "user", "content": "Extract memory facts"}])
```

应用层只依赖 `LLMPort`。API 通过异步 `get_llm_port()` 注入，后台
`make_distill_service()` 获取 Provider 后传给同步 `build_distill_service(session, llm)`；
API 与独立 worker 在退出时统一关闭共享 Provider。

### 4.4 向量服务

```python
vector_service = await get_vector_service()  # 使用 Depends 注入以保证测试覆盖
await vector_service.upsert_episodic("collection_name", memory, vector)
await vector_service.upsert_summary("collection_name", summary, vector)
results = await vector_service.search("collection_name", query_vector, filters={...})
```

payload 构造下沉到向量适配器，应用层只传领域对象，不感知 Qdrant 数据形状。

L2 Profile/Fact/Event/Summary 均维护 Qdrant 向量副本。Outbox 只携带 L2 类型、记录 ID
与分区，不携带待同步正文快照；worker 在 embedding/upsert 期间锁定并读取当前 SQL 行，
避免延迟事件覆盖较新的知识。摘要沿用已有 vector_id，新类型用稳定记录引用支持重试。
不维护历史向量升级/回填脚本。研发实验中的旧数据在结构不兼容时显式清空；
新 L2 写入通过同事务 Outbox 同步向量。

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

用户调用 `/v1/memories` 时，L1 主记录与 `vector_sync`、蒸馏触发事件先在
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

- **触发方式**: `POST /v1/redistillation-runs`
- **输入输出**: 读取 L3 JSONL 归档，复用 `DistillApplicationService.process_source`
  走提取 + 确定性对账 + 版本链升级 L2；`source_id` 保留原始 L1 id，并记录
  `l3_path/l3_line` 兜底证据指针
- **对账收敛**: LLM 只做结构化提取，`ReconciliationService` 是唯一确定性对账
  入口，不再有 LLM 对账与代码对账的双重逻辑
- **去重**: 表 `mems_redistill_progress`，唯一键
  `(content_hash, model, pipeline_version, context_fingerprint)`，`model` = 运行时 `settings.OPENAI_LLM_MODEL`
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

1. `POST /v1/memories/search` — 召回相关记忆
2. 调用方自行组装 prompt 并生成回答
3. `POST /v1/memories` — 将值得记住的内容写入系统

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
# 首次初始化（或 --check 只读校验）；API 和 worker 启动不建表
uv run python scripts/init_db.py

# 开发模式
uv run python -m mems.main

# 或
uvicorn mems.main:app --reload --port 8210
```

API 和 worker 启动仅调用 validate_db 做只读结构校验；不建表、不补写标记。
显式执行 `uv run python scripts/init_db.py` 初始化空库的当前模型、索引约束、V2 版本标记
和 ready 词法状态；重复执行保留数据，`--check` 只读校验。旧结构或不完整结构会被拒绝；
项目尚无正式版本，不提供旧库升级、迁移或历史回填脚本；不兼容开发数据显式重置。

开发环境全量重建前停止 API 和全部 worker，再执行
`uv run python scripts/reset_dev_state.py --yes`；不带 --yes 只预览。
先检查全部存储，再清理 Redis `mems:*` 键及配置的事件流、Qdrant `agent_*` 集合、L3
目录内容，最后在 PostgreSQL 同一事务中删除所有 mems_ 前缀表（含废弃旧表），重建当前表及标记。其他数据保留。
任一步失败停止，可重复执行；跨存储删除不能整体回滚。只允许 development/test，
test 必须使用 _test 库。不创建演示数据、不调用模型、不自动启动服务。
建表/校验共享 infrastructure/persistence/schema.py；测试夹具同样使用显式初始化入口。

---

## 10. 环境变量

详见 `.env.example`，核心配置：

| 配置 | 说明 |
|------|------|
| `DATABASE_URL` | PostgreSQL 连接（`postgresql+psycopg`） |
| `REDIS_HOST/PORT` | Redis 连接 |
| `QDRANT_URL` / `QDRANT_HOST/PORT` | Qdrant 连接 |
| `EMBEDDING_PROVIDER` | embedding 模型 (sentence-transformers/openai) |
| `OPENAI_EMBEDDING_*` | OpenAI-compatible Embedding 模型、密钥、地址与超时配置 |
| `OPENAI_LLM_*` | OpenAI-compatible LLM 密钥、地址、模型与超时配置 |
| `LLM_PROVIDER` | 可选 LLM provider；留空禁用蒸馏，设为 `openai` 时需配置 `OPENAI_LLM_API_KEY` |
| `APP_ENV` | development / test / production |
| `SCHEDULER_ENABLED` | 启用调度器 |
| `OUTBOX_WORKER_ENABLED` | 是否在 lifespan 内启动进程内 Outbox worker |
| `OUTBOX_LEASE_SECONDS` | Outbox claim 租约秒数（默认 300，最小 60） |
| `OUTBOX_MAX_ATTEMPTS` | Outbox 事件最大投递尝试次数（默认 5） |
| `WORKER_POLL_SECONDS` | 独立 worker 轮询间隔 |
| `REDISTILL_BATCH_SIZE` | 每次手动再蒸馏的硬上限（1-1000） |
| `HTTP_REQUEST_MAX_BYTES` | HTTP 请求体字节上限，默认 1 MiB |
| `QUERY_MAX_CHARS` | 查询文本字符上限，默认 8000 |
| `QUERY_RETRIEVAL_MODE` | source_hybrid 默认 / protected_hybrid 保护 / subject_hybrid 主体降权 / hybrid 原混排对照 / l1_hybrid 纯 L1 对照 |
| `QUERY_LEXICAL_BACKEND` | indexed 默认 / scan 参考与降级 |
| `QUERY_CANDIDATE_K` | 每路候选默认 64，实际不低于 top_k |
| `QUERY_RRF_CONSTANT` | 等权 RRF 常数默认 10 |
| `QUERY_MAX_CONTEXT_CHARS` | 整条正文字符预算硬上限，默认 32000 |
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

## 13. 蒸馏 V2 契约与数据库校验（2026-12-07）

- 实际提取链路只接受 ExtractionV2 严格 schema，英文指令保留来源语言与逐字证据；
  不恢复已移除的 LLM 对账提示词。schema 禁止多余字段和数值字符串强转；任一候选失败
  则整条来源失败，最多两次提取；无有效内容返回空数组，不写说明性摘要或向量事件。
- Profile/Fact/Event 使用 owner/named 主体；owner 键仅在完整分区内表示所有者。
  named 键按 NFKC/casefold/空白统一后散列，不合并别名。旧记录为 legacy_unknown，
  不猜归属。画像唯一键包含 subject_key；未知主体不自动合并到新画像。
- 关系规则在 domain/services/relation_rules.py。仅 birth_date/birth_place/
  primary_residence/primary_occupation/primary_tool 单值；primary_* 要有明确主要语义。
  拥有、喜好、经历和未知关系多值并存，计划/否定/假设/转述保留限定。
- 上下文只读同 identity、完整 namespace、非空 session_id 的最多四条前文、8000 字符
  连续完整后缀；当前来源不截断、不读后文或 L2。每项必须引用当前来源；仅实际引用
  的前文加入 provenance。读取错误失败，不能当无前文。L3 只用已读且验证过的前文。
- 时间未知为 null，不用 recent 或数据库 created_at 充当发生日期；保留原文时间、
  日/月/年精度与明确原文日期锚点。证据连续子串校验不等同于语义蕴含证明。
- mems_l2_evidence 与 L2 和进度在同一事务/savepoint 提交；历史记录不补造证据。
  流程指纹覆盖提示词/schema/关系与校验代码/上下文策略。旧再蒸馏进度为 legacy。
  提示词升级不重置 L1 is_distilled，也不自动重蒸馏或切换历史 L2。
- scripts/init_db.py 显式初始化当前空库，--check 仅做只读校验；API 和 worker
  启动只检查当前完整结构及版本标记，不用 create_all 修改旧表。
- 项目尚无正式版本，不提供旧库升级、迁移或历史回填工具。开发数据使用
  scripts/reset_dev_state.py 显式清空后按当前结构初始化。
- 词法投影通过来源事务内 sync_projection 维护；未就绪或版本不匹配时 scan 回退。
  正常 L3 再蒸馏仍通过 POST /v1/redistillation-runs 执行。契约与初始化说明见
  docs/src/zh/development/distillation.md。

*最后更新: 2026-12-14*
