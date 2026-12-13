from __future__ import annotations

import asyncio
from uuid import uuid4

from sqlmodel import Session

from mems.application.vector_sync_service import VectorSyncApplicationService
from mems.domain.identity import MemoryIdentity
from mems.domain.knowledge import Event, Fact, Profile, Summary
from mems.domain.outbox import OutboxEvent, OutboxEventType
from mems.domain.services.knowledge_vectors import l2_record_content
from mems.infrastructure.external.clock import SystemClock
from mems.infrastructure.persistence.repositories import build_repositories
from mems.infrastructure.persistence.uow import SqlUnitOfWork


class RecordingEmbedding:
    def __init__(self) -> None:
        self.texts: list[str] = []

    async def embed(self, texts: list[str]) -> list[list[float]]:
        self.texts.extend(texts)
        return [[float(len(text)), 1.0] for text in texts]


def _event(identity: MemoryIdentity, kind: str, record_id: int) -> OutboxEvent:
    return OutboxEvent(
        event_type=OutboxEventType.VECTOR_SYNC,
        aggregate_id=f"{kind}:{record_id}",
        tenant_id=identity.tenant_id,
        user_id=identity.user_id,
        agent_id=identity.agent_id,
        namespace=identity.namespace_key,
        payload={"kind": kind, "record_id": record_id},
    )


def test_vector_sync_embeds_current_scoped_l2_rows_and_preserves_summary_id(test_app):
    _, engine, _, vector = test_app
    identity = MemoryIdentity(
        tenant_id="tenant-vectors",
        user_id="user-vectors",
        agent_id="agent-vectors",
        namespace_segments=("project", "one"),
    )
    legacy_summary_id = str(uuid4())
    embedding = RecordingEmbedding()

    with Session(engine) as session:
        profile = Profile(
            tenant_id=identity.tenant_id, user_id=identity.user_id, agent_id=identity.agent_id,
            namespace=identity.namespace_key, subject_kind="owner", category="preference",
            key="language", value="Python",
        )
        fact = Fact(
            tenant_id=identity.tenant_id, user_id=identity.user_id, agent_id=identity.agent_id,
            namespace=identity.namespace_key, subject_kind="owner", subject="user",
            predicate="uses", object="Rust",
        )
        event = Event(
            tenant_id=identity.tenant_id, user_id=identity.user_id, agent_id=identity.agent_id,
            namespace=identity.namespace_key, subject_kind="owner", subject="user",
            action="attended", object="conference",
        )
        event.semantic_hash = event.compute_semantic_hash()
        summary = Summary(
            tenant_id=identity.tenant_id, user_id=identity.user_id, agent_id=identity.agent_id,
            namespace=identity.namespace_key, content="Legacy summary", vector_id=legacy_summary_id,
        )
        repos = build_repositories(session)
        repos.knowledge.save_profile(profile)
        repos.knowledge.save_fact(fact)
        repos.knowledge.add_event(event)
        repos.knowledge.save_summary(summary)
        session.commit()

        # A delayed event must index current SQL content, not a stale snapshot.
        fact_event = _event(identity, "fact", fact.id)
        fact.object = "C++"
        repos.knowledge.save_fact(fact)
        session.commit()

        service = VectorSyncApplicationService(
            repos.episodic, repos.knowledge, vector, embedding, SystemClock(), SqlUnitOfWork(session)
        )
        for kind, record in (("profile", profile), ("fact", fact), ("event", event), ("summary", summary)):
            task = fact_event if kind == "fact" else _event(identity, kind, record.id)
            assert asyncio.run(service.sync(task)) is True

        points = vector.collections[f"agent_{identity.agent_id}"]
        indexed = {point["payload"]["record_type"]: point for point in points.values()}
        assert set(indexed) == {"profile", "fact", "event", "summary"}
        assert indexed["fact"]["payload"]["content"] == l2_record_content("fact", fact)
        assert indexed["fact"]["payload"]["content"].find("C++") >= 0
        assert embedding.texts.count(l2_record_content("fact", fact)) == 1
        assert indexed["summary"]["id"] == legacy_summary_id
        assert indexed["summary"]["payload"]["vector_id"] == legacy_summary_id


def test_l2_vector_sync_rejects_false_upsert_for_worker_retry(test_app, monkeypatch):
    _, engine, _, vector = test_app
    identity = MemoryIdentity(agent_id="agent-vector-retry")
    embedding = RecordingEmbedding()

    with Session(engine) as session:
        fact = Fact(
            agent_id=identity.agent_id, namespace=identity.namespace_key,
            subject_kind="owner", subject="user", predicate="uses", object="Python",
        )
        repos = build_repositories(session)
        repos.knowledge.save_fact(fact)
        session.commit()
        service = VectorSyncApplicationService(
            repos.episodic, repos.knowledge, vector, embedding, SystemClock(), SqlUnitOfWork(session)
        )

        async def rejected(*_args, **_kwargs):
            return False

        monkeypatch.setattr(vector, "upsert_l2_knowledge", rejected)
        assert asyncio.run(service.sync(_event(identity, "fact", fact.id))) is False
        session.rollback()
        assert vector.collections.get(f"agent_{identity.agent_id}", {}) == {}


def test_vector_sync_never_crosses_l2_identity_partition(test_app):
    _, engine, _, vector = test_app
    owner = MemoryIdentity(tenant_id="tenant-a", user_id="user-a", agent_id="shared-agent")
    other = MemoryIdentity(tenant_id="tenant-b", user_id="user-b", agent_id="shared-agent")
    embedding = RecordingEmbedding()

    with Session(engine) as session:
        fact = Fact(
            tenant_id=owner.tenant_id, user_id=owner.user_id, agent_id=owner.agent_id,
            namespace=owner.namespace_key, subject_kind="owner", subject="user",
            predicate="uses", object="Private value",
        )
        repos = build_repositories(session)
        repos.knowledge.save_fact(fact)
        session.commit()
        service = VectorSyncApplicationService(
            repos.episodic, repos.knowledge, vector, embedding, SystemClock(), SqlUnitOfWork(session)
        )

        assert asyncio.run(service.sync(_event(other, "fact", fact.id))) is True
        assert embedding.texts == []
        assert vector.collections.get(f"agent_{owner.agent_id}", {}) == {}
