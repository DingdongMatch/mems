"""Build Qdrant payloads for vector replicas.

向量副本的 payload 构造放在基础设施层，避免领域聚合产出特定存储的数据形状。
"""

from __future__ import annotations

from uuid import UUID, uuid5
from typing import Any

from mems.domain.services.knowledge_vectors import l2_record_key
from mems.domain.memory import EpisodicMemory


def episodic_payload(memory: EpisodicMemory) -> dict[str, Any]:
    """Build the Qdrant payload for one L1 episodic vector replica."""
    return {
        "l1_id": memory.id,
        "vector_id": memory.vector_id,
        "memory_type": "l1_episodic",
        "tenant_id": memory.tenant_id,
        "user_id": memory.user_id,
        "agent_id": memory.agent_id,
        "session_id": memory.session_id,
        "namespace": memory.namespace,
        "content": memory.content,
    }


# A fixed namespace makes point ids stable across retries and backfills without
# adding vector columns to the L2 tables.
L2_VECTOR_NAMESPACE = UUID("8c1e6b1f-3d5a-4a1b-9dc5-6c2d4c7f2a11")


def l2_point_id(record_type: str, record_id: int) -> str:
    """Stable UUID accepted by Qdrant for one L2 knowledge record."""
    return str(uuid5(L2_VECTOR_NAMESPACE, l2_record_key(record_type, record_id)))


def l2_payload(
    *,
    record_type: str,
    record_id: int,
    tenant_id: str | None,
    user_id: str | None,
    agent_id: str,
    namespace: str | None,
    content: str,
    source_l1_ids: list[int] | None = None,
    vector_id: str | None = None,
) -> dict[str, Any]:
    """Build a uniform payload for every active L2 knowledge type."""
    return {
        "memory_type": f"l2_{record_type}",
        "record_type": record_type,
        "record_id": int(record_id),
        "record_key": l2_record_key(record_type, record_id),
        "vector_id": vector_id or l2_point_id(record_type, record_id),
        "tenant_id": tenant_id,
        "user_id": user_id,
        "agent_id": agent_id,
        "namespace": namespace,
        "content": content,
        "source_l1_ids": list(source_l1_ids or []),
    }


def summary_payload(
    *,
    tenant_id: str | None,
    user_id: str | None,
    agent_id: str,
    namespace: str | None,
    vector_id: str,
    content: str,
    record_id: int | None = None,
    source_l1_ids: list[int] | None = None,
) -> dict[str, Any]:
    """Build the Qdrant payload for one L2 summary vector replica."""
    payload: dict[str, Any] = {
        "tenant_id": tenant_id,
        "user_id": user_id,
        "agent_id": agent_id,
        "namespace": namespace,
        "memory_type": "l2_summary",
        "vector_id": vector_id,
        "content": content,
    }
    if record_id is not None:
        payload.update(
            {
                "record_type": "summary",
                "record_id": int(record_id),
                "record_key": l2_record_key("summary", record_id),
                "source_l1_ids": list(source_l1_ids or []),
            }
        )
    return payload
