"""Ports (interfaces) for repositories and external services.

仓储与外部服务端口定义。领域层只依赖这些接口，具体实现位于基础设施层。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, ContextManager, Optional, Protocol

from mems.domain.archive import ArchiveBatch
from mems.domain.console import (
    ConsoleAgentItem,
    ConsoleArchiveItem,
    ConsoleKnowledgeItem,
    ConsoleOutboxDetail,
    ConsoleOutboxItem,
    ConsoleScope,
    ConsoleTraceRecord,
)
from mems.domain.identity import MemoryIdentity
from mems.domain.knowledge import (
    DistillSource,
    ConflictLog,
    Event,
    Fact,
    Profile,
    ProfileReadPosition,
    Summary,
    SummaryReadPosition,
)
from mems.domain.memory import EpisodicMemory, WorkingMemory
from mems.domain.outbox import OutboxEvent
from mems.domain.redistillation import RedistillationRun
from mems.domain.services.retrieval import Document


class RedistillationRunRepository(Protocol):
    def add(self, run: RedistillationRun) -> None: ...

    def save(self, run: RedistillationRun) -> None: ...

    def get(self, run_id: str, identity: MemoryIdentity) -> RedistillationRun | None: ...


class ConsoleReadRepository(Protocol):
    """Bounded global or tenant-scoped projections; never exposes source bodies."""

    def rollback(self) -> None: ...

    def metrics(
        self, scope: ConsoleScope, since: datetime, archive_cutoff: datetime, now: datetime
    ) -> dict[str, Any]: ...

    def agents(
        self, scope: ConsoleScope, query: str | None, limit: int, after: list[str] | None
    ) -> list[ConsoleAgentItem]: ...

    def knowledge(
        self, scope: ConsoleScope, kind: str, limit: int, before_id: int | None
    ) -> list[ConsoleKnowledgeItem]: ...

    def archives(
        self,
        scope: ConsoleScope,
        start: datetime | None,
        end: datetime | None,
        limit: int,
        before_id: int | None,
    ) -> list[ConsoleArchiveItem]: ...

    def outbox_events(
        self,
        scope: ConsoleScope,
        status: str | None,
        event_type: str | None,
        limit: int,
        before_id: int | None,
    ) -> list[ConsoleOutboxItem]: ...

    def outbox_event(self, scope: ConsoleScope, event_id: int) -> ConsoleOutboxDetail | None: ...

    def traces(self, scope: ConsoleScope, limit: int) -> list[ConsoleTraceRecord]: ...


class ConsoleHealthPort(Protocol):
    """Dependency and process observations, without cross-organization metrics."""

    async def checks(self) -> dict[str, dict[str, Any]]: ...


class WorkingMemoryStore(Protocol):
    """Async L0 working-memory store."""

    async def write(
        self,
        tenant_id: Optional[str],
        user_id: Optional[str],
        agent_id: str,
        session_id: Optional[str],
        messages: list[dict[str, str]],
        content: Optional[str] = None,
        namespace: Optional[str] = None,
        ttl_seconds: int = 1800,
        event_type: str = "write",
    ) -> WorkingMemory: ...

    async def read(
        self,
        agent_id: str,
        session_id: Optional[str] = None,
        tenant_id: Optional[str] = None,
        user_id: Optional[str] = None,
        namespace: Optional[str] = None,
    ) -> Optional[WorkingMemory]: ...

    async def list_active(
        self,
        agent_id: str,
        tenant_id: Optional[str] = None,
        user_id: Optional[str] = None,
        namespace: Optional[str] = None,
        limit: int = 10,
    ) -> list[WorkingMemory]: ...

    async def delete(
        self,
        agent_id: str,
        session_id: Optional[str] = None,
        tenant_id: Optional[str] = None,
        user_id: Optional[str] = None,
        namespace: Optional[str] = None,
    ) -> bool: ...

    async def append_messages(
        self,
        tenant_id: Optional[str],
        user_id: Optional[str],
        agent_id: str,
        session_id: Optional[str],
        messages: list[dict[str, str]],
        content: Optional[str] = None,
        ttl_seconds: int = 1800,
        max_buffer_size: int = 10,
        namespace: Optional[str] = None,
    ) -> WorkingMemory: ...

    async def ping(self) -> None: ...


class EpisodicRepository(Protocol):
    """Sync SQL repository for L1 episodic memories."""

    def add(self, memory: EpisodicMemory) -> Optional[int]: ...

    def get(self, memory_id: int, identity: MemoryIdentity) -> EpisodicMemory | None: ...

    def save(self, memory: EpisodicMemory) -> None: ...

    def get_by_vector_ids(
        self,
        agent_id: str,
        vector_ids: list[str],
        identity: Optional[MemoryIdentity] = None,
        *,
        for_update: bool = False,
    ) -> list[EpisodicMemory]: ...

    def find_for_distill(
        self,
        agent_id: str,
        batch_size: int,
        force: bool,
        min_importance: float,
        *,
        tenant_id: Optional[str] = None,
        user_id: Optional[str] = None,
        namespace: Optional[str] = None,
    ) -> list[EpisodicMemory]: ...

    def previous_sources(self, source: "DistillSource", limit: int) -> list["DistillSource"]: ...

    def list_expired(
        self,
        agent_id: str,
        tenant_id: Optional[str],
        user_id: Optional[str],
        namespace: Optional[str],
        cutoff: datetime,
    ) -> list[EpisodicMemory]: ...

    def list_archive_identities(
        self, cutoff: datetime
    ) -> list[tuple[Optional[str], Optional[str], str, Optional[str]]]: ...

    def has_pending_for_distill(
        self,
        agent_id: str,
        force: bool,
        min_importance: float,
        *,
        tenant_id: Optional[str] = None,
        user_id: Optional[str] = None,
        namespace: Optional[str] = None,
    ) -> bool: ...

    def count_pending_distill(self) -> int: ...

    def count_pending_archive(self, cutoff: datetime) -> int: ...

    def list_agents_with_pending_distill(self) -> list[str]: ...

    def list_pending_distill_identities(
        self,
    ) -> list[tuple[Optional[str], Optional[str], str, Optional[str]]]: ...

class KnowledgeRepository(Protocol):
    """Sync SQL repository for L2 knowledge entities."""

    def read_profiles(
        self, identity: MemoryIdentity, limit: int, after: ProfileReadPosition | None
    ) -> list[Profile]: ...

    def read_summaries(
        self, identity: MemoryIdentity, limit: int, before: SummaryReadPosition | None
    ) -> list[Summary]: ...

    def source_created_at(
        self, identity: MemoryIdentity, source_ids: list[int]
    ) -> datetime | None: ...

    def list_active_profiles(self, identity: MemoryIdentity) -> list[Profile]: ...

    def list_active_facts(self, identity: MemoryIdentity) -> list[Fact]: ...

    def list_summaries(self, identity: MemoryIdentity) -> list[Summary]: ...

    def list_profiles_for_query(
        self, identity: MemoryIdentity, limit: int
    ) -> list[Profile]: ...

    def list_facts_for_query(
        self, identity: MemoryIdentity, limit: int
    ) -> list[Fact]: ...

    def list_events_for_query(
        self, identity: MemoryIdentity, limit: int
    ) -> list[Event]: ...

    def list_summaries_for_query(
        self, identity: MemoryIdentity, limit: int
    ) -> list[Summary]: ...

    def get_vector_record(
        self, identity: MemoryIdentity, record_type: str, record_id: int, *, for_update: bool = False
    ) -> Profile | Fact | Event | Summary | None: ...

    def get_active_profile(
        self, identity: MemoryIdentity, category: str, key: str, subject_key: str | None = None
    ) -> Optional[Profile]: ...

    def get_exact_fact(
        self,
        identity: MemoryIdentity,
        subject: str,
        predicate: str,
        object: str,
    ) -> Optional[Fact]: ...

    def get_conflicting_facts(
        self, identity: MemoryIdentity, subject: str, predicate: str, subject_key: str | None = None
    ) -> list[Fact]: ...

    def lock_fact_scope(
        self, identity: MemoryIdentity, subject: str, predicate: str
    ) -> None: ...

    def save_profile(self, profile: Profile) -> Profile: ...

    def save_fact(self, fact: Fact) -> Fact: ...

    def add_event(self, event: Event) -> Event: ...

    def save_evidence(self, identity: MemoryIdentity, record_type: str, record_id: int,
                      refs: list[dict[str, Any]], pipeline_version: str, context_fingerprint: str) -> None: ...

    def add_conflict(self, conflict: ConflictLog) -> ConflictLog: ...

    def save_summary(self, summary: Summary) -> Summary: ...

    def count_active_profiles(self) -> int: ...

    def count_active_facts(self) -> int: ...

    def count_summaries(self) -> int: ...

    def count_conflicts(self) -> int: ...

    def count_stale_profiles(self, cutoff: datetime) -> int: ...

    def count_stale_facts(self, cutoff: datetime) -> int: ...

    def count_stale_summaries(self, cutoff: datetime) -> int: ...

class ArchiveRepository(Protocol):
    """Sync SQL repository for L3 archive metadata."""

    def add(self, batch: ArchiveBatch) -> ArchiveBatch: ...

    def list(
        self,
        agent_id: Optional[str] = None,
        identity: Optional[MemoryIdentity] = None,
    ) -> list[ArchiveBatch]: ...


class RedistillProgressRepository(Protocol):
    """Sync SQL repository for re-distillation progress."""

    def exists(self, content_hash: str, model: str, pipeline_version: str = "legacy", context_fingerprint: str = "legacy") -> bool: ...

    def add(
        self,
        content_hash: str,
        model: str,
        l3_path: Optional[str],
        l3_line: Optional[int],
        pipeline_version: str = "legacy", context_fingerprint: str = "legacy",
    ) -> bool: ...


class VectorStorePort(Protocol):
    """Async vector store adapter."""

    async def upsert(self, collection_name: str, points: list[dict[str, Any]]) -> bool: ...

    async def upsert_episodic(
        self, collection_name: str, memory: EpisodicMemory, vector: list[float]
    ) -> bool: ...

    async def upsert_summary(
        self, collection_name: str, summary: Summary, vector: list[float]
    ) -> bool: ...

    async def upsert_l2_knowledge(
        self, collection_name: str, record_type: str, record: Profile | Fact | Event | Summary, vector: list[float]
    ) -> bool: ...

    async def search(
        self,
        collection_name: str,
        query_vector: list[float],
        top_k: int = 5,
        filter_agent_id: Optional[str] = None,
        filters: Optional[dict[str, str | None]] = None,
        offset: int = 0,
        memory_type: str | None = None,
    ) -> list[dict[str, Any]]: ...

    async def get_collections(self) -> list[str]: ...

    async def delete_points(self, collection_name: str, point_ids: list[str]) -> bool: ...


class EmbeddingPort(Protocol):
    """Async embedding provider."""

    async def embed(self, texts: list[str]) -> list[list[float]]: ...


class LLMPort(Protocol):
    """Async LLM provider."""

    async def chat(
        self,
        messages: list[dict[str, str]],
        model: Optional[str] = None,
        temperature: float = 0.7,
        json_mode: bool = False,
    ) -> str: ...


class SchedulerPort(Protocol):
    """Sync scheduler adapter for background jobs."""

    def start(self) -> None: ...

    def shutdown(self) -> None: ...

    def add_archive_job(self, func: Any, hour: int = 3, minute: int = 0) -> None: ...

    def is_running(self) -> bool: ...

    def has_archive_job(self) -> bool: ...


class Clock(Protocol):
    """Time source for deterministic domain behavior."""

    def now(self) -> datetime: ...


class SessionFactory(Protocol):
    """Factory for request-independent database sessions."""

    def create(self) -> ContextManager[Any]: ...


class UnitOfWork(Protocol):
    """Single transaction boundary shared by repositories bound to one session."""

    def commit(self) -> None: ...

    def rollback(self) -> None: ...

    def begin_nested(self) -> ContextManager[None]: ...


class HealthCheckPort(Protocol):
    """Database health check adapter."""

    def healthcheck(self) -> None: ...


class OutboxRepository(Protocol):
    """Sync SQL repository for transactional outbox events."""

    def add(self, event: OutboxEvent) -> OutboxEvent: ...

    def exists_active(
        self,
        event_type: str,
        aggregate_id: str,
        *,
        tenant_id: Optional[str] = None,
        user_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        namespace: Optional[str] = None,
    ) -> bool: ...

    def claim_ready(
        self,
        owner: str,
        limit: int,
        now: datetime,
        lease_seconds: int,
        max_attempts: int,
    ) -> list[OutboxEvent]: ...

    def count_recent_dead(self, cutoff: datetime) -> int: ...

    def renew(
        self,
        event_id: int,
        owner: str,
        now: datetime,
        lease_seconds: int,
    ) -> bool: ...

    def mark_done(self, event_id: int, owner: str) -> bool: ...

    def request_rerun(self, event_id: int, owner: str) -> bool: ...

    def mark_failed(
        self,
        event_id: int,
        owner: str,
        error: str,
        available_at: datetime,
        max_attempts: int,
    ) -> bool: ...


class LexicalSearchPort(Protocol):
    """Scoped candidates hydrated from authoritative records."""

    def search(self, identity: MemoryIdentity, query: str, corpus: str, limit: int, *, discount_entities: bool = False) -> tuple[list[tuple[Document, float]], list[tuple[Document, float]]]: ...

    def vectors(self, identity: MemoryIdentity, vector_ids: list[str], kind: str) -> dict[str, Document]: ...

    def l2_vectors(self, identity: MemoryIdentity, refs: list[tuple[str, int]]) -> dict[tuple[str, int], Document]: ...
