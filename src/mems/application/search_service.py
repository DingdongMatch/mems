"""Recall orchestration: scoped lexical candidates, vectors and hierarchical RRF."""
from __future__ import annotations

import asyncio
import hashlib
import logging
import time

from mems.application.commands import SearchMemoryCommand, SearchResult
from mems.domain.identity import MemoryIdentity
from mems.domain.ports import Clock, EmbeddingPort, EpisodicRepository, KnowledgeRepository, LexicalSearchPort, VectorStorePort, WorkingMemoryStore
from mems.domain.services.ranking import ScoredMemory
from mems.domain.services.knowledge_vectors import l2_record_key
from mems.domain.services.retrieval import Document, SOURCES, SOURCE_MODES, lexical_rank, rank_hybrid, select_results

logger = logging.getLogger(__name__)
L2_RECORD_TYPES = {"profile", "fact", "event", "summary"}


def _typed_l2_reference(payload: dict, point_id: str) -> tuple[str, int] | None:
    record_type = payload.get("record_type")
    record_id = payload.get("record_id")
    if (
        record_type not in L2_RECORD_TYPES
        or not isinstance(record_id, int | str)
        or not str(record_id).isdigit()
        or payload.get("memory_type") != f"l2_{record_type}"
        or payload.get("record_key") != l2_record_key(str(record_type), int(record_id))
        or str(payload.get("vector_id") or point_id) != str(point_id)
    ):
        return None
    return str(record_type), int(record_id)


class SearchMemoryService:
    def __init__(
        self, store: WorkingMemoryStore, episodic: EpisodicRepository,
        knowledge: KnowledgeRepository, vector: VectorStorePort, embedding: EmbeddingPort,
        clock: Clock, l0_recall_max_snapshots: int, lexical: LexicalSearchPort,
        mode: str = "source_hybrid", candidate_k: int = 64, rrf_constant: int = 10,
        max_context_chars: int = 32000,
    ) -> None:
        self._store, self._vector, self._embedding = store, vector, embedding
        self._lexical = lexical
        self._mode, self._candidate_k, self._constant = mode, candidate_k, rrf_constant
        self._max_chars, self._l0_limit = max_context_chars, l0_recall_max_snapshots

    async def _vectors(self, identity: MemoryIdentity, query_vector: list[float], kind: str, limit: int) -> list[tuple[Document, float]]:
        found: dict[str, tuple[Document, float]] = {}
        offset = 0
        scan_limit = max(10000, limit * 30)
        size = limit
        # SQL hydration is outside the vector exception handler: SQL errors must fail.
        while offset < scan_limit:
            page_size = min(size, scan_limit - offset)
            try:
                page = await self._vector.search(
                    collection_name=f"agent_{identity.agent_id}", query_vector=query_vector,
                    top_k=page_size, filter_agent_id=identity.agent_id,
                    filters=identity.filter_fields(), offset=offset,
                    memory_type="l1_episodic" if kind == "l1" else ("l2" if kind == "l2" else "l2_summary"),
                )
            except Exception as exc:
                logger.warning("Vector route unavailable", extra={"event": "memory.vector_search.failed", "error_type": type(exc).__name__})
                break
            if kind == "l2":
                refs: list[tuple[str, int]] = []
                legacy_summary_ids: list[str] = []
                for point in page:
                    payload = point.get("payload") or {}
                    reference = _typed_l2_reference(payload, str(point["id"]))
                    if reference is not None:
                        refs.append(reference)
                    elif payload.get("memory_type") == "l2_summary":
                        vector_id = payload.get("vector_id") or point["id"]
                        if vector_id:
                            legacy_summary_ids.append(str(vector_id))
                live_l2 = self._lexical.l2_vectors(identity, refs)
                live_legacy = self._lexical.vectors(identity, legacy_summary_ids, "summaries")
                for point in page:
                    payload = point.get("payload") or {}
                    document = None
                    reference = _typed_l2_reference(payload, str(point["id"]))
                    if reference is not None:
                        document = live_l2.get(reference)
                    elif payload.get("memory_type") == "l2_summary":
                        vector_id = str(payload.get("vector_id") or point["id"])
                        document = live_legacy.get(vector_id)
                    if document is not None:
                        score = float(point["score"])
                        previous = found.get(document.key)
                        if previous is None or score > previous[1]:
                            found[document.key] = (document, score)
            else:
                keys = [str((p.get("payload") or {}).get("vector_id") or p["id"]) for p in page]
                live = self._lexical.vectors(identity, keys, kind)
                for key, point in zip(keys, page):
                    if key in live:
                        score = float(point["score"])
                        previous = found.get(key)
                        if previous is None or score > previous[1]:
                            found[key] = (live[key], score)
            # Read through a tied boundary before applying UUID ordering; the bound
            # still caps orphan/tie scanning for pathological collections.
            ordered = sorted(found.items(), key=lambda item: (-item[1][1], item[0]))
            if len(page) < page_size or not page:
                break
            if len(ordered) >= limit and float(page[-1]["score"]) < ordered[limit - 1][1][1]:
                break
            offset += len(page)
            size *= 2
        return [value for _, value in sorted(found.items(), key=lambda item: (-item[1][1], item[0]))[:limit]]

    async def _hot(self, identity: MemoryIdentity, query: str, limit: int) -> list[tuple[Document, float]]:
        try:
            snapshots = await self._store.list_active(identity.agent_id, tenant_id=identity.tenant_id,
                user_id=identity.user_id, namespace=identity.namespace_key, limit=max(self._l0_limit, limit))
        except Exception as exc:
            logger.warning("L0 route unavailable", extra={"event": "memory.l0_recall.failed", "error_type": type(exc).__name__})
            return []
        docs = []
        for snapshot in snapshots:
            if not snapshot.content:
                continue
            if (snapshot.tenant_id, snapshot.user_id, snapshot.agent_id, snapshot.namespace) != (identity.tenant_id, identity.user_id, identity.agent_id, identity.namespace_key):
                continue
            key = hashlib.sha256((snapshot.session_id or "").encode()).hexdigest()
            docs.append(Document(f"l0:{key}", "l0", key,
                (identity.tenant_id, identity.user_id, identity.agent_id, identity.namespace_key),
                snapshot.content, (("content", snapshot.content),), session_id=snapshot.session_id))
        return lexical_rank(docs, query, limit)

    async def search(self, command: SearchMemoryCommand) -> SearchResult:
        started = time.perf_counter()
        identity = MemoryIdentity(tenant_id=command.tenant_id, user_id=command.user_id,
            agent_id=command.agent_id, namespace_segments=tuple(command.namespace))
        budget = command.max_context_chars if command.max_context_chars is not None else self._max_chars
        if not 0 < budget <= self._max_chars:
            raise ValueError("Invalid context budget")
        limit = max(self._candidate_k, command.top_k)
        l1b, _ = self._lexical.search(identity, command.query, "l1", limit)
        mixed = self._mode != "l1_hybrid"
        l2b, entities = self._lexical.search(
            identity, command.query, "l2", limit, discount_entities=self._mode in SOURCE_MODES,
        ) if mixed else ([], [])
        query_vector: list[float] = []
        try:
            embeddings = await self._embedding.embed([command.query])
            if embeddings:
                query_vector = embeddings[0]
        except Exception as exc:
            logger.warning("Embedding unavailable", extra={"event": "memory.embedding.failed", "error_type": type(exc).__name__})
        l1v: list[tuple[Document, float]] = []
        l2v: list[tuple[Document, float]] = []
        if query_vector:
            if mixed:
                l1v, l2v = await asyncio.gather(
                    self._vectors(identity, query_vector, "l1", limit),
                    self._vectors(identity, query_vector, "l2", limit),
                )
            else:
                l1v = await self._vectors(identity, query_vector, "l1", limit)
        hot = await self._hot(identity, command.query, limit) if mixed else []
        ranked = rank_hybrid(l1v, l1b, l2b, l2v, entities, hot,
            mode=self._mode, candidate_k=limit, constant=self._constant, top_k=command.top_k,
            query=command.query, max_chars=budget)
        selected, skipped = select_results(ranked, command.top_k, budget, mixed)
        items = [ScoredMemory(source=SOURCES.get(doc.kind, "l0_hot"), content=doc.content,
            score=score, created_at=doc.created_at, source_l1_ids=sorted(doc.source_ids),
            session_id=doc.session_id, tenant_id=identity.tenant_id, user_id=identity.user_id) for doc, score in selected]
        logger.info("Search completed", extra={"event": "memory.search.completed",
            "retrieval_mode": self._mode, "channel_counts": [len(x) for x in (l1v, l1b, l2b, l2v, entities, hot)],
            "budget_skips": skipped, "elapsed_ms": (time.perf_counter() - started) * 1000})
        return SearchResult(query=command.query, items=items, total=len(items))
