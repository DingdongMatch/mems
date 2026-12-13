"""L2 knowledge entities and distillation extraction DTOs.

L2 知识实体与蒸馏提取结构。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import json
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field

from mems.domain.identity import MemoryIdentity, MemoryNamespace


@dataclass(frozen=True)
class ProfileReadPosition:
    category: str
    key: str
    id: int


@dataclass(frozen=True)
class SummaryReadPosition:
    created_at: datetime
    id: int


class Profile(BaseModel):
    """Stable user-profile assertion entity."""

    model_config = ConfigDict(extra="forbid")

    id: Optional[int] = None
    tenant_id: Optional[str] = None
    user_id: Optional[str] = None
    agent_id: str
    namespace: Optional[str] = None
    subject_kind: str = "legacy_unknown"
    subject: Optional[str] = None
    subject_key: Optional[str] = None
    category: str
    key: str
    value: str
    confidence: float = 1.0
    status: str = "active"
    source_l1_ids: list[int] = Field(default_factory=list)
    supersedes_id: Optional[int] = None
    version: int = 1
    first_seen_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    last_verified_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    @property
    def identity(self) -> MemoryIdentity:
        return MemoryIdentity(
            tenant_id=self.tenant_id,
            user_id=self.user_id,
            agent_id=self.agent_id,
            memory_namespace=(MemoryNamespace.from_key(self.namespace) if self.namespace else None),
        )


class Fact(BaseModel):
    """Durable fact/entity-relation entity."""

    model_config = ConfigDict(extra="forbid")

    id: Optional[int] = None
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
    source_l1_ids: list[int] = Field(default_factory=list)
    supersedes_id: Optional[int] = None
    version: int = 1
    first_seen_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    last_verified_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    @property
    def identity(self) -> MemoryIdentity:
        return MemoryIdentity(
            tenant_id=self.tenant_id,
            user_id=self.user_id,
            agent_id=self.agent_id,
            memory_namespace=(MemoryNamespace.from_key(self.namespace) if self.namespace else None),
        )


class Event(BaseModel):
    """Important extracted event entity."""

    model_config = ConfigDict(extra="forbid")

    id: Optional[int] = None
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
    importance_score: int = 5
    source_l1_ids: list[int] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    semantic_hash: Optional[str] = None

    def compute_semantic_hash(self) -> str:
        """Hash the canonical identity and normalized event semantics."""
        payload = {
            "tenant_id": self.tenant_id,
            "user_id": self.user_id,
            "agent_id": self.agent_id,
            "namespace": self.namespace,
            "subject": self.subject_key or " ".join(self.subject.split()),
            "action": " ".join(self.action.split()),
            "object": " ".join(self.object.split()),
            "time_hint": (" ".join(self.time_hint.split()) if self.time_hint is not None else None),
        }
        if self.subject_key is not None:
            payload["subject_kind"] = self.subject_kind
        canonical = json.dumps(
            payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class Summary(BaseModel):
    """Rolling long-term summary entity."""

    model_config = ConfigDict(extra="forbid")

    id: Optional[int] = None
    tenant_id: Optional[str] = None
    user_id: Optional[str] = None
    agent_id: str
    namespace: Optional[str] = None
    summary_type: str = "long_term"
    content: str
    vector_id: Optional[str] = None
    vector_status: str = "pending"
    last_sync_error: Optional[str] = None
    last_sync_at: Optional[datetime] = None
    source_l1_ids: list[int] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    last_verified_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    @property
    def identity(self) -> MemoryIdentity:
        return MemoryIdentity(
            tenant_id=self.tenant_id,
            user_id=self.user_id,
            agent_id=self.agent_id,
            memory_namespace=(MemoryNamespace.from_key(self.namespace) if self.namespace else None),
        )


class ConflictLog(BaseModel):
    """Reconciliation conflict audit entity."""

    model_config = ConfigDict(extra="forbid")

    id: Optional[int] = None
    tenant_id: Optional[str] = None
    user_id: Optional[str] = None
    agent_id: str
    namespace: Optional[str] = None
    memory_type: str
    old_value: str
    new_value: str
    resolution: str
    reason: str = ""
    source_l1_ids: list[int] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class DistillDiscardedItem(BaseModel):
    text: str
    reason: str


class DistillProfileUpdate(BaseModel):
    subject_kind: str = "legacy_unknown"
    subject: Optional[str] = None
    subject_key: Optional[str] = None
    source_ids: list[int] = Field(default_factory=list)
    evidence_refs: list[dict[str, Any]] = Field(default_factory=list)
    category: str
    key: str
    value: str
    confidence: float = 0.8
    evidence: str = ""


class DistillFactItem(BaseModel):
    subject_kind: str = "legacy_unknown"
    subject_key: Optional[str] = None
    source_ids: list[int] = Field(default_factory=list)
    evidence_refs: list[dict[str, Any]] = Field(default_factory=list)
    subject: str
    relation: str
    object: str
    fact_type: str = "general"
    confidence: float = 0.8
    evidence: str = ""


class DistillEventItem(BaseModel):
    subject_kind: str = "legacy_unknown"
    subject_key: Optional[str] = None
    source_ids: list[int] = Field(default_factory=list)
    evidence_refs: list[dict[str, Any]] = Field(default_factory=list)
    subject: str
    action: str
    object: str
    time_hint: Optional[str] = None
    importance: int = 5
    evidence: str = ""


class DistillConflictCandidate(BaseModel):
    memory_type: str
    old: str
    new: str
    reason: str = ""


class DistillExtractionResult(BaseModel):
    summary_claims: list[dict[str, Any]] = Field(default_factory=list)
    discarded: List[DistillDiscardedItem] = Field(default_factory=list)
    profile_updates: List[DistillProfileUpdate] = Field(default_factory=list)
    facts: List[DistillFactItem] = Field(default_factory=list)
    events: List[DistillEventItem] = Field(default_factory=list)
    conflict_candidates: List[DistillConflictCandidate] = Field(default_factory=list)
    long_term_summary: str = ""


@dataclass
class DistillSource:
    """A distillation input record independent of its storage layer."""

    tenant_id: Optional[str]
    user_id: Optional[str]
    agent_id: str
    session_id: Optional[str]
    namespace: Optional[str]
    content: str
    source_id: int
    created_at: datetime
    importance_score: float = 0.5
    l3_path: Optional[str] = None
    l3_line: Optional[int] = None
    messages: list[dict[str, str]] = field(default_factory=list)

    @property
    def identity(self) -> MemoryIdentity:
        return MemoryIdentity(
            tenant_id=self.tenant_id,
            user_id=self.user_id,
            agent_id=self.agent_id,
            session_id=self.session_id,
            memory_namespace=(MemoryNamespace.from_key(self.namespace) if self.namespace else None),
        )

    @classmethod
    def from_episodic(cls, memory: Any) -> "DistillSource":
        """Build a source record from an L1 episodic aggregate."""
        return cls(
            tenant_id=memory.tenant_id,
            user_id=memory.user_id,
            agent_id=memory.agent_id,
            session_id=memory.session_id,
            namespace=memory.namespace,
            content=memory.content,
            source_id=memory.id or 0,
            created_at=memory.created_at,
            importance_score=memory.importance_score,
            messages=memory.messages,
        )

    @classmethod
    def from_archive_record(
        cls, record: Dict[str, Any], path: str, line_no: int
    ) -> "DistillSource":
        """Build a source record from one L3 JSONL archive entry."""
        raw_created = record.get("created_at")
        created_at = datetime.fromisoformat(raw_created) if isinstance(raw_created, str) else raw_created
        if not isinstance(created_at, datetime) or created_at.tzinfo is None:
            raise ValueError("Archive source requires a trusted timezone-aware source timestamp")
        if record.get("id") is None or int(record["id"]) <= 0:
            raise ValueError("Archive source requires a positive original L1 ID")
        session_id = record.get("session_id")
        if session_id is not None and (not isinstance(session_id, str) or not session_id.strip()):
            raise ValueError("Archive session ID must be a nonempty string or null")
        messages = record.get("messages")
        if not isinstance(messages, list) or not all(
            isinstance(message, dict)
            and isinstance(message.get("role"), str)
            and isinstance(message.get("content"), str)
            for message in messages
        ):
            messages = []
        return cls(
            tenant_id=record.get("tenant_id"),
            user_id=record.get("user_id"),
            agent_id=record.get("agent_id", ""),
            session_id=session_id,
            namespace=record.get("namespace"),
            content=record.get("content", ""),
            source_id=int(record["id"]) if record.get("id") is not None else 0,
            created_at=created_at,
            importance_score=float(record.get("importance_score", 0.5)),
            l3_path=path,
            l3_line=line_no,
            messages=messages,
        )
