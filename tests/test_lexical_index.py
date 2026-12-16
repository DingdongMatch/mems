from __future__ import annotations

import uuid
from datetime import datetime, timezone

import pytest
from sqlalchemy import text
from sqlmodel import Session

from mems.domain.identity import MemoryIdentity
from mems.domain.memory import EpisodicMemory
from mems.infrastructure.persistence.lexical import (
    SOURCE_MODELS,
    SqlLexicalRepository,
    sync_projection,
)
from mems.infrastructure.persistence.lexical_validation import verify
from mems.infrastructure.persistence.models import (
    MemsL1Episodic,
    MemsLexicalDocument,
    MemsLexicalState,
)
from mems.infrastructure.persistence.repositories import build_repositories


def add(session, kind, identity, **values):
    model = SOURCE_MODELS[kind]
    if kind == "l1":
        values.setdefault("vector_id", str(uuid.uuid4()))
        values.setdefault("content", "")
    row = model(tenant_id=identity.tenant_id, user_id=identity.user_id, agent_id=identity.agent_id, namespace=identity.namespace_key, **values)
    session.add(row)
    session.flush()
    sync_projection(session, kind, row)
    return row


def test_index_matches_reference_and_isolation(test_app):
    _, engine, _, _ = test_app
    identity = MemoryIdentity(agent_id="index")
    with Session(engine) as session:
        for i, content in enumerate(["", "😀", "common a a", "common a", "中文 测试 test", "中文 测试 test", "invisible"]):
            add(session, "l1", identity, content=content, is_archived=i == 6)
        add(session, "facts", identity, subject="Ann Lee", predicate="uses", object="Rust")
        add(session, "facts", identity, subject="old", predicate="uses", object="Rust", status="superseded")
        add(session, "profiles", identity, category="like", key="lang", value="Rust", status="superseded")
        add(session, "events", identity, subject="Ann Lee", action="met", object="team", time_hint="Christmas 2020")
        add(session, "summaries", identity, content="Rust", summary_type="long_term")
        add(session, "l1", MemoryIdentity(tenant_id="other", agent_id="index"), content="common a")
        add(session, "l1", MemoryIdentity(user_id="other", agent_id="index"), content="common a")
        add(session, "l1", MemoryIdentity(agent_id="index", namespace_segments=("other",)), content="common a")
        # A corrupt legacy row carrying the same namespace must not cross NULL identity.
        row = MemsL1Episodic(agent_id="index", tenant_id="leak", namespace=identity.namespace_key, vector_id=str(uuid.uuid4()), content="common a")
        session.add(row)
        session.flush()
        sync_projection(session, "l1", row)
        state = session.get(MemsLexicalState, 1)
        state.status = "ready"
        session.commit()
        for corpus in ["l1", "l2"]:
            for query in ["", "😀", "missing", "a common", "中文 测试", "ann lee Rust Christmas", "Joann Lee"]:
                indexed = SqlLexicalRepository(session).search(identity, query, corpus, 64)
                scanned = SqlLexicalRepository(session, "scan").search(identity, query, corpus, 64)
                for route_i, route_s in zip(indexed, scanned):
                    assert [d.key for d, _ in route_i] == [d.key for d, _ in route_s]
                    assert [s for _, s in route_i] == pytest.approx([s for _, s in route_s], abs=1e-12)
        assert verify(engine)["ok"]


@pytest.mark.parametrize("damage", ["missing", "not_ready", "version"])
def test_unavailable_projection_falls_back_without_repair(test_app, damage):
    _, engine, _, _ = test_app
    identity = MemoryIdentity(agent_id="fallback")
    with Session(engine) as session:
        for i in range(3):
            add(session, "l1", identity, content=f"fallback record {i}")
        state = session.get(MemsLexicalState, 1)
        if damage == "missing":
            session.delete(state)
        elif damage == "not_ready":
            state.status = "preparing"
        else:
            state.tokenizer_version = "incompatible"
        session.commit()
        repo = SqlLexicalRepository(session)
        results, _ = repo.search(identity, "fallback", "l1", 64)
        reference, _ = SqlLexicalRepository(session, "scan").search(identity, "fallback", "l1", 64)
        assert len(results) == 3
        assert [doc.key for doc, _ in results] == [doc.key for doc, _ in reference]
        assert repo.fallback_reason
        session.expire_all()
        current = session.get(MemsLexicalState, 1)
        if damage == "missing":
            assert current is None
        elif damage == "not_ready":
            assert current.status == "preparing"
        else:
            assert current.tokenizer_version == "incompatible"


def test_transaction_rollback_savepoint_archive_no_retokenize(test_app, monkeypatch):
    _, engine, _, _ = test_app
    identity = MemoryIdentity(agent_id="transactions")
    with Session(engine) as session:
        session.commit()
        repos = build_repositories(session)
        memory = EpisodicMemory(agent_id=identity.agent_id, namespace=identity.namespace_key, content="hello hello", vector_id=str(uuid.uuid4()), created_at=datetime.now(timezone.utc))
        repos.episodic.add(memory)
        session.commit()
        original = session.get(MemsLexicalDocument, ("l1", memory.id)).digest
        import mems.infrastructure.persistence.lexical as lexical
        monkeypatch.setattr(lexical, "tokenize", lambda _: pytest.fail("Unrelated update retokenized"))
        memory.vector_status = "synced"
        repos.episodic.save(memory)
        session.commit()
        assert session.get(MemsLexicalDocument, ("l1", memory.id)).digest == original
        monkeypatch.undo()
        with pytest.raises(RuntimeError), session.begin_nested():
            memory.content = "changed"
            repos.episodic.save(memory)
            raise RuntimeError("savepoint rollback")
        assert session.get(MemsLexicalDocument, ("l1", memory.id)).digest == original
        row = session.get(MemsL1Episodic, memory.id)
        memory.version = row.version
        memory.content = row.content
        memory.is_archived = True
        repos.episodic.save(memory)
        session.rollback()
        assert session.get(MemsLexicalDocument, ("l1", memory.id)) is not None
        memory.version = session.get(MemsL1Episodic, memory.id).version
        repos.episodic.save(memory)
        session.commit()
        assert session.get(MemsLexicalDocument, ("l1", memory.id)) is None
        assert verify(engine)["ok"]


def test_projection_validation_detects_manual_changes(test_app):
    _, engine, _, _ = test_app
    with Session(engine) as session:
        add(session, "l1", MemoryIdentity(agent_id="manual"), content="original")
        session.commit()
        session.execute(text("UPDATE mems_l1_episodic SET content='changed'"))
        session.commit()
    assert not verify(engine)["ok"]
    with Session(engine) as session:
        assert session.get(MemsLexicalState, 1).status == "ready"


def test_entity_discount_counts_full_partition_before_limit_and_on_fallback(test_app):
    _, engine, _, _ = test_app
    scope = MemoryIdentity(agent_id='entity-df')
    other = MemoryIdentity(agent_id='entity-df', namespace_segments=('other',))
    with Session(engine) as session:
        for partition, subject, count in [(scope, 'Ann', 4), (scope, 'Mary', 1), (other, 'Mary', 5)]:
            for i in range(count):
                add(session, 'events', partition, subject=subject, subject_kind='named',
                    action='met', object=f'team {i}')
        session.commit()
        for backend in ['indexed', 'scan']:
            repo = SqlLexicalRepository(session, backend)
            _, ent = repo.search(scope, 'Ann Mary', 'l2', 2, discount_entities=True)
            assert [d.entities for d, _ in ent] == [('mary',), ('ann',)]
            assert [w for _, w in ent] == [1.0, 0.5]
            assert repo.fallback_reason is None
            _, control = repo.search(scope, 'Ann Mary', 'l2', 2)
            assert [w for _, w in control] == [1.0, 1.0]
        state = session.get(MemsLexicalState, 1)
        state.status = 'preparing'
        session.flush()
        repo = SqlLexicalRepository(session)
        assert repo.search(scope, 'Ann Mary', 'l2', 2, discount_entities=True)[1] == ent
        assert repo.fallback_reason
