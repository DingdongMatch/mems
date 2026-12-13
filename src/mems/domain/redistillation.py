"""Durable records of explicitly requested re-distillation runs."""

from datetime import datetime
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field

from mems.domain.identity import MemoryIdentity, MemoryNamespace


class RedistillationRun(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid4()))
    tenant_id: str
    user_id: str
    agent_id: str
    namespace: str
    model: str
    status: Literal["running", "completed", "partially_failed", "failed"] = "running"
    created_at: datetime
    completed_at: datetime | None = None
    parameters: dict[str, Any] = Field(default_factory=dict)
    result: dict[str, Any] | None = None
    error_code: Literal["llm_unavailable", "run_failed"] | None = None

    @property
    def identity(self) -> MemoryIdentity:
        return MemoryIdentity(
            tenant_id=self.tenant_id, user_id=self.user_id, agent_id=self.agent_id,
            memory_namespace=MemoryNamespace.from_key(self.namespace),
        )
