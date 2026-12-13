"""Vector replica sync application service."""

from __future__ import annotations

from mems.domain.identity import MemoryIdentity, MemoryNamespace
from mems.domain.outbox import OutboxEvent
from mems.domain.ports import (
    Clock,
    EmbeddingPort,
    EpisodicRepository,
    KnowledgeRepository,
    UnitOfWork,
    VectorStorePort,
)
from mems.domain.knowledge import Summary
from mems.domain.services.knowledge_vectors import L2VectorRecord, l2_record_content


class VectorSyncApplicationService:
    """Apply one ``vector_sync`` outbox event to the vector store."""

    def __init__(
        self,
        episodic: EpisodicRepository,
        knowledge: KnowledgeRepository,
        vector: VectorStorePort,
        embedding: EmbeddingPort,
        clock: Clock,
        uow: UnitOfWork,
    ) -> None:
        self._episodic = episodic
        self._knowledge = knowledge
        self._vector = vector
        self._embedding = embedding
        self._clock = clock
        self._uow = uow

    async def sync(self, event: OutboxEvent) -> bool:
        payload = event.payload
        kind = payload.get("kind")
        vector_id = payload.get("vector_id", "")
        content = payload.get("content", "")
        agent_id = event.agent_id or payload["agent_id"]
        namespace = event.namespace or payload.get("namespace")
        identity = MemoryIdentity(
            tenant_id=event.tenant_id or payload.get("tenant_id"),
            user_id=event.user_id or payload.get("user_id"),
            agent_id=agent_id,
            memory_namespace=(
                MemoryNamespace.from_key(namespace) if namespace else None
            ),
        )

        collection_name = f"agent_{agent_id}"

        if kind == "episodic":
            records = self._episodic.get_by_vector_ids(
                agent_id, [vector_id], identity, for_update=True
            )
            if not records:
                return await self._vector.delete_points(collection_name, [vector_id])
            memory = records[0]
            # The SQL row lock serializes remote upserts with archival/deletion.
            vectors = await self._embedding.embed([content])
            vector = vectors[0]
            try:
                synced = await self._vector.upsert_episodic(
                    collection_name, memory, vector
                )
            except Exception as exc:
                memory.mark_vector_failed(f"vector: {exc}", self._clock.now())
                self._episodic.save(memory)
                self._uow.commit()
                raise
            if not synced:
                memory.mark_vector_failed(
                    "vector: upsert returned false", self._clock.now()
                )
                self._episodic.save(memory)
                self._uow.commit()
                return False
            memory.mark_vector_ready(self._clock.now())
            self._episodic.save(memory)
        elif kind in {"profile", "fact", "event", "summary"}:
            raw_record_id = payload.get("record_id", payload.get("summary_id"))
            if not isinstance(raw_record_id, int | str) or not str(raw_record_id).isdigit():
                raise ValueError("L2 vector event has no valid record ID")
            record_id = int(raw_record_id)
            # Read the current row under a lock: delayed/replayed events never
            # embed an old outbox snapshot or overwrite a concurrent backfill.
            record = self._knowledge.get_vector_record(identity, kind, record_id, for_update=True)
            if record is None:
                if kind == "summary" and payload.get("vector_id"):
                    return await self._vector.delete_points(
                        collection_name, [str(payload["vector_id"])]
                    )
                return True
            if record.id is None:
                raise ValueError("L2 vector source has no ID")
            content = l2_record_content(kind, record)
            try:
                vectors = await self._embedding.embed([content])
                if len(vectors) != 1 or not vectors[0]:
                    raise ValueError("Embedding returned no L2 vector")
                synced = await self._vector.upsert_l2_knowledge(collection_name, kind, record, vectors[0])
            except Exception as exc:
                self._mark_summary_sync(record, "failed", f"vector: {exc}")
                if isinstance(record, Summary):
                    self._knowledge.save_summary(record)
                    self._uow.commit()
                raise
            if not synced:
                self._mark_summary_sync(record, "failed", "vector: upsert returned false")
                if isinstance(record, Summary):
                    self._knowledge.save_summary(record)
                    self._uow.commit()
                return False
            self._mark_summary_sync(record, "ready", None)
            if isinstance(record, Summary):
                self._knowledge.save_summary(record)
        else:
            raise ValueError(f"Unknown vector_sync kind: {kind}")

        self._uow.commit()
        return True

    def _mark_summary_sync(
        self, record: L2VectorRecord, status: str, error: str | None
    ) -> None:
        if isinstance(record, Summary):
            record.vector_status = status
            record.last_sync_error = error
            record.last_sync_at = self._clock.now()
