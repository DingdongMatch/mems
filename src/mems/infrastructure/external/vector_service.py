"""Qdrant vector store adapter."""

from __future__ import annotations

import inspect
import logging
from typing import Any, Optional

from pydantic import SecretStr
from qdrant_client import AsyncQdrantClient
from qdrant_client.http import models
from qdrant_client.http.exceptions import UnexpectedResponse

from mems.config import settings
from mems.domain.knowledge import Summary
from mems.domain.memory import EpisodicMemory
from mems.domain.services.knowledge_vectors import l2_record_content
from mems.infrastructure.external.vector_payload import (
    episodic_payload,
    l2_payload,
    summary_payload,
)


logger = logging.getLogger(__name__)


def _secret_text(value: SecretStr | str) -> str:
    return value.get_secret_value() if isinstance(value, SecretStr) else value


class VectorService:
    """Qdrant 向量服务 - 使用官方 Async SDK，客户端延迟创建。"""

    def __init__(self) -> None:
        self._client: Optional[AsyncQdrantClient] = None
        self._known_collections: set[str] = set()
        self._indexed_collections: set[str] = set()

    async def _get_client(self) -> AsyncQdrantClient:
        if self._client is None:
            if settings.QDRANT_URL:
                self._client = AsyncQdrantClient(
                    url=settings.QDRANT_URL,
                    api_key=_secret_text(settings.QDRANT_API_KEY) or None,
                    timeout=settings.QDRANT_TIMEOUT,
                    check_compatibility=False,
                    prefer_grpc=settings.QDRANT_PREFER_GRPC,
                    grpc_port=settings.QDRANT_GRPC_PORT,
                    https=settings.QDRANT_HTTPS,
                )
            else:
                self._client = AsyncQdrantClient(
                    host=settings.QDRANT_HOST,
                    port=settings.QDRANT_PORT,
                    api_key=_secret_text(settings.QDRANT_API_KEY) or None,
                    timeout=settings.QDRANT_TIMEOUT,
                    check_compatibility=False,
                    prefer_grpc=settings.QDRANT_PREFER_GRPC,
                    grpc_port=settings.QDRANT_GRPC_PORT,
                    https=settings.QDRANT_HTTPS,
                )
        return self._client

    async def _ensure_payload_indexes(self, collection_name: str) -> None:
        if collection_name in self._indexed_collections:
            return

        client = await self._get_client()
        index_fields = [
            "tenant_id",
            "user_id",
            "agent_id",
            "memory_type",
            "session_id",
            "namespace",
            "vector_id",
            "record_type",
        ]
        for field_name in index_fields:
            try:
                await client.create_payload_index(
                    collection_name=collection_name,
                    field_name=field_name,
                    field_schema=models.PayloadSchemaType.KEYWORD,
                    wait=False,
                    timeout=settings.QDRANT_TIMEOUT,
                )
            except Exception as exc:
                logger.warning(
                    "Failed to create Qdrant payload index",
                    exc_info=True,
                    extra={
                        "event": "vector.payload_index.failed",
                        "error_type": type(exc).__name__,
                    },
                )

        self._indexed_collections.add(collection_name)

    async def get_collections(self) -> list[str]:
        client = await self._get_client()
        response = await client.get_collections()
        collections = [collection.name for collection in response.collections]
        self._known_collections = set(collections)
        return collections

    async def create_collection(self, collection_name: str, vector_size: int) -> bool:
        client = await self._get_client()
        if collection_name in self._known_collections:
            await self._ensure_payload_indexes(collection_name)
            return True

        exists = collection_name in await self.get_collections()
        if not exists:
            await client.create_collection(
                collection_name=collection_name,
                vectors_config=models.VectorParams(
                    size=vector_size,
                    distance=models.Distance.COSINE,
                ),
                timeout=settings.QDRANT_TIMEOUT,
            )

        self._known_collections.add(collection_name)
        await self._ensure_payload_indexes(collection_name)
        return True

    async def upsert(self, collection_name: str, points: list[dict[str, Any]]) -> bool:
        if not points:
            return True

        client = await self._get_client()
        dimension = len(points[0]["vector"])
        await self.create_collection(collection_name, dimension)

        await client.upsert(
            collection_name=collection_name,
            points=[
                models.PointStruct(
                    id=point["id"],
                    vector=point["vector"],
                    payload=point.get("payload", {}),
                )
                for point in points
            ],
            wait=True,
            timeout=settings.QDRANT_TIMEOUT,
        )
        return True

    async def upsert_episodic(
        self, collection_name: str, memory: EpisodicMemory, vector: list[float]
    ) -> bool:
        return await self.upsert(
            collection_name,
            [
                {
                    "id": memory.vector_id,
                    "vector": vector,
                    "payload": episodic_payload(memory),
                }
            ],
        )

    async def upsert_summary(
        self, collection_name: str, summary: Summary, vector: list[float]
    ) -> bool:
        if summary.vector_id is None:
            return False
        return await self.upsert(
            collection_name,
            [
                {
                    "id": summary.vector_id,
                    "vector": vector,
                    "payload": summary_payload(
                        tenant_id=summary.tenant_id,
                        user_id=summary.user_id,
                        agent_id=summary.agent_id,
                        namespace=summary.namespace,
                        vector_id=summary.vector_id,
                        content=summary.content,
                        record_id=summary.id,
                        source_l1_ids=summary.source_l1_ids,
                    ),
                }
            ],
        )

    async def upsert_l2_knowledge(
        self, collection_name: str, record_type: str, record: Any, vector: list[float]
    ) -> bool:
        if record.id is None or record_type not in {"profile", "fact", "event", "summary"}:
            return False
        content = l2_record_content(record_type, record)
        payload = l2_payload(
            record_type=record_type, record_id=record.id,
            tenant_id=record.tenant_id, user_id=record.user_id,
            agent_id=record.agent_id, namespace=record.namespace,
            content=content, source_l1_ids=record.source_l1_ids,
            vector_id=(record.vector_id if record_type == "summary" else None),
        )
        return await self.upsert(
            collection_name,
            [{"id": payload["vector_id"], "vector": vector, "payload": payload}],
        )

    async def search(
        self,
        collection_name: str,
        query_vector: list[float],
        top_k: int = 5,
        filter_agent_id: Optional[str] = None,
        filters: Optional[dict[str, str | None]] = None,
        offset: int = 0,
        memory_type: str | None = None,
    ) -> list[dict[str, Any]]:
        client = await self._get_client()
        must_conditions: list[models.Condition] = []
        if filter_agent_id:
            must_conditions.append(
                models.FieldCondition(
                    key="agent_id",
                    match=models.MatchValue(value=filter_agent_id),
                )
            )
        for key, value in (filters or {}).items():
            if value is None:
                must_conditions.append(
                    models.IsEmptyCondition(is_empty=models.PayloadField(key=key))
                )
            else:
                must_conditions.append(
                    models.FieldCondition(
                        key=key,
                        match=models.MatchValue(value=value),
                    )
                )
        query_filter: models.Filter | None = None
        if must_conditions:
            query_filter = models.Filter(
                must=must_conditions  # type: ignore[arg-type]
            )

        l2_types = ["l2_profile", "l2_fact", "l2_event", "l2_summary"]
        if memory_type == "l2":
            query_filter = models.Filter(
                must=[*must_conditions, models.FieldCondition(
                    key="memory_type", match=models.MatchAny(any=l2_types)
                )]
            )
        elif memory_type == "l1_episodic":
            # Keep historical L1 points that predate memory_type while excluding
            # every current and future typed L2 point.
            query_filter = models.Filter(
                must=must_conditions,
                must_not=[models.FieldCondition(
                    key="memory_type", match=models.MatchAny(any=l2_types)
                )],
            )
        elif memory_type is not None:
            query_filter = models.Filter(
                must=[*must_conditions, models.FieldCondition(
                    key="memory_type", match=models.MatchValue(value=memory_type)
                )]
            )

        response = await client.query_points(
            collection_name=collection_name,
            query=query_vector,
            query_filter=query_filter,
            limit=top_k,
            offset=offset,
            with_payload=True,
            with_vectors=False,
            timeout=settings.QDRANT_TIMEOUT,
        )

        return [
            {
                "id": str(point.id),
                "score": point.score,
                "payload": point.payload or {},
            }
            for point in sorted(response.points, key=lambda p: (-p.score, str(p.id)))
        ]

    async def delete_collection(self, collection_name: str) -> bool:
        client = await self._get_client()
        await client.delete_collection(
            collection_name=collection_name,
            timeout=settings.QDRANT_TIMEOUT,
        )
        self._known_collections.discard(collection_name)
        self._indexed_collections.discard(collection_name)
        return True

    async def delete_points(self, collection_name: str, point_ids: list[str]) -> bool:
        if not point_ids:
            return True

        client = await self._get_client()
        selector = models.PointIdsList.model_validate({"points": point_ids})
        try:
            await client.delete(
                collection_name=collection_name,
                points_selector=selector,
                wait=True,
                timeout=settings.QDRANT_TIMEOUT,
            )
        except UnexpectedResponse as exc:
            if exc.status_code != 404:
                raise
            # A collection never created (or already removed) has no replica.

        return True

    async def close(self) -> None:
        client = self._client
        if client is None:
            return
        self._client = None
        self._known_collections.clear()
        self._indexed_collections.clear()
        result = client.close()
        if inspect.isawaitable(result):
            await result

    async def aclose(self) -> None:
        await self.close()


vector_service = VectorService()


async def get_vector_service() -> VectorService:
    return vector_service


async def close_vector_service() -> None:
    """Close the shared vector client without creating a new connection."""
    await vector_service.close()
