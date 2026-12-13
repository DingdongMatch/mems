"""FastAPI dependency composition root."""

from __future__ import annotations

from fastapi import Depends
from sqlmodel import Session

from mems.application.distill_service import DistillApplicationService
from mems.application.knowledge_read_service import ReadKnowledgeService
from mems.application.search_service import SearchMemoryService
from mems.application.memory_read_service import ReadMemoryService
from mems.application.redistillation_runs_service import (
    CreateRedistillationRunService, ReadRedistillationRunService,
)
from mems.domain.ports import RedistillationRunRepository
from mems.infrastructure.persistence.repositories.redistillation_runs import SqlRedistillationRunRepository
from mems.application.redistill_service import RedistillApplicationService
from mems.application.status_service import StatusApplicationService
from mems.application.write_service import WriteMemoryService
from mems.config import settings
from mems.domain.ports import (
    Clock,
    EmbeddingPort,
    EpisodicRepository,
    HealthCheckPort,
    KnowledgeRepository,
    LLMPort,
    OutboxRepository,
    SchedulerPort,
    UnitOfWork,
    VectorStorePort,
    WorkingMemoryStore,
)
from mems.infrastructure.external.clock import system_clock
from mems.infrastructure.external.embedding import get_embedding_service
from mems.infrastructure.external.jsonl import JsonlReader
from mems.infrastructure.external.llm import get_llm_service
from mems.infrastructure.external.redis_service import redis_service
from mems.infrastructure.external.scheduler import scheduler_service
from mems.infrastructure.external.vector_service import vector_service
from mems.infrastructure.persistence.database import get_session
from mems.infrastructure.persistence.repositories import (
    SqlArchiveRepository,
    SqlEpisodicRepository,
    SqlKnowledgeRepository,
    SqlOutboxRepository,
    SqlRedistillProgressRepository,
    build_repositories,
)
from mems.infrastructure.persistence.uow import (
    SqlDatabaseHealthCheck,
    SqlUnitOfWork,
)


def get_episodic_repository(
    session: Session = Depends(get_session),
) -> EpisodicRepository:
    return SqlEpisodicRepository(session)


def get_knowledge_repository(
    session: Session = Depends(get_session),
) -> KnowledgeRepository:
    return SqlKnowledgeRepository(session)


def get_archive_repository(
    session: Session = Depends(get_session),
) -> SqlArchiveRepository:
    return SqlArchiveRepository(session)


def get_redistill_progress_repository(
    session: Session = Depends(get_session),
) -> SqlRedistillProgressRepository:
    return SqlRedistillProgressRepository(session)


def get_outbox_repository(
    session: Session = Depends(get_session),
) -> OutboxRepository:
    return SqlOutboxRepository(session)


def get_unit_of_work(
    session: Session = Depends(get_session),
) -> UnitOfWork:
    return SqlUnitOfWork(session)


def get_database_health(
    session: Session = Depends(get_session),
) -> HealthCheckPort:
    return SqlDatabaseHealthCheck(session)


async def get_working_memory_store() -> WorkingMemoryStore:
    return redis_service


async def get_vector_store() -> VectorStorePort:
    return vector_service


async def get_embedding_port() -> EmbeddingPort:
    return await get_embedding_service()


async def get_llm_port() -> LLMPort:
    return await get_llm_service()


def get_scheduler_port() -> SchedulerPort:
    return scheduler_service


def get_clock_port() -> Clock:
    return system_clock


def get_write_service(
    store: WorkingMemoryStore = Depends(get_working_memory_store),
    episodic: EpisodicRepository = Depends(get_episodic_repository),
    outbox: OutboxRepository = Depends(get_outbox_repository),
    uow: UnitOfWork = Depends(get_unit_of_work),
    clock: Clock = Depends(get_clock_port),
) -> WriteMemoryService:
    return WriteMemoryService(
        store=store,
        episodic=episodic,
        outbox=outbox,
        uow=uow,
        clock=clock,
    )


def get_knowledge_read_service(
    knowledge: KnowledgeRepository = Depends(get_knowledge_repository),
) -> ReadKnowledgeService:
    return ReadKnowledgeService(knowledge)


def get_memory_read_service(
    episodic: EpisodicRepository = Depends(get_episodic_repository),
) -> ReadMemoryService:
    return ReadMemoryService(episodic)


def get_redistillation_run_repository(
    session: Session = Depends(get_session),
) -> RedistillationRunRepository:
    return SqlRedistillationRunRepository(session)


def get_redistillation_run_reader(
    runs: RedistillationRunRepository = Depends(get_redistillation_run_repository),
) -> ReadRedistillationRunService:
    return ReadRedistillationRunService(runs)


def get_search_service(
    store: WorkingMemoryStore = Depends(get_working_memory_store),
    episodic: EpisodicRepository = Depends(get_episodic_repository),
    knowledge: KnowledgeRepository = Depends(get_knowledge_repository),
    vector: VectorStorePort = Depends(get_vector_store),
    embedding: EmbeddingPort = Depends(get_embedding_port),
    clock: Clock = Depends(get_clock_port),
    session: Session = Depends(get_session),
) -> SearchMemoryService:
    from mems.infrastructure.persistence.lexical import SqlLexicalRepository
    return SearchMemoryService(
        store=store,
        episodic=episodic,
        knowledge=knowledge,
        vector=vector,
        embedding=embedding,
        clock=clock,
        l0_recall_max_snapshots=settings.L0_RECALL_MAX_SNAPSHOTS,
        lexical=SqlLexicalRepository(session, settings.QUERY_LEXICAL_BACKEND),
        mode=settings.QUERY_RETRIEVAL_MODE,
        candidate_k=settings.QUERY_CANDIDATE_K,
        rrf_constant=settings.QUERY_RRF_CONSTANT,
        max_context_chars=settings.QUERY_MAX_CONTEXT_CHARS,
    )


def get_redistill_service(
    session: Session = Depends(get_session),
    clock: Clock = Depends(get_clock_port),
    llm: LLMPort = Depends(get_llm_port),
) -> RedistillApplicationService:
    repos = build_repositories(session)
    distill_service = DistillApplicationService(
        episodic=repos.episodic,
        knowledge=repos.knowledge,
        outbox=repos.outbox,
        llm=llm,
        clock=clock,
        uow=SqlUnitOfWork(session),
    )
    return RedistillApplicationService(
        session=session,
        repos=repos,
        archive_reader=JsonlReader(settings.storage_l3_path),
        storage_path=settings.storage_l3_path,
        distill_service=distill_service,
        clock=clock,
        model=settings.OPENAI_LLM_MODEL,
        batch_size=settings.REDISTILL_BATCH_SIZE,
    )


def get_redistillation_run_service(
    processor: RedistillApplicationService = Depends(get_redistill_service),
    runs: RedistillationRunRepository = Depends(get_redistillation_run_repository),
    uow: UnitOfWork = Depends(get_unit_of_work),
    clock: Clock = Depends(get_clock_port),
) -> CreateRedistillationRunService:
    return CreateRedistillationRunService(
        processor, runs, uow, clock, settings.OPENAI_LLM_MODEL,
        enabled=settings.LLM_PROVIDER == "openai",
    )


def get_status_service(
    episodic: EpisodicRepository = Depends(get_episodic_repository),
    knowledge: KnowledgeRepository = Depends(get_knowledge_repository),
    store: WorkingMemoryStore = Depends(get_working_memory_store),
    vector: VectorStorePort = Depends(get_vector_store),
    scheduler: SchedulerPort = Depends(get_scheduler_port),
    clock: Clock = Depends(get_clock_port),
    health: HealthCheckPort = Depends(get_database_health),
    outbox: OutboxRepository = Depends(get_outbox_repository),
) -> StatusApplicationService:
    return StatusApplicationService(
        episodic=episodic,
        knowledge=knowledge,
        outbox=outbox,
        store=store,
        vector=vector,
        scheduler=scheduler,
        clock=clock,
        health=health,
    )


__all__ = [
    "get_episodic_repository",
    "get_knowledge_repository",
    "get_archive_repository",
    "get_redistill_progress_repository",
    "get_outbox_repository",
    "get_unit_of_work",
    "get_database_health",
    "get_working_memory_store",
    "get_vector_store",
    "get_embedding_port",
    "get_scheduler_port",
    "get_clock_port",
    "get_write_service",
    "get_memory_read_service",
    "get_knowledge_read_service",
    "get_search_service",
    "get_redistill_service",
    "get_redistillation_run_repository",
    "get_redistillation_run_reader",
    "get_redistillation_run_service",
    "get_status_service",
    "get_llm_port",
]
