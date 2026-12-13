"""Read-only validation of the transactional lexical projection."""
from __future__ import annotations

from collections import Counter
from typing import Any

from sqlmodel import Session, select

from mems.domain.services.retrieval import TOKENIZER_VERSION, entity_terms, make_document, search_digest, tokenize
from mems.infrastructure.persistence.lexical import SOURCE_MODELS, valid_query
from mems.infrastructure.persistence.models import MemsLexicalDocument, MemsLexicalState


def verify_snapshot(session: Session) -> dict[str, Any]:
    """Caller starts a fresh REPEATABLE READ transaction before entering."""
    state = session.get(MemsLexicalState, 1)
    if state is None:
        return {"ok": False, "reason": "missing_state"}
    expected = {}
    for kind, model in SOURCE_MODELS.items():
        for row in session.exec(valid_query(select(model), kind, model)).all():
            doc = make_document(kind, row.model_dump())
            counts = dict(Counter(tokenize(doc.text)))
            expected[(kind, row.id)] = (doc, counts)
    projected = {(r.record_type, r.record_id): r for r in session.exec(select(MemsLexicalDocument)).all()}
    missing = sorted(expected.keys() - projected.keys())
    extra = sorted(projected.keys() - expected.keys())
    invalid = []
    for key in expected.keys() & projected.keys():
        doc, counts = expected[key]
        row = projected[key]
        if (row.digest != search_digest(doc) or row.frequencies != counts or row.doc_length != sum(counts.values())
            or row.terms != sorted(counts) or row.tokenizer_version != TOKENIZER_VERSION
            or tuple(getattr(row, f) for f in ("tenant_id", "user_id", "agent_id", "namespace")) != doc.scope
            or row.entities != list(doc.entities)
            or row.entity_terms != sorted({t for e in doc.entities for t in entity_terms(e)})
            or row.corpus != ("l1" if key[0] == "l1" else "l2")):
            invalid.append(key)
    ok = not (missing or extra or invalid) and state.tokenizer_version == TOKENIZER_VERSION
    return {"ok": ok, "eligible": len(expected), "projected": len(projected), "missing": missing, "extra": extra, "invalid": sorted(set(invalid)), "version": TOKENIZER_VERSION}


def verify(engine: Any) -> dict[str, Any]:
    with engine.connect().execution_options(isolation_level="REPEATABLE READ") as connection, Session(connection) as session:
        result = verify_snapshot(session)
        session.commit()
        return result
