"""SQLModel persistence models for the Mems memory layers.

PostgreSQL-first schema: JSON columns use JSONB, and hot query paths are
covered by composite / partial indexes instead of per-column indexes.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import ARRAY, Column, DateTime, Index, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field, SQLModel


class MemsRedistillationRun(SQLModel, table=True):
    __tablename__ = "mems_redistillation_run"

    id: str = Field(primary_key=True)
    tenant_id: str
    user_id: str
    agent_id: str
    namespace: str
    model: str
    status: str = "running"
    created_at: datetime = Field(sa_column=Column(DateTime(timezone=True), nullable=False))
    completed_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True), nullable=True)
    )
    parameters: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSONB, nullable=False))
    result: dict[str, Any] | None = Field(default=None, sa_column=Column(JSONB, nullable=True))
    error_code: str | None = None


class MemsL1Episodic(SQLModel, table=True):
    """Store raw episodic memory records persisted from live sessions."""

    __tablename__ = "mems_l1_episodic"
    __table_args__ = (
        Index(
            "ix_l1_distill",
            "agent_id",
            "is_distilled",
            text("importance_score DESC"),
            text("created_at ASC"),
            postgresql_where=text("is_distilled = false"),
        ),
        Index("ix_l1_agent_created", "agent_id", "created_at"),
        Index(
            "ix_l1_expired",
            "agent_id",
            "is_archived",
            "created_at",
            postgresql_where=text("is_archived = false"),
        ),
        Index(
            "ix_l1_pending_distill",
            "agent_id",
            postgresql_where=text("is_distilled = false AND is_archived = false"),
        ),
        Index(
            "ix_l1_pending_archive",
            "created_at",
            postgresql_where=text("is_archived = false"),
        ),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    tenant_id: Optional[str] = None
    user_id: Optional[str] = None
    agent_id: str
    session_id: Optional[str] = None
    namespace: Optional[str] = None
    content: str
    version: int = 1
    vector_id: str = Field(unique=True)
    importance_score: float = 0.0
    is_distilled: bool = False
    is_archived: bool = False
    vector_status: str = "pending"
    archive_status: str = "pending"
    last_sync_error: Optional[str] = None
    last_sync_at: Optional[datetime] = Field(
        default=None, sa_column=Column(DateTime(timezone=True), nullable=True)
    )
    messages_json: List[Dict[str, str]] = Field(
        default_factory=list, sa_column=Column(JSONB)
    )
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )


class MemsL2Profile(SQLModel, table=True):
    """Store stable profile assertions such as preferences and habits."""

    __tablename__ = "mems_l2_profile"
    __table_args__ = (
        Index(
            "ix_l2_profile_lookup",
            "tenant_id",
            "user_id",
            "agent_id",
            "namespace",
            "subject_key",
            "category",
            "key",
            "status",
        ),
        Index(
            "ix_l2_profile_recall",
            "agent_id",
            "status",
            text("last_verified_at DESC"),
        ),
        Index(
            "ix_l2_profile_stale",
            "last_verified_at",
            postgresql_where=text("status = 'active'"),
        ),
        Index(
            "uq_l2_profile_active_key",
            "tenant_id",
            "user_id",
            "agent_id",
            "namespace",
            "subject_key",
            "category",
            "key",
            unique=True,
            postgresql_nulls_not_distinct=True,
            postgresql_where=text("status = 'active'"),
        ),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    tenant_id: Optional[str] = None
    user_id: Optional[str] = None
    agent_id: str
    namespace: Optional[str] = None
    subject_kind: str = "legacy_unknown"
    subject_key: Optional[str] = None
    subject: Optional[str] = None
    category: str
    key: str
    value: str
    confidence: float = 1.0
    status: str = "active"
    source_l1_ids: List[int] = Field(default_factory=list, sa_column=Column(JSONB))
    supersedes_id: Optional[int] = None
    version: int = 1
    first_seen_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
    last_verified_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )


class MemsL2Fact(SQLModel, table=True):
    """Store durable facts and entity relations in the L2 layer."""

    __tablename__ = "mems_l2_fact"
    __table_args__ = (
        Index(
            "ix_l2_fact_lookup",
            "tenant_id",
            "user_id",
            "agent_id",
            "namespace",
            "subject",
            "predicate",
            "object",
            "status",
        ),
        Index(
            "ix_l2_fact_conflict",
            "tenant_id",
            "user_id",
            "agent_id",
            "namespace",
            "subject",
            "predicate",
            "status",
        ),
        Index(
            "ix_l2_fact_recall",
            "agent_id",
            "status",
            text("last_verified_at DESC"),
        ),
        Index(
            "ix_l2_fact_stale",
            "last_verified_at",
            postgresql_where=text("status = 'active'"),
        ),
        Index(
            "uq_l2_fact_active_exact",
            "tenant_id",
            "user_id",
            "agent_id",
            "namespace",
            "subject_kind",
            text("COALESCE(subject_key, subject)"),
            "predicate",
            "object",
            unique=True,
            postgresql_nulls_not_distinct=True,
            postgresql_where=text("status = 'active'"),
        ),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    tenant_id: Optional[str] = None
    user_id: Optional[str] = None
    agent_id: str
    namespace: Optional[str] = None
    subject_kind: str = "legacy_unknown"
    subject_key: Optional[str] = None
    subject: str
    predicate: str
    object: str
    fact_type: str = "general"
    confidence: float = 1.0
    status: str = "active"
    source_l1_ids: List[int] = Field(default_factory=list, sa_column=Column(JSONB))
    supersedes_id: Optional[int] = None
    version: int = 1
    first_seen_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
    last_verified_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )


class MemsL2Event(SQLModel, table=True):
    """Store important extracted events with time hints and sources."""

    __tablename__ = "mems_l2_event"
    __table_args__ = (
        Index("ix_l2_event_recall", "agent_id", text("created_at DESC")),
        Index(
            "uq_l2_event_semantic_identity",
            "tenant_id",
            "user_id",
            "agent_id",
            "namespace",
            "semantic_hash",
            unique=True,
            postgresql_nulls_not_distinct=True,
            postgresql_where=text("semantic_hash IS NOT NULL"),
        ),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    tenant_id: Optional[str] = None
    user_id: Optional[str] = None
    agent_id: str
    namespace: Optional[str] = None
    subject_kind: str = "legacy_unknown"
    subject_key: Optional[str] = None
    subject: str
    action: str
    object: str
    time_hint: Optional[str] = None
    semantic_hash: Optional[str] = None
    importance_score: int = 5
    source_l1_ids: List[int] = Field(default_factory=list, sa_column=Column(JSONB))
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )


class MemsL2Summary(SQLModel, table=True):
    """Store rolling long-term summaries distilled from L1 activity."""

    __tablename__ = "mems_l2_summary"
    __table_args__ = (
        Index("ix_l2_summary_identity", "tenant_id", "user_id", "agent_id", "namespace"),
        Index("ix_l2_summary_recall", "agent_id", text("last_verified_at DESC")),
        Index("ix_l2_summary_stale", "last_verified_at"),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    tenant_id: Optional[str] = None
    user_id: Optional[str] = None
    agent_id: str
    namespace: Optional[str] = None
    summary_type: str = "long_term"
    content: str
    vector_id: Optional[str] = Field(default=None, unique=True)
    vector_status: str = "pending"
    last_sync_error: Optional[str] = None
    last_sync_at: Optional[datetime] = Field(
        default=None, sa_column=Column(DateTime(timezone=True), nullable=True)
    )
    source_l1_ids: List[int] = Field(default_factory=list, sa_column=Column(JSONB))
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
    last_verified_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )


class MemsL2ConflictLog(SQLModel, table=True):
    """Store audit logs for profile and fact reconciliation conflicts."""

    __tablename__ = "mems_l2_conflict_log"

    id: Optional[int] = Field(default=None, primary_key=True)
    tenant_id: Optional[str] = None
    user_id: Optional[str] = None
    agent_id: str
    namespace: Optional[str] = None
    memory_type: str
    old_value: str
    new_value: str
    resolution: str
    reason: str = ""
    source_l1_ids: List[int] = Field(default_factory=list, sa_column=Column(JSONB))
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )


class MemsL3Archive(SQLModel, table=True):
    """Store archive batch metadata for long-term L3 retention."""

    __tablename__ = "mems_l3_archive"

    id: Optional[int] = Field(default=None, primary_key=True)
    tenant_id: Optional[str] = None
    user_id: Optional[str] = None
    agent_id: str = Field(index=True)
    namespace: Optional[str] = None
    time_period: str
    summary_text: str
    file_path: str
    record_count: int = 0
    archived_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )


class MemsRedistillProgress(SQLModel, table=True):
    """Track which archived records were re-distilled with which model."""

    __tablename__ = "mems_redistill_progress"
    __table_args__ = (
        UniqueConstraint("content_hash", "model", "pipeline_version", "context_fingerprint", name="uq_redistill_v2"),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    content_hash: str
    pipeline_version: str = "legacy"
    context_fingerprint: str = "legacy"
    model: str
    l3_path: Optional[str] = None
    l3_line: Optional[int] = None
    processed_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )


class MemsOutbox(SQLModel, table=True):
    """Store durable side-effect events for the transactional outbox."""

    __tablename__ = "mems_outbox"
    __table_args__ = (
        Index(
            "ix_outbox_claim",
            "status",
            "available_at",
            "id",
            postgresql_where=text("dead = false"),
        ),
        Index(
            "ix_outbox_recent_dead",
            "dead_at",
            postgresql_where=text("dead = true"),
        ),
        Index(
            "uq_outbox_active_identity",
            "event_type",
            "aggregate_id",
            "tenant_id",
            "user_id",
            "agent_id",
            "namespace",
            unique=True,
            postgresql_nulls_not_distinct=True,
            postgresql_where=text(
                "dead = false AND status IN ('pending', 'claimed')"
            ),
        ),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    event_type: str
    aggregate_id: str
    tenant_id: Optional[str] = None
    user_id: Optional[str] = None
    agent_id: Optional[str] = None
    namespace: Optional[str] = None
    payload: Dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSONB))
    status: str = "pending"
    attempts: int = 0
    owner: Optional[str] = None
    last_error: Optional[str] = None
    dead: bool = False
    dead_at: Optional[datetime] = Field(
        default=None, sa_column=Column(DateTime(timezone=True), nullable=True)
    )
    available_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )


class MemsLexicalDocument(SQLModel, table=True):
    """Rebuildable search projection; business tables remain authoritative."""

    __tablename__ = "mems_lexical_document"
    __table_args__ = (
        Index("ix_lexical_terms", "terms", postgresql_using="gin"),
        Index("ix_lexical_entities", "entity_terms", postgresql_using="gin"),
        Index("ix_lexical_partition", "tenant_id", "user_id", "agent_id", "namespace", "corpus", postgresql_include=["doc_length"]),
    )
    record_type: str = Field(primary_key=True)
    record_id: int = Field(primary_key=True)
    tenant_id: Optional[str] = None
    user_id: Optional[str] = None
    agent_id: str
    namespace: Optional[str] = None
    corpus: str
    terms: List[str] = Field(default_factory=list, sa_column=Column(ARRAY(Text), nullable=False))
    frequencies: Dict[str, int] = Field(default_factory=dict, sa_column=Column(JSONB, nullable=False))
    doc_length: int
    entities: List[str] = Field(default_factory=list, sa_column=Column(ARRAY(Text), nullable=False))
    entity_terms: List[str] = Field(default_factory=list, sa_column=Column(ARRAY(Text), nullable=False))
    tokenizer_version: str
    digest: str


class MemsLexicalState(SQLModel, table=True):
    __tablename__ = "mems_lexical_state"
    id: int = Field(default=1, primary_key=True)
    tokenizer_version: str
    status: str = "preparing"
    progress: Dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSONB, nullable=False))


class MemsDistillationSchema(SQLModel, table=True):
    __tablename__ = "mems_distillation_schema"
    id: int = Field(default=1, primary_key=True)
    version: int = 2


class MemsL2Evidence(SQLModel, table=True):
    """Internal evidence, committed atomically with the referenced L2 record."""
    __tablename__ = "mems_l2_evidence"
    __table_args__ = (UniqueConstraint(
        "record_type", "record_id", "source_id", "quote_hash", "pipeline_version",
        "context_fingerprint", name="uq_l2_evidence_v2"),)
    id: Optional[int] = Field(default=None, primary_key=True)
    tenant_id: Optional[str] = None
    user_id: Optional[str] = None
    agent_id: str
    namespace: str
    record_type: str
    record_id: int
    source_id: int
    quote: str
    quote_hash: str
    pipeline_version: str
    context_fingerprint: str
    l3_path: Optional[str] = None
    l3_line: Optional[int] = None
