from __future__ import annotations

import asyncio
import uuid
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlmodel import Session

from mems.config import settings
from mems.domain.identity import MemoryIdentity
from mems.infrastructure.persistence.lexical import (
    SqlLexicalRepository,
    sync_projection,
)
from mems.infrastructure.persistence.models import (
    MemsL1Episodic,
    MemsL2Event,
)
from mems.interfaces.api import dependencies


def seed(session, identity, content):
    row = MemsL1Episodic(tenant_id=identity.tenant_id, user_id=identity.user_id,
        agent_id=identity.agent_id, namespace=identity.namespace_key, content=content, vector_id=str(uuid.uuid4()))
    session.add(row)
    session.flush()
    sync_projection(session, "l1", row)
    return row


def test_hot_only_and_exact_text_dedup(test_app):
    app, _, store, _ = test_app
    identity = MemoryIdentity(agent_id="hot_only")
    for sid, content in [("a", "Rust in a"), ("b", "Rust in b"), ("c", "Rust in a")]:
        asyncio.run(store.write(None, None, identity.agent_id, sid, [], content,
            namespace=identity.namespace_key))
    with TestClient(app) as client:
        response = client.post("/v1/memories/search", json={"agent_id": identity.agent_id, "query": "Rust", "top_k": 10})
    assert response.status_code == 200
    items = response.json()["results"]
    assert {item["source"] for item in items} == {"l0_hot"}
    assert {item["content"] for item in items} == {"Rust in a", "Rust in b"}
    assert len(items) == 2


def test_l1_only_budget_and_api_bounds(test_app, monkeypatch):
    app, engine, store, _ = test_app
    identity = MemoryIdentity(agent_id="budget")
    monkeypatch.setattr(settings, "QUERY_RETRIEVAL_MODE", "l1_hybrid")
    monkeypatch.setattr(settings, "QUERY_MAX_CONTEXT_CHARS", 6)
    with Session(engine) as session:
        seed(session, identity, "rust rust long")
        seed(session, identity, "rust")
        seed(session, identity, "😀")
        session.commit()
    with TestClient(app) as client:
        for value in [0, -1, 32001]:
            assert client.post("/v1/memories/search", json={"agent_id": identity.agent_id, "query": "rust", "max_context_chars": value}).status_code == 422
        for extra in [{}, {"max_context_chars": None}, {"max_context_chars": 4}]:
            r = client.post("/v1/memories/search", json={"agent_id": identity.agent_id, "query": "rust", "top_k": 10, **extra})
            assert r.status_code == 200
            assert [item["content"] for item in r.json()["results"]] == ["rust"]
            assert r.json()["total"] == 1
        r = client.post("/v1/memories/search", json={"agent_id": identity.agent_id, "query": "rust", "max_context_chars": 1})
        assert r.json()["results"] == []
        assert r.json()["total"] == 0
        for top_k in [0, 101]:
            assert client.post("/v1/memories/search", json={"agent_id": identity.agent_id, "query": "rust", "top_k": top_k}).status_code == 422


def test_old_knowledge_event_time_and_full_entity(test_app, monkeypatch):
    app, engine, _, _ = test_app
    identity = MemoryIdentity(agent_id="old_knowledge")
    class UnavailableEmbedding:
        async def embed(self, texts):
            raise RuntimeError("offline")
    app.dependency_overrides[dependencies.get_embedding_port] = lambda: UnavailableEmbedding()
    with Session(engine) as session:
        old = datetime(2000, 1, 1, tzinfo=timezone.utc)
        for i in range(100):
            row = MemsL2Event(agent_id=identity.agent_id, namespace=identity.namespace_key,
                subject="Ann Lee" if i == 0 else "User", action="met", object="team",
                time_hint="Christmas 1999" if i == 0 else "later", created_at=old + timedelta(days=i))
            session.add(row)
            session.flush()
            sync_projection(session, "events", row)
        session.commit()
    with TestClient(app) as client:
        r = client.post("/v1/memories/search", json={"agent_id": identity.agent_id, "query": "Christmas 1999", "top_k": 5})
        assert r.status_code == 200
        assert "time_hint: Christmas 1999" in r.json()["results"][0]["content"]
        r = client.post("/v1/memories/search", json={"agent_id": identity.agent_id, "query": "Ann Lee", "top_k": 1})
        assert "Ann Lee" in r.json()["results"][0]["content"]


def test_one_embedding_call_legacy_vectors_orphans_and_redis_failure(test_app, monkeypatch):
    app, engine, store, vector = test_app
    identity = MemoryIdentity(agent_id="vectors")
    with Session(engine) as session:
        row = seed(session, identity, "matching Rust")
        live_id = row.vector_id
        session.commit()
    # Missing memory_type is the actual legacy L1 payload shape.
    vector.collections[f"agent_{identity.agent_id}"] = {
        str(i): {"id": str(i), "vector": [1.0], "payload": {"vector_id": str(i), "agent_id": identity.agent_id, "namespace": identity.namespace_key}}
        for i in range(70)
    }
    vector.collections[f"agent_{identity.agent_id}"][live_id] = {"id": live_id, "vector": [1.1], "payload": {"agent_id": identity.agent_id, "namespace": identity.namespace_key}}
    calls = []
    class CountEmbedding:
        async def embed(self, texts):
            calls.append(texts)
            return [[1.0]]
    async def broken_redis(*args, **kwargs):
        raise RuntimeError("redis unavailable")
    monkeypatch.setattr(store, "list_active", broken_redis)
    app.dependency_overrides[dependencies.get_embedding_port] = lambda: CountEmbedding()
    with TestClient(app) as client:
        response = client.post("/v1/memories/search", json={"agent_id": identity.agent_id, "query": "none", "top_k": 1})
    assert response.status_code == 200
    assert len(calls) == 1
    assert response.json()["results"][0]["content"] == "matching Rust"


def test_sql_errors_are_generic_and_query_logs_are_private(test_app, monkeypatch, caplog):
    app, _, _, _ = test_app
    from mems.infrastructure.persistence.lexical import SqlLexicalRepository
    def fail(*args, **kwargs):
        raise RuntimeError("sensitive-sql-identity")
    monkeypatch.setattr(SqlLexicalRepository, "search", fail)
    with TestClient(app) as client:
        r = client.post("/v1/memories/search", json={"agent_id": "sensitive-identity", "query": "sensitive-question"})
    assert r.status_code == 500
    assert r.json()["detail"] == "Internal server error"
    assert "sensitive-question" not in caplog.text
    assert "sensitive-sql-identity" not in caplog.text
    assert "sensitive-identity" not in caplog.text


def test_l2_mutations_and_source_merge_rollback(test_app):
    app, engine, _, _ = test_app
    from mems.domain.knowledge import Event, Fact, Profile, Summary
    from mems.infrastructure.persistence.lexical_validation import verify
    from mems.infrastructure.persistence.repositories import build_repositories
    identity = MemoryIdentity(agent_id="mutations")
    with Session(engine) as session:
        repos = build_repositories(session)
        common = {"agent_id": identity.agent_id, "namespace": identity.namespace_key}
        profile = repos.knowledge.save_profile(Profile(**common, category="like", key="language", value="Rust"))
        fact = repos.knowledge.save_fact(Fact(**common, subject="Ann", predicate="uses", object="Rust"))
        event = Event(**common, subject="Ann", action="met", object="team", source_l1_ids=[1])
        event.semantic_hash = event.compute_semantic_hash()
        repos.knowledge.add_event(event)
        summary = repos.knowledge.save_summary(Summary(**common, content="Ann uses Rust"))
        session.commit()
        for value in [profile, fact]:
            value.status = "superseded"
        repos.knowledge.save_profile(profile)
        repos.knowledge.save_fact(fact)
        session.commit()
        repo = SqlLexicalRepository(session, "scan")
        assert {d.kind for d, _ in repo.search(identity, "Rust", "l2", 64)[0]} == {"summaries"}
        event.source_l1_ids = [2]
        repos.knowledge.add_event(event)
        session.commit()
        docs = repo.search(identity, "Ann", "l2", 64)[0]
        assert next(d for d, _ in docs if d.kind == "events").source_ids == {1, 2}
        summary.content = "changed"
        repos.knowledge.save_summary(summary)
        session.rollback()
        assert any(d.content == "Ann uses Rust" for d, _ in repo.search(identity, "Rust", "l2", 64)[0])
    assert verify(engine)["ok"]


def test_source_mode_uses_hydrated_provenance_and_preserves_control(test_app, monkeypatch):
    from mems.infrastructure.external.vector_payload import l2_payload
    from mems.infrastructure.persistence.models import MemsL2Summary

    app, engine, _, vector = test_app
    ident = MemoryIdentity(agent_id='source-support')
    with Session(engine) as session:
        first, second = (seed(session, ident, content) for content in ['shared alpha', 'shared beta'])
        knowledge = MemsL2Summary(agent_id=ident.agent_id, namespace=ident.namespace_key,
                                  content='a derived observation', source_l1_ids=[second.id])
        session.add(knowledge)
        session.flush()
        sync_projection(session, 'summaries', knowledge)
        payload = l2_payload(record_type='summary', record_id=knowledge.id, tenant_id=None,
                             user_id=None, agent_id=ident.agent_id, namespace=ident.namespace_key,
                             content='stale text', source_l1_ids=[first.id])
        asyncio.run(vector.upsert(f'agent_{ident.agent_id}', [
            {'id': payload['vector_id'], 'vector': [1.0], 'payload': payload},
        ]))
        session.commit()
    request = {'agent_id': ident.agent_id, 'query': 'shared', 'top_k': 1}
    with TestClient(app) as client:
        for mode, expected in [('hybrid', 'shared alpha'), ('source_hybrid', 'shared beta'),
                               ('l1_hybrid', 'shared alpha')]:
            monkeypatch.setattr(settings, 'QUERY_RETRIEVAL_MODE', mode)
            result = client.post('/v1/memories/search', json=request).json()['results']
            assert [item['content'] for item in result] == [expected]


def test_subject_mode_hydrates_named_events_in_both_lexical_backends(test_app, monkeypatch):
    app, engine, _, _ = test_app
    identity = MemoryIdentity(agent_id='subject-guard')
    with Session(engine) as session:
        for name in ['Bob', 'Ann']:
            event = MemsL2Event(agent_id=identity.agent_id, namespace=identity.namespace_key,
                                subject_kind='named', subject=name, action='visited', object='Rome')
            session.add(event)
            session.flush()
            sync_projection(session, 'events', event)
        session.commit()
    with TestClient(app) as client:
        for backend in ['indexed', 'scan']:
            monkeypatch.setattr(settings, 'QUERY_LEXICAL_BACKEND', backend)
            scores = {}
            for mode in ['source_hybrid', 'protected_hybrid', 'subject_hybrid']:
                monkeypatch.setattr(settings, 'QUERY_RETRIEVAL_MODE', mode)
                response = client.post('/v1/memories/search', json={
                    'agent_id':identity.agent_id, 'query':'Ann visited Rome', 'top_k':2})
                assert response.status_code == 200
                items = response.json()['results']
                assert len(items)==2 and 'subject: Ann' in items[0]['content']
                scores[mode] = items[1]['score']
            assert scores['protected_hybrid'] == scores['source_hybrid']
            assert scores['subject_hybrid'] == scores['protected_hybrid'] * .5
