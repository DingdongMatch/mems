import inspect
import logging
import asyncio
from pathlib import Path
from fastapi import FastAPI
from contextlib import asynccontextmanager

from mems.config import PROJECT_ROOT, settings
from mems.infrastructure.external.embedding import close_embedding_service
from mems.infrastructure.external.llm import close_llm_service
from mems.infrastructure.external.redis_service import close_redis_service
from mems.infrastructure.external.vector_service import close_vector_service
from mems.infrastructure.persistence.database import engine, validate_db
from mems.interfaces.api import console, knowledge, memories, redistillation_runs
from mems.interfaces.api.console_static import ConsoleStaticFiles
from mems.interfaces.api.middleware import RequestSizeLimitMiddleware
from mems.interfaces.bootstrap import build_outbox_worker
from mems.infrastructure.external.scheduler import scheduler_service
from mems.infrastructure.external.observability import (
    RequestContextMiddleware,
    configure_logging,
)


logger = logging.getLogger(__name__)
configure_logging(settings.LOG_LEVEL)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Validate the database and manage storage, workers, and scheduler.

    启动只校验数据库；结构初始化由命令行显式执行。
    """
    worker_task = None
    try:
        validate_db()
        Path(settings.storage_l3_path).mkdir(parents=True, exist_ok=True)

        if settings.OUTBOX_WORKER_ENABLED:
            worker_task = asyncio.create_task(build_outbox_worker().run_forever())
        app.state.outbox_worker_task = worker_task

        if settings.SCHEDULER_ENABLED:
            from mems.interfaces.bootstrap import trigger_archive_automatically

            scheduler_service.add_archive_job(
                trigger_archive_automatically,
                hour=settings.ARCHIVE_CRON_HOUR,
                minute=settings.ARCHIVE_CRON_MINUTE,
            )
            scheduler_service.start()
            logger.info(
                "Scheduler started with archive job (distill is threshold-triggered)"
            )

        yield
    finally:
        app.state.outbox_worker_task = None
        if settings.SCHEDULER_ENABLED:
            await _cleanup("scheduler", scheduler_service.shutdown)

        if worker_task is not None:
            worker_task.cancel()
            try:
                await worker_task
            except asyncio.CancelledError:
                pass
            except Exception:
                logger.exception("Outbox worker cleanup failed")

        await _cleanup("Redis", close_redis_service)
        await _cleanup("vector store", close_vector_service)
        await _cleanup("embedding provider", close_embedding_service)
        await _cleanup("LLM provider", close_llm_service)
        await _cleanup("database engine", engine.dispose)


async def _cleanup(name: str, callback) -> None:
    """Run one lifecycle cleanup without preventing the remaining cleanups."""
    try:
        result = callback()
        if inspect.isawaitable(result):
            await result
    except Exception:
        logger.exception("Failed to close %s during application shutdown", name)


app = FastAPI(
    title="Mems - Layered Memory System / 分层记忆系统",
    description=(
        "## Overview / 概述\n"
        "Mems is experimental memory infrastructure for AI agents, with no official release. It stores source memories, recalls evidence, and distills reusable knowledge. APIs, configuration, and database schemas may change; incompatible development data is reset rather than migrated.\n\n"
        "Mems 是处于研发实验阶段的 AI Agent 记忆基础设施，尚未发布正式版本。它保存原文、召回证据并提炼知识。API、配置与数据库结构可能变化；不兼容开发数据直接重置，不提供升级迁移脚本。\n\n"
        "## Core Design Philosophy / 核心设计哲学\n"
        "Unlike a single-layer vector database or basic RAG stack, Mems is designed to control memory entropy in long-running agents:\n\n"
        "- **⚡ Hot memory cache (L0)**: Redis-backed recent-memory cache for fast recall without owning agent runtime state.\n"
        "- **🧠 Asynchronous knowledge distillation (L2)**: An automated LLM pipeline that extracts stable semantic facts from raw L1 narratives, enabling evolution from experience to cognition.\n"
        "- **🔍 Evidence grounding**: L2 distilled outputs stay strongly linked to the original L1 source material, avoiding black-box knowledge and keeping every inference traceable.\n"
        "- **📜 Century-scale archive (L3)**: A text-first strategy that turns ultra-long-term memory into persistent JSONL files, resisting hardware turnover and format obsolescence.\n"
        "- **🛡️ Consistent memory partitioning**: Tenant/User/Agent identity and caller-provided namespace context are applied across storage adapters; business authorization stays in the caller application.\n"
        "- **🔌 Atomic integration**: An extremely compact API design centered on `Remember -> Recall`.\n\n"
        "与传统的单层向量数据库（RAG）不同，Mems 解决了 Agent 在长期运行中的“信息熵增”问题：\n\n"
        "- **⚡ 热记忆缓存 (L0)**：基于 Redis 的近期记忆缓存，用于快速召回，但不接管 Agent 运行时状态。\n"
        "Distillation V2 uses English instructions with source-language content and verbatim evidence; "
        "profiles have explicit owner/named/legacy_unknown subjects. Initialize the current schema explicitly before startup; "
        "API and worker startup only validate it.\n\n"
        "- **🧠 异步知识蒸馏 (L2)**：自动化 LLM 流水线，从 L1 原始叙事中提炼**稳定的语义事实**，实现从“经历”到“认知”的进化。\n"
        "- **🔍 证据溯源 (Grounding)**：L2 提炼结果强关联 L1 原始语料，拒绝黑盒知识，确保 Agent 每一个推论都有据可查。\n"
        "- **📜 跨世纪归档 (L3)**：采用 **Text-First** 策略，将超长期记忆转化为 JSONL 持久化文件，对抗硬件更迭与格式淘汰。\n"
        "- **🛡️ 一致的记忆分区**：Tenant/User/Agent identity 与调用方提供的 namespace 上下文在各存储适配器中保持一致；业务授权由调用方应用负责。\n"
        "- **🔌 原子化接入**：围绕 `Remember -> Recall` 的极简 API 设计。\n\n"
        "Canonical identity + namespace keys are limited to 512 UTF-8 bytes (HTTP 422). Creation returns 201 with Location; re-distillation returns 503 when disabled and 500 for run-level failures, retaining committed counts.\n"
        "identity + namespace 规范键最多 512 UTF-8 字节，超限返回 422。创建返回 201 和 Location；再蒸馏禁用返回 503，运行异常返回 500 并保留已提交计数。\n\n"
        "## Public APIs / 公开接口\n"
        "1. `POST /v1/memories` remembers memory content into L0/L1.\n"
        "2. `POST /v1/memories/search` recalls L0/L1/L2 with PostgreSQL BM25 + vector RRF, L2 source support by default, optional L2 protection and subject weighting, deduplication and an optional whole-record max_context_chars budget.\n"
        "3. `POST /v1/redistillation-runs` re-distills archived L3 records into L2 with the current model.\n"
        "4. `GET /v1/mems/status` shows system and pipeline status.\n"
        "5. `GET /v1/mems/health` is a lightweight health check.\n"
        "6. `GET /v1/knowledge` reads active L2 profiles and stored summaries with flat query parameters and independent pagination, without calling an LLM.\n"
        "7. `GET /v1/memories/{memory_id}` reads a persisted memory in an exact partition.\n"
        "8. `GET /v1/redistillation-runs/{run_id}` reads the durable status and counts of a synchronous run.\n\n"
        "1. `POST /v1/memories` 将记忆内容写入 L0/L1。\n"
        "2. `POST /v1/memories/search` 使用 PostgreSQL BM25 + 向量 RRF 跨 L0/L1/L2 召回，默认用 L2 命中增强来源排序，可选 L2 补充保护及主体降权，支持去重及 max_context_chars 整条正文预算。\n"
        "3. `POST /v1/redistillation-runs` 用当前模型将归档 L3 记录再蒸馏到 L2。\n"
        "4. `GET /v1/mems/status` 查看系统和流水线状态。\n"
        "5. `GET /v1/mems/health` 做轻量健康检查。\n"
        "6. `GET /v1/knowledge` 使用 URL 参数精确读取有效 L2 画像和已有摘要，独立分页，不调用 LLM。摘要列表不代表完整用户总览。\n"
        "7. `GET /v1/memories/{memory_id}` 精确读取已持久化记忆。\n"
        "8. `GET /v1/redistillation-runs/{run_id}` 读取同步再蒸馏运行的持久化状态和计数。"
        "\n\n## Internal console / 内部控制台\n"
        "Read-only GET /v1/console/* endpoints provide global observation. "
        "CONSOLE_TENANT_ID unset includes all tenants and NULL-tenant data; "
        "setting it restricts console access to that tenant. "
        "ConsoleAccessToken bearer authentication is required when configured; "
        "production refuses console access without a token. "
        "Build the Ant Design frontend to serve it at /console/.\n"
        "控制台支持全局只读观测，可配置限定 tenant，不提供手动蒸馏、编辑或删除；默认展示 L2 摘要与来源 ID，可切换画像及主体。"
    ),
    version="0.1.0",
    lifespan=lifespan,
)
app.add_middleware(
    RequestSizeLimitMiddleware,
    max_bytes=settings.HTTP_REQUEST_MAX_BYTES,
)
app.add_middleware(
    RequestContextMiddleware,
    log_bodies=settings.LOG_HTTP_BODY_ENABLED,
    max_body_chars=settings.LOG_HTTP_BODY_MAX_CHARS,
)

app.include_router(memories.router)
app.include_router(memories.monitor_router)
app.include_router(knowledge.router)
app.include_router(redistillation_runs.router)
app.include_router(console.router)

console_dist = PROJECT_ROOT / settings.CONSOLE_STATIC_PATH
if settings.CONSOLE_ENABLED and (console_dist / "index.html").is_file():
    app.mount("/console", ConsoleStaticFiles(directory=console_dist), name="console")


if __name__ == "__main__":
    import uvicorn

    Path(settings.storage_l3_path).mkdir(parents=True, exist_ok=True)
    uvicorn.run(
        "mems.main:app", host=settings.APP_HOST, port=settings.APP_PORT, reload=True
    )
