"""Canonical, storage-independent text and references for L2 vector replicas."""
from __future__ import annotations

from mems.domain.knowledge import Event, Fact, Profile, Summary
from mems.domain.services.retrieval import make_document

L2VectorRecord = Profile | Fact | Event | Summary
L2_VECTOR_KINDS = {
    "profile": "profiles",
    "fact": "facts",
    "event": "events",
    "summary": "summaries",
}


def l2_record_key(record_type: str, record_id: int) -> str:
    if record_type not in L2_VECTOR_KINDS or type(record_id) is not int or record_id < 1:
        raise ValueError("Invalid L2 vector reference")
    return f"{record_type}:{record_id}"


def l2_record_content(record_type: str, record: L2VectorRecord) -> str:
    """Embed exactly the canonical fields returned as search context."""
    return make_document(L2_VECTOR_KINDS[record_type], record.model_dump()).content
