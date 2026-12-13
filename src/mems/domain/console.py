"""Read-only response contracts for the Mems operations console."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


@dataclass(frozen=True)
class ConsoleScope:
    """Global observation or an exact tenant selected within the access boundary."""

    tenant_id: str | None
    user_id: str | None = None
    agent_id: str | None = None
    namespace_segments: tuple[str, ...] = ()
    all_tenants: bool = False


@dataclass(frozen=True)
class ConsolePrincipal:
    organization_id: str | None
    subject: str = "internal-operator"
    all_tenants: bool = False


class ConsoleEnvelope(BaseModel):
    generated_at: datetime
    status: str = "healthy"
    organization_id: str | None = None
    all_tenants: bool = False
    checks: dict[str, Any] = Field(default_factory=dict)


class ConsolePage(ConsoleEnvelope):
    next_cursor: str | None = None
    has_more: bool = False


class ConsoleAgentItem(BaseModel):
    organization_id: str | None = None
    tenant_id: str | None = None
    user_id: str | None = None
    agent_id: str
    key: str
    sort_key: list[str] = Field(default_factory=list, exclude=True)
    namespace_segments: list[str] = Field(default_factory=list)
    l1_count: int = 0
    profile_count: int = 0
    fact_count: int = 0
    event_count: int = 0
    summary_count: int = 0
    l2_count: int = 0
    source_count: int = 0
    source_l1_ids: list[int] = Field(default_factory=list)
    summary: str | None = None
    version: int | None = None
    last_activity_at: datetime | None = None
    updated_at: datetime | None = None


class ConsoleAgentsResponse(ConsolePage):
    items: list[ConsoleAgentItem] = Field(default_factory=list)


class ConsoleKnowledgeItem(BaseModel):
    subject_kind: str | None = None
    subject: str | None = None
    id: int
    kind: Literal["profile", "summary"]
    summary: str
    source_l1_ids: list[int] = Field(default_factory=list)
    first_seen_at: datetime | None = None
    last_verified_at: datetime | None = None
    version: int | None = None
    tenant_id: str | None = None
    user_id: str | None = None
    agent_id: str
    namespace_segments: list[str] = Field(default_factory=list)


class ConsoleKnowledgeResponse(ConsolePage):
    items: list[ConsoleKnowledgeItem] = Field(default_factory=list)


class ConsoleOutboxItem(BaseModel):
    id: int
    event_type: str
    aggregate_id: str
    tenant_id: str | None = None
    user_id: str | None = None
    agent_id: str | None = None
    namespace_segments: list[str] = Field(default_factory=list)
    status: str
    attempts: int
    available_at: datetime
    created_at: datetime
    dead: bool
    dead_at: datetime | None = None
    owner_present: bool = False
    last_error_category: str | None = None


class ConsoleOutboxResponse(ConsolePage):
    items: list[ConsoleOutboxItem] = Field(default_factory=list)


class ConsoleOutboxDetail(ConsoleOutboxItem):
    lease_until: datetime | None = None


class ConsoleArchiveItem(BaseModel):
    id: int
    tenant_id: str | None = None
    user_id: str | None = None
    agent_id: str
    namespace_segments: list[str] = Field(default_factory=list)
    time_period: str
    record_count: int = 0
    archived_at: datetime
    status: str = "completed"
    source_pointer_complete: bool | None = None


class ConsoleArchivesResponse(ConsolePage):
    items: list[ConsoleArchiveItem] = Field(default_factory=list)


class ConsolePipelineLayer(BaseModel):
    layer: str
    title: str
    technology: str
    count: str
    total: int | None = None
    pending: int | None = None
    failed: int | None = None
    description: str
    state: str
    state_value: str
    color: Literal["accent", "blue", "purple", "green"]


class ConsoleTraceRecord(BaseModel):
    id: str
    agent: str
    tenant_id: str | None = None
    user_id: str | None = None
    namespace_segments: list[str] = Field(default_factory=list)
    step: str
    status: str
    steps: list[str] = Field(default_factory=list)


class ConsolePipelineResponse(ConsoleEnvelope):
    layers: list[ConsolePipelineLayer] = Field(default_factory=list)
    traces: list[ConsoleTraceRecord] = Field(default_factory=list)
    outbox_by_type_status: dict[str, dict[str, int]] = Field(default_factory=dict)
    oldest_pending_at: datetime | None = None
    l0_available: bool | None = None
    memory_counts: dict[str, int | None] = Field(default_factory=dict)


class ConsoleOverviewResponse(ConsoleEnvelope):
    window: str
    memory_counts: dict[str, int | None] = Field(default_factory=dict)
    outbox_counts: dict[str, dict[str, int]] = Field(default_factory=dict)
    knowledge_counts: dict[str, int | None] = Field(default_factory=dict)
    agents: list[ConsoleAgentItem] = Field(default_factory=list)
    layers: list[ConsolePipelineLayer] = Field(default_factory=list)
    traces: list[ConsoleTraceRecord] = Field(default_factory=list)


class ConsoleServiceItem(BaseModel):
    name: str
    status: str
    value: str
    note: str
    checked_at: datetime


class ConsoleServicesResponse(ConsoleEnvelope):
    services: list[ConsoleServiceItem] = Field(default_factory=list)
    configuration: dict[str, str | int | bool | None] = Field(default_factory=dict)
