from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from mems.config import settings
from mems.domain.identity import MemoryNamespace
from mems.infrastructure.persistence.models import (
    MemsL1Episodic,
    MemsL2ConflictLog,
    MemsL2Event,
    MemsL2Fact,
    MemsL2Profile,
    MemsL2Summary,
    MemsOutbox,
)
from mems.interfaces.api import dependencies
from mems.interfaces.bootstrap import (
    build_outbox_worker,
    make_archive_service,
    make_distill_service,
)


def test_status_degrades_when_database_healthcheck_fails(test_app):
    app, _, _, _ = test_app

    class FailingHealth:
        def healthcheck(self):
            raise RuntimeError("database unavailable")

    app.dependency_overrides[dependencies.get_database_health] = lambda: FailingHealth()
    with TestClient(app) as client:
        response = client.get("/v1/mems/status")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "unhealthy"
    assert body["checks"]["database"]["status"] == "unhealthy"
    assert body["pipeline"]["pending_distill"] is None
    assert body["pipeline"]["recent_failures"] is None
    assert body["pipeline"]["profile_items"] is None


def test_status_counts_recent_dead_letters(test_app):
    app, engine, _, _ = test_app
    now = datetime.now(timezone.utc)
    with Session(engine) as session:
        session.add(
            MemsOutbox(
                event_type="vector_sync",
                aggregate_id="dead-recent",
                status="dead",
                dead=True,
                dead_at=now,
            )
        )
        session.add(
            MemsOutbox(
                event_type="vector_sync",
                aggregate_id="dead-old",
                status="dead",
                dead=True,
                dead_at=now - timedelta(hours=25),
            )
        )
        session.add(
            MemsOutbox(
                event_type="vector_sync",
                aggregate_id="retry-pending",
                status="pending",
                last_error="transient",
            )
        )
        session.commit()
    with TestClient(app) as client:
        response = client.get("/v1/mems/status")
    assert response.status_code == 200
    assert response.json()["pipeline"]["recent_failures"] == 1


def test_l0_failure_does_not_rollback_l1(test_app, monkeypatch):
    app, engine, store, _ = test_app

    async def fail_append(**kwargs):
        raise RuntimeError("Redis unavailable")

    monkeypatch.setattr(store, "append_messages", fail_append)
    with TestClient(app) as client:
        response = client.post(
            "/v1/memories",
            json={"agent_id": "agent_l0_down", "content": "A durable backend memory."},
        )
    assert response.status_code == 201
    assert response.json()["persisted_to_l1"] is True
    assert response.json()["hot_cache_written"] is False
    assert response.json()["appended_count"] == 0
    with Session(engine) as session:
        assert session.exec(select(MemsL1Episodic)).one().content == "A durable backend memory."


def test_sql_failure_never_writes_l0(test_app, monkeypatch):
    app, _, store, _ = test_app
    calls = 0

    class FailingEpisodicRepository:
        def add(self, memory):
            raise RuntimeError("database unavailable")

    async def track_append(**kwargs):
        nonlocal calls
        calls += 1

    app.dependency_overrides[dependencies.get_episodic_repository] = FailingEpisodicRepository
    monkeypatch.setattr(store, "append_messages", track_append)
    with TestClient(app) as client:
        response = client.post(
            "/v1/memories",
            json={"agent_id": "agent_sql_down", "content": "A memory that must not enter L0."},
        )
    assert response.status_code == 500
    assert calls == 0


def test_memory_pipeline_end_to_end(test_app, tmp_path, monkeypatch):
    """Verify the core write, search, archive, and distill pipeline.

    验证核心写入、检索、归档与蒸馏流水线。
    """
    app, engine, _, vector_service = test_app
    monkeypatch.setattr(settings, "ARCHIVE_STORAGE_PATH", str(tmp_path / "l3"))

    with TestClient(app) as client:
        health = client.get("/v1/mems/health")
        assert health.status_code == 200
        assert health.json()["status"] == "healthy"

        monitor = client.get("/v1/mems/status")
        assert monitor.status_code == 200
        assert monitor.json()["status"] == "healthy"

        write = client.post(
            "/v1/memories",
            json={
                "agent_id": "agent_test",
                "session_id": "session_test",
                "messages": [
                    {
                        "role": "user",
                        "content": "I like Python and long term memory systems.",
                    },
                    {"role": "assistant", "content": "Got it."},
                ],
            },
        )
        assert write.status_code == 201
        assert write.json()["persisted_to_l1"] is True

        worker = build_outbox_worker()
        asyncio.run(worker.run_once())

        search_before = client.post(
            "/v1/memories/search",
            json={"agent_id": "agent_test", "query": "Python", "top_k": 5},
        )
        assert search_before.status_code == 200
        before_results = search_before.json()["results"]
        assert any(item["source"] == "l1_episodic" for item in before_results)

    with Session(engine) as session:
        record = session.exec(
            select(MemsL1Episodic).where(MemsL1Episodic.agent_id == "agent_test")
        ).first()
        assert record is not None
        assert record.is_archived is False
        assert record.is_distilled is False
        record.created_at = datetime.now(timezone.utc) - timedelta(days=45)
        session.add(record)
        session.commit()

    with TestClient(app) as client:
        monitor_before_archive = client.get("/v1/mems/status")
        assert monitor_before_archive.status_code == 200
        assert monitor_before_archive.json()["pipeline"]["pending_archive"] == 1

    with Session(engine) as session:
        distill_service = asyncio.run(make_distill_service(session))
        distill_result = asyncio.run(
            distill_service.distill(
                agent_id="agent_test", batch_size=10, force=False
            )
        )
        assert distill_result.success is True
        assert distill_result.distilled_count == 1
        assert distill_result.l2_created >= 1

    with Session(engine) as session:
        archive_result = asyncio.run(
            make_archive_service(session).archive(
                agent_id="agent_test",
                tenant_id=None,
                user_id=None,
                namespace=MemoryNamespace.build(
                    tenant_id=None, user_id=None, agent_id="agent_test"
                ).key,
                days=30,
            )
        )
        assert archive_result.success is True
        assert archive_result.archived_count == 1

    with Session(engine) as session:
        record = session.exec(
            select(MemsL1Episodic).where(MemsL1Episodic.agent_id == "agent_test")
        ).first()
        assert record is not None
        assert record.is_archived is True

    with TestClient(app) as client:
        search_after_archive = client.post(
            "/v1/memories/search",
            json={"agent_id": "agent_test", "query": "Python", "top_k": 5},
        )
        assert search_after_archive.status_code == 200
        after_archive_results = search_after_archive.json()["results"]
        assert all(item["source"] != "l1_episodic" for item in after_archive_results)

        monitor_after_archive = client.get("/v1/mems/status")
        assert monitor_after_archive.status_code == 200
        assert monitor_after_archive.json()["pipeline"]["pending_archive"] == 0

    with Session(engine) as session:
        l1_record = session.exec(
            select(MemsL1Episodic).where(MemsL1Episodic.agent_id == "agent_test")
        ).first()
        profile_items = session.exec(
            select(MemsL2Profile).where(MemsL2Profile.agent_id == "agent_test")
        ).all()
        fact_items = session.exec(
            select(MemsL2Fact).where(MemsL2Fact.agent_id == "agent_test")
        ).all()
        event_items = session.exec(
            select(MemsL2Event).where(MemsL2Event.agent_id == "agent_test")
        ).all()
        summary_items = session.exec(
            select(MemsL2Summary).where(MemsL2Summary.agent_id == "agent_test")
        ).all()
        conflict_items = session.exec(
            select(MemsL2ConflictLog).where(MemsL2ConflictLog.agent_id == "agent_test")
        ).all()
        assert l1_record is not None
        assert l1_record.is_distilled is True
        assert len(profile_items) >= 1
        assert len(fact_items) >= 1
        assert len(event_items) >= 1
        assert len(summary_items) >= 1
        assert summary_items[0].vector_id is not None
        assert len(conflict_items) == 0

    with TestClient(app) as client:
        search_after_distill = client.post(
            "/v1/memories/search",
            json={"agent_id": "agent_test", "query": "Python preference", "top_k": 5},
        )
        assert search_after_distill.status_code == 200
        distilled_results = search_after_distill.json()["results"]
        assert any(item["source"] == "l2_profile" for item in distilled_results)
        assert any(item["source"] == "l2_fact" for item in distilled_results)
        assert distilled_results[0]["source"] in {"l2_profile", "l2_fact"}

        summary_search = client.post(
            "/v1/memories/search",
            json={
                "agent_id": "agent_test",
                "query": "long term summary of recent focus",
                "top_k": 5,
            },
        )
        assert summary_search.status_code == 200
        summary_results = summary_search.json()["results"]
        assert any(item["source"] == "l2_summary" for item in summary_results)
        assert summary_results[0]["source"] == "l2_summary"

        monitor_after_distill = client.get("/v1/mems/status")
        assert monitor_after_distill.status_code == 200
        pipeline = monitor_after_distill.json()["pipeline"]
        assert pipeline["pending_distill"] == 0
        assert pipeline["profile_items"] >= 1
        assert pipeline["fact_items"] >= 1
        assert pipeline["summary_items"] >= 1
        assert pipeline["conflict_count"] == 0
        assert pipeline["stale_profile_items"] == 0
        assert pipeline["stale_fact_items"] == 0
        assert pipeline["stale_summary_items"] == 0

    assert "agent_agent_test" in vector_service.collections


def test_write_memory_keeps_l1_record_when_vector_sync_fails(
    test_app, monkeypatch: pytest.MonkeyPatch
):
    """Ensure SQL persistence succeeds even when vector sync fails.

    确保向量同步失败时，SQL 主记录仍然成功持久化。
    """
    app, engine, _, _ = test_app

    class FailingVectorService:
        async def upsert_episodic(self, collection_name: str, memory, vector):
            raise RuntimeError("vector unavailable")

    async def get_failing_vector_service():
        return FailingVectorService()

    monkeypatch.setattr(
        "mems.interfaces.bootstrap.get_vector_service", get_failing_vector_service
    )

    with TestClient(app) as client:
        response = client.post(
            "/v1/memories",
            json={
                "agent_id": "agent_vector_fail",
                "session_id": "session_vector_fail",
                "messages": [{"role": "user", "content": "remember this"}],
            },
        )

    assert response.status_code == 201
    assert response.json()["persisted_to_l1"] is True

    worker = build_outbox_worker()
    asyncio.run(worker.run_once())

    with Session(engine) as session:
        record = session.exec(
            select(MemsL1Episodic).where(MemsL1Episodic.agent_id == "agent_vector_fail")
        ).first()
        assert record is not None
        assert record.vector_status == "failed"
        assert "vector unavailable" in (record.last_sync_error or "")


def test_vector_upsert_false_keeps_outbox_event_pending(test_app, monkeypatch):
    app, engine, _, _ = test_app

    class FalseVectorService:
        async def upsert_episodic(self, collection_name, memory, vector):
            return False

        async def upsert_summary(self, collection_name, summary, vector):
            return False

    async def get_false_vector_service():
        return FalseVectorService()

    monkeypatch.setattr(
        "mems.interfaces.bootstrap.get_vector_service", get_false_vector_service
    )

    with TestClient(app) as client:
        response = client.post(
            "/v1/memories",
            json={"agent_id": "agent_vector_false", "content": "remember this"},
        )
        assert response.status_code == 201

    asyncio.run(build_outbox_worker().run_once())

    with Session(engine) as session:
        event = session.exec(
            select(MemsOutbox).where(MemsOutbox.event_type == "vector_sync")
        ).one()
        record = session.exec(
            select(MemsL1Episodic).where(MemsL1Episodic.agent_id == "agent_vector_false")
        ).one()
        assert event.status == "pending"
        assert event.attempts == 1
        assert record.vector_status == "failed"
        assert "upsert returned false" in (record.last_sync_error or "")


def test_distill_reconciliation_supersedes_profile_value(test_app):
    """Verify newer profile values supersede older active values.

    验证较新的画像值会覆盖较旧的活跃值。
    """
    _, engine, _, _ = test_app
    namespace = MemoryNamespace.build(
        tenant_id=None, user_id=None, agent_id="agent_conflict"
    ).key

    with Session(engine) as session:
        session.add(
            MemsL1Episodic(
                agent_id="agent_conflict",
                namespace=namespace,
                session_id="session_a",
                content="user: I like Python.",
                vector_id="vec_python",
                importance_score=0.8,
            )
        )
        session.add(
            MemsL1Episodic(
                agent_id="agent_conflict",
                namespace=namespace,
                session_id="session_b",
                content="user: I prefer Rust now.",
                vector_id="vec_rust",
                importance_score=0.8,
            )
        )
        session.commit()

    with Session(engine) as session:
        distill_service = asyncio.run(make_distill_service(session))
        result = asyncio.run(
            distill_service.distill(
                agent_id="agent_conflict", batch_size=10, force=False
            )
        )
        assert result.success is True
        assert result.distilled_count == 2

    with Session(engine) as session:
        profile_items = session.exec(
            select(MemsL2Profile).where(
                MemsL2Profile.agent_id == "agent_conflict",
                MemsL2Profile.key == "technology",
            )
        ).all()
        active_profiles = [item for item in profile_items if item.status == "active"]
        conflict_logs = session.exec(
            select(MemsL2ConflictLog).where(
                MemsL2ConflictLog.agent_id == "agent_conflict"
            )
        ).all()

        assert len(profile_items) == 2
        assert len(active_profiles) == 1
        assert active_profiles[0].value == "Rust"
        assert active_profiles[0].version == 2
        assert len(conflict_logs) >= 1


def test_write_persists_l1_messages_json(test_app):
    """Cover write endpoint behavior and structured L1 source messages.

    覆盖写入接口行为和 L1 结构化来源消息。
    """
    app, engine, redis_service, _ = test_app

    with TestClient(app) as client:
        turns = client.post(
            "/v1/memories",
            json={
                "agent_id": "agent_chat",
                "session_id": "session_chat",
                "messages": [
                    {"role": "user", "content": "Remember that I like Rust."},
                    {"role": "assistant", "content": "Got it, you like Rust."},
                ],
            },
        )
        assert turns.status_code == 201
        turns_json = turns.json()
        assert turns_json["persisted_to_l1"] is True
        assert turns_json["messages"][0]["role"] == "user"
        assert "Rust" in turns_json["content"]

    with Session(engine) as session:
        l1_record = session.exec(
            select(MemsL1Episodic).where(MemsL1Episodic.agent_id == "agent_chat")
        ).first()
        assert l1_record is not None
        assert l1_record.messages_json[0]["role"] == "user"
        assert "Rust" in l1_record.content

    namespace = MemoryNamespace.build(
        tenant_id=None, user_id=None, agent_id="agent_chat"
    ).key
    l0 = asyncio.run(
        redis_service.read("agent_chat", "session_chat", namespace=namespace)
    )
    assert l0 is not None
    assert "Rust" in (l0.content or "")

    with Session(engine) as session:
        session_records = session.exec(
            select(MemsL1Episodic).where(
                MemsL1Episodic.agent_id == "agent_chat",
                MemsL1Episodic.session_id == "session_chat",
            )
        ).all()
        assert len(session_records) == 1


def test_context_endpoint_is_not_exposed(test_app):
    """Verify Mems no longer exposes context assembly.

    验证 Mems 不再暴露上下文组装接口。
    """
    app, _, _, _ = test_app

    with TestClient(app) as client:
        context = client.get(
            "/v1/mems/context",
            params={"agent_id": "agent_history", "session_id": "session_history"},
        )
        assert context.status_code == 404


def test_identity_fields_isolate_multi_user_memory(test_app):
    """Verify tenant, user, and namespace isolate memory visibility.

    验证 tenant、user 与 namespace 字段能够隔离记忆可见性。
    """
    app, engine, redis_service, _ = test_app

    with TestClient(app) as client:
        user_a = client.post(
            "/v1/memories",
            json={
                "tenant_id": "tenant_1",
                "user_id": "user_a",
                "agent_id": "support_agent",
                "session_id": "session_shared",
                "namespace": ["projects", "prj_test"],
                "messages": [
                    {"role": "user", "content": "Remember I like Python."},
                    {"role": "assistant", "content": "Got it for user A."},
                ],
            },
        )
        user_b = client.post(
            "/v1/memories",
            json={
                "tenant_id": "tenant_1",
                "user_id": "user_b",
                "agent_id": "support_agent",
                "session_id": "session_shared",
                "namespace": ["projects", "prj_test"],
                "messages": [
                    {"role": "user", "content": "Remember I like Rust."},
                    {"role": "assistant", "content": "Got it for user B."},
                ],
            },
        )
        assert user_a.status_code == 201
        assert user_b.status_code == 201

        search_a = client.post(
            "/v1/memories/search",
            json={
                "tenant_id": "tenant_1",
                "user_id": "user_a",
                "agent_id": "support_agent",
                "namespace": ["projects", "prj_test"],
                "query": "Python",
                "top_k": 5,
            },
        )
        search_b = client.post(
            "/v1/memories/search",
            json={
                "tenant_id": "tenant_1",
                "user_id": "user_b",
                "agent_id": "support_agent",
                "namespace": ["projects", "prj_test"],
                "query": "Rust",
                "top_k": 5,
            },
        )
        assert search_a.status_code == 200
        assert search_b.status_code == 200
        assert any("Python" in item["content"] for item in search_a.json()["results"])
        assert all("Rust" not in item["content"] for item in search_a.json()["results"])
        assert any("Rust" in item["content"] for item in search_b.json()["results"])
        assert all(
            "Python" not in item["content"] for item in search_b.json()["results"]
        )

    with Session(engine) as session:
        records = session.exec(
            select(MemsL1Episodic).where(MemsL1Episodic.agent_id == "support_agent")
        ).all()
        assert len(records) == 2
        assert {record.user_id for record in records} == {"user_a", "user_b"}
        assert {record.namespace for record in records} == {
            MemoryNamespace.build(
                tenant_id="tenant_1",
                user_id=user_id,
                agent_id="support_agent",
                path=("projects", "prj_test"),
            ).key
            for user_id in ("user_a", "user_b")
        }

    assert (
        redis_service._store.get(
            (
                "tenant_1",
                "user_a",
                MemoryNamespace.build(
                    tenant_id="tenant_1",
                    user_id="user_a",
                    agent_id="support_agent",
                    path=("projects", "prj_test"),
                ).key,
                "support_agent",
                "session_shared",
            )
        )
        is not None
    )
    assert (
        redis_service._store.get(
            (
                "tenant_1",
                "user_b",
                MemoryNamespace.build(
                    tenant_id="tenant_1",
                    user_id="user_b",
                    agent_id="support_agent",
                    path=("projects", "prj_test"),
                ).key,
                "support_agent",
                "session_shared",
            )
        )
        is not None
    )
