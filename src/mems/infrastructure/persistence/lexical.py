"""Transactional lexical projection and exact PostgreSQL BM25 adapter."""
from __future__ import annotations

from collections import Counter
import logging
from typing import Any

from sqlalchemy import text
from sqlalchemy.dialects.postgresql import insert
from sqlmodel import Session, select

from mems.domain.identity import MemoryIdentity
from mems.domain.services.retrieval import (
    BM25, TOKENIZER_VERSION, Document, eligible, entity_coverage, entity_terms, entity_weights,
    make_document, search_digest, tokenize,
)
from mems.infrastructure.persistence.models import (
    MemsL1Episodic, MemsL2Event, MemsL2Fact, MemsL2Profile, MemsL2Summary,
    MemsLexicalDocument,
)

logger = logging.getLogger(__name__)
SOURCE_MODELS: dict[str, Any] = {
    "l1": MemsL1Episodic, "profiles": MemsL2Profile, "facts": MemsL2Fact,
    "events": MemsL2Event, "summaries": MemsL2Summary,
}


def scope_query(statement: Any, model: Any, identity: MemoryIdentity) -> Any:
    # Explicit IS NULL permits the partition B-tree to constrain nullable keys.
    return statement.where(
        model.tenant_id == identity.tenant_id, model.user_id == identity.user_id,
        model.agent_id == identity.agent_id, model.namespace == identity.namespace_key,
    )


def valid_query(statement: Any, kind: str, model: Any) -> Any:
    if kind == "l1":
        return statement.where(model.is_archived == False)  # noqa: E712
    if kind in ("profiles", "facts"):
        return statement.where(model.status == "active")
    return statement


def sync_projection(session: Session, kind: str, row: Any) -> bool:
    """Called after source flush/lock; participates in caller's transaction."""
    record = row.model_dump()
    current = session.get(MemsLexicalDocument, (kind, row.id))
    if not eligible(kind, record):
        if current is not None:
            session.delete(current)
            session.flush()
        return current is not None
    doc = make_document(kind, record)
    digest = search_digest(doc)
    if current is not None and current.digest == digest and current.tokenizer_version == TOKENIZER_VERSION:
        return False
    counts = dict(Counter(tokenize(doc.text)))
    values = dict(
        record_type=kind, record_id=row.id, tenant_id=row.tenant_id, user_id=row.user_id,
        agent_id=row.agent_id, namespace=row.namespace, corpus="l1" if kind == "l1" else "l2",
        terms=sorted(counts), frequencies=counts, doc_length=sum(counts.values()),
        entities=list(doc.entities), entity_terms=sorted({t for e in doc.entities for t in entity_terms(e)}),
        tokenizer_version=TOKENIZER_VERSION, digest=digest,
    )
    session.execute(insert(MemsLexicalDocument).values(**values).on_conflict_do_update(
        index_elements=["record_type", "record_id"], set_=values,
    ))
    if current is not None:
        session.expire(current)
    return True

# Each request observes readiness, corpus metadata, document frequencies and scores
# in one statement snapshot. Only matches carry TF/terms; no source body is read.
def indexed_sql(tenant_null: bool, user_null: bool) -> str:
    tenant = "d.tenant_id IS NULL" if tenant_null else "d.tenant_id = :tenant"
    user = "d.user_id IS NULL" if user_null else "d.user_id = :user"
    return f"""
WITH readiness AS MATERIALIZED (
 SELECT COALESCE((SELECT status = 'ready' AND tokenizer_version = :version
                  FROM mems_lexical_state WHERE id = 1), false) AS ready
), stats AS MATERIALIZED (
 SELECT count(*)::float8 AS n, COALESCE(avg(d.doc_length), 0)::float8 AS avgdl
 FROM mems_lexical_document d, readiness r
 WHERE r.ready AND {tenant} AND {user} AND d.agent_id = :agent
 AND d.namespace = :namespace AND d.corpus = :corpus
), hits AS MATERIALIZED (
 SELECT d.record_type, d.record_id, d.doc_length, d.frequencies, d.entities,
        d.terms && CAST(:terms AS text[]) AS lexical
 FROM mems_lexical_document d, readiness r
 WHERE r.ready AND {tenant} AND {user} AND d.agent_id = :agent
 AND d.namespace = :namespace AND d.corpus = :corpus
 AND (d.terms && CAST(:terms AS text[])
      OR (:with_entities AND d.entity_terms && CAST(:entity_terms AS text[])))
), df AS MATERIALIZED (
 SELECT q.term, count(*)::float8 AS df FROM hits h
 CROSS JOIN unnest(CAST(:terms AS text[])) q(term)
 WHERE h.frequencies ? q.term GROUP BY q.term
), scored AS MATERIALIZED (
 SELECT h.record_type, h.record_id, h.entities, h.lexical,
 COALESCE((SELECT sum(
  ln(1::float8 + (s.n - f.df + .5::float8)/(f.df + .5::float8))
  * (h.frequencies ->> f.term)::float8 * (1.2::float8 + 1::float8)
  / ((h.frequencies ->> f.term)::float8 + 1.2::float8
     * (1::float8 - .75::float8 + .75::float8 * h.doc_length::float8 / COALESCE(NULLIF(s.avgdl, 0), 1)))
  ORDER BY f.term COLLATE "C") FROM df f WHERE h.frequencies ? f.term), 0)::float8 AS score
 FROM hits h CROSS JOIN stats s
), best AS (SELECT record_type, record_id FROM scored WHERE lexical
 ORDER BY score DESC, record_type COLLATE "C", record_id LIMIT :limit)
SELECT r.ready, d.record_type, d.record_id, d.score, d.entities, b.record_id IS NOT NULL AS is_bm25
FROM readiness r LEFT JOIN scored d ON true
LEFT JOIN best b ON b.record_type = d.record_type AND b.record_id = d.record_id
WHERE d.record_id IS NULL OR b.record_id IS NOT NULL OR (:with_entities AND cardinality(d.entities) > 0)
ORDER BY d.score DESC, d.record_type COLLATE "C", d.record_id
"""


class SqlLexicalRepository:
    def __init__(self, session: Session, backend: str = "indexed") -> None:
        self.session = session
        self.backend = backend
        self.fallback_reason: str | None = None

    def hydrate(self, identity: MemoryIdentity, keys: list[tuple[str, int]]) -> dict[str, Document]:
        documents = {}
        for kind, model in SOURCE_MODELS.items():
            ids = [rid for k, rid in keys if k == kind]
            if not ids:
                continue
            stmt = valid_query(scope_query(select(model).where(model.id.in_(ids)), model, identity), kind, model)
            for row in self.session.exec(stmt.execution_options(populate_existing=True)).all():
                doc = make_document(kind, row.model_dump())
                documents[doc.key] = doc
        return documents

    def vectors(self, identity: MemoryIdentity, vector_ids: list[str], kind: str) -> dict[str, Document]:
        if not vector_ids:
            return {}
        model = SOURCE_MODELS[kind]
        stmt = valid_query(scope_query(select(model).where(model.vector_id.in_(vector_ids)), model, identity), kind, model)
        return {row.vector_id: make_document(kind, row.model_dump()) for row in self.session.exec(stmt.execution_options(populate_existing=True)).all()}

    def l2_vectors(
        self, identity: MemoryIdentity, refs: list[tuple[str, int]]
    ) -> dict[tuple[str, int], Document]:
        """Hydrate mixed L2 vector hits from authoritative SQL rows."""
        documents: dict[tuple[str, int], Document] = {}
        for record_type, model in (
            ("profile", MemsL2Profile), ("fact", MemsL2Fact),
            ("event", MemsL2Event), ("summary", MemsL2Summary),
        ):
            ids = [record_id for kind, record_id in refs if kind == record_type]
            if not ids:
                continue
            stmt = scope_query(
                select(model).where(getattr(model, "id").in_(ids)), model, identity
            )
            if record_type in {"profile", "fact"}:
                stmt = stmt.where(getattr(model, "status") == "active")
            for row in self.session.exec(stmt.execution_options(populate_existing=True)).all():
                kind = {"profile": "profiles", "fact": "facts", "event": "events", "summary": "summaries"}[record_type]
                documents[(record_type, int(row.id))] = make_document(kind, row.model_dump())
        return documents

    def scan_documents(self, identity: MemoryIdentity, corpus: str) -> list[Document]:
        docs: list[Document] = []
        for kind, model in SOURCE_MODELS.items():
            if (kind == "l1") != (corpus == "l1"):
                continue
            stmt = valid_query(scope_query(select(model), model, identity), kind, model)
            docs.extend(make_document(kind, row.model_dump()) for row in self.session.exec(stmt).all())
        return sorted(docs, key=lambda d: d.key)

    def search(self, identity: MemoryIdentity, query: str, corpus: str, limit: int, *, discount_entities: bool = False) -> tuple[list[tuple[Document, float]], list[tuple[Document, float]]]:
        def weights(names: list[tuple[str, ...]]) -> list[float]:
            if discount_entities:
                return entity_weights(query, names)
            return [entity_coverage(query, entities) for entities in names]

        if self.backend == "indexed":
            rows = self.session.execute(text(indexed_sql(identity.tenant_id is None, identity.user_id is None)), {
                "tenant": identity.tenant_id, "user": identity.user_id, "agent": identity.agent_id,
                "namespace": identity.namespace_key, "corpus": corpus, "version": TOKENIZER_VERSION,
                "terms": sorted(set(tokenize(query))), "entity_terms": entity_terms(query),
                "with_entities": corpus == "l2", "limit": limit,
            }).mappings().all()
            if rows and rows[0]["ready"]:
                self.fallback_reason = None
                bm_rows = [r for r in rows if r["record_id"] is not None and r["is_bm25"]]
                matches = [r for r in rows if r["record_id"] is not None and r["entities"]]
                entity_rows = list(zip(matches, weights([r["entities"] for r in matches])))
                entity_rows = sorted(((r, c) for r, c in entity_rows if c > 0), key=lambda x: (-x[1], -x[0]["score"], x[0]["record_type"], x[0]["record_id"]))[:limit]
                chosen = [*bm_rows, *(r for r, _ in entity_rows)]
                hydrated = self.hydrate(identity, list({(r["record_type"], r["record_id"]) for r in chosen}))
                def document(r: Any) -> Document | None:
                    return hydrated.get(f"{r['record_type']}:{r['record_id']:012d}")
                bm = [(d, float(r["score"])) for r in bm_rows if (d := document(r)) is not None]
                ent = [(d, c) for r, c in entity_rows if (d := document(r)) is not None]
                return bm, ent
            self.fallback_reason = "index_not_ready_or_version_mismatch"
            logger.warning("Lexical scan fallback", extra={"event": "memory.lexical.fallback", "reason": self.fallback_reason})
        docs = self.scan_documents(identity, corpus)
        scores = BM25(d.text for d in docs).score(query)
        bm = sorted(((d, s) for d, s in zip(docs, scores) if s > 0), key=lambda x: (-x[1], x[0].key))[:limit]
        ents = list(zip(docs, weights([d.entities for d in docs]), scores)) if corpus == "l2" else []
        ent = [(d, c) for d, c, s in sorted(ents, key=lambda x: (-x[1], -x[2], x[0].key)) if c > 0][:limit]
        return bm, ent
