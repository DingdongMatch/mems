"""Application commands and read/result models.

应用命令与结果模型。
"""

from __future__ import annotations

from datetime import datetime
from typing import Dict, Generic, List, Literal, Optional, TypeVar

from pydantic import BaseModel, ConfigDict, Field

from mems.domain.services.ranking import ScoredMemory


class KnowledgePageOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    limit: int = Field(default=100, ge=1, le=100)
    cursor: str | None = Field(default=None, min_length=1, max_length=4096)


class SummaryPageOptions(KnowledgePageOptions):
    limit: int = Field(default=10, ge=1, le=100)


class ReadKnowledgeCommand(BaseModel):
    tenant_id: str | None = None
    user_id: str
    agent_id: str
    namespace: list[str] = Field(default_factory=list)
    include: list[Literal["profiles", "summaries"]] = Field(
        default=["profiles", "summaries"]
    )
    profiles: KnowledgePageOptions = Field(default_factory=KnowledgePageOptions)
    summaries: SummaryPageOptions = Field(default_factory=SummaryPageOptions)


class KnowledgeProfileItem(BaseModel):
    subject_kind: str = "legacy_unknown"
    subject: str | None = None
    id: int
    category: str
    key: str
    value: str
    confidence: float
    version: int
    first_seen_at: datetime
    last_verified_at: datetime
    source_l1_ids: list[int]


class KnowledgeSummaryItem(BaseModel):
    id: int
    summary_type: str
    content: str
    created_at: datetime
    last_verified_at: datetime
    source_l1_ids: list[int]


_KnowledgeItem = TypeVar("_KnowledgeItem")


class KnowledgePage(BaseModel, Generic[_KnowledgeItem]):
    items: list[_KnowledgeItem]
    has_more: bool = False
    next_cursor: str | None = None


class MemsKnowledgeReadResponse(BaseModel):
    tenant_id: str | None
    user_id: str
    agent_id: str
    namespace: list[str]
    profiles: KnowledgePage[KnowledgeProfileItem] | None = None
    summaries: KnowledgePage[KnowledgeSummaryItem] | None = None


class WriteMemoryCommand(BaseModel):
    tenant_id: Optional[str] = None
    user_id: Optional[str] = None
    agent_id: str
    session_id: Optional[str] = None
    namespace: List[str] = Field(default_factory=list)
    content: Optional[str] = None
    messages: List[Dict[str, str]] = Field(default_factory=list)
    ttl_seconds: int = 1800
    importance_score: float = 0.5


class WriteMemoryResult(BaseModel):
    success: bool
    tenant_id: Optional[str] = None
    user_id: Optional[str] = None
    agent_id: str
    session_id: Optional[str] = None
    namespace: List[str] = Field(default_factory=list)
    importance_score: float = 0.5
    content: str
    messages: List[Dict[str, str]] = Field(default_factory=list)
    appended_count: int = 0
    persisted_to_l1: bool = False
    hot_cache_written: bool = False
    l1_id: Optional[int] = None
    message: str


class SearchMemoryCommand(BaseModel):
    tenant_id: Optional[str] = None
    user_id: Optional[str] = None
    agent_id: str
    namespace: List[str] = Field(default_factory=list)
    query: str
    top_k: int = Field(default=5, ge=1, le=100)
    max_context_chars: int | None = Field(default=None, gt=0)


class SearchResult(BaseModel):
    query: str
    items: List[ScoredMemory] = Field(default_factory=list)
    total: int = 0


class RedistillCommand(BaseModel):
    agent_id: Optional[str] = None
    start_date: Optional[datetime] = None
    end_date: Optional[datetime] = None
    min_importance: float = 0.0
    batch_size: Optional[int] = None


class HealthCheckItem(BaseModel):
    status: str
    detail: Optional[str] = None


class MonitorPipelineStatus(BaseModel):
    pending_distill: Optional[int] = None
    pending_archive: Optional[int] = None
    recent_failures: Optional[int] = None
    l0_pipeline_enabled: bool = False
    profile_items: Optional[int] = None
    fact_items: Optional[int] = None
    summary_items: Optional[int] = None
    conflict_count: Optional[int] = None
    stale_profile_items: Optional[int] = None
    stale_fact_items: Optional[int] = None
    stale_summary_items: Optional[int] = None


class MonitorStatusResponse(BaseModel):
    status: str
    version: str
    timestamp: datetime
    checks: Dict[str, HealthCheckItem]
    pipeline: MonitorPipelineStatus


class DistillResponse(BaseModel):
    success: bool
    distilled_count: int
    l2_created: int
    l2_updated: int
    message: str


class ArchiveResponse(BaseModel):
    success: bool
    archived_count: int
    file_path: str
    message: str


class RedistillResponse(BaseModel):
    success: bool
    attempted: int = Field(default=0, description="Eligible sources attempted, including failures")
    failed: int = Field(default=0, description="Source processing failures; no progress is saved")
    processed: int
    created: int
    updated: int
    skipped: int
    message: str


class SearchResultItem(BaseModel):
    source: str
    content: str
    score: float
    created_at: Optional[datetime] = None
    source_l1_ids: List[int] = Field(default_factory=list)
    session_id: Optional[str] = None
    tenant_id: Optional[str] = None
    user_id: Optional[str] = None


class MemsSearchResponse(BaseModel):
    query: str
    results: List[SearchResultItem]
    total: int


class MemsWriteResponse(BaseModel):
    id: int
    success: bool
    tenant_id: Optional[str] = None
    user_id: Optional[str] = None
    agent_id: str
    session_id: Optional[str] = None
    namespace: List[str] = Field(default_factory=list)
    importance_score: float = 0.5
    content: str
    messages: List[Dict[str, str]] = Field(default_factory=list)
    appended_count: int = 0
    persisted_to_l1: bool = False
    hot_cache_written: bool = False
    l1_id: Optional[int] = None
    message: str


class MemoryResponse(BaseModel):
    id: int
    tenant_id: str | None
    user_id: str | None
    agent_id: str
    session_id: str | None
    namespace: list[str]
    content: str
    messages: list[dict[str, str]]
    importance_score: float
    created_at: datetime
    is_archived: bool


class RedistillationRunResponse(RedistillResponse):
    id: str
    status: Literal["running", "completed", "partially_failed", "failed"]
    tenant_id: str
    user_id: str
    agent_id: str
    namespace: list[str]
    model: str
    created_at: datetime
    completed_at: datetime | None
    error_code: Literal["llm_unavailable", "run_failed"] | None = None
