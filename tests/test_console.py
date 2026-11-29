from __future__ import annotations

import asyncio
import base64
import json
import logging
from datetime import datetime, timedelta, timezone
from urllib.parse import quote
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlmodel import Session

from mems.config import settings
from mems.domain.identity import MemoryNamespace
from mems.infrastructure.external.observability import RequestContextMiddleware
from mems.infrastructure.persistence.models import (
    MemsL1Episodic,
    MemsL2Fact,
    MemsL2ProfileItem,
    MemsL2Summary,
    MemsL3Archive,
    MemsOutbox,
)
from mems.interfaces.api import dependencies
from mems.interfaces.api.console_dependencies import get_console_repository
from mems.interfaces.api.console_static import ConsoleStaticFiles
from mems.interfaces.bootstrap import build_outbox_worker


@pytest.fixture
def console_app(test_app, monkeypatch):
    monkeypatch.setattr(settings, "CONSOLE_ENABLED", True)
    monkeypatch.setattr(settings, "CONSOLE_TENANT_ID", "org-a")
    monkeypatch.setattr(settings, "CONSOLE_ACCESS_TOKEN", SecretStr(""))
    monkeypatch.setattr(settings, "APP_ENV", "test")
    return test_app


def seed(engine, *, tenant="org-a", user="alice", agent="support", path=(), archived=False):
    namespace = MemoryNamespace.build(tenant_id=tenant, user_id=user, agent_id=agent, path=path).key
    now = datetime.now(timezone.utc)
    identity = dict(tenant_id=tenant, user_id=user, agent_id=agent, namespace=namespace)
    with Session(engine) as session:
        memory = MemsL1Episodic(
            **identity,
            content="PRIVATE L1 ORIGINAL",
            messages_json=[{"content": "PRIVATE MESSAGE"}],
            vector_id=uuid4().hex,
            created_at=now - timedelta(days=40) if archived else now,
            is_archived=archived,
            is_distilled=archived,
        )
        session.add(memory)
        session.flush()
        source_id = memory.id
        session.add(
            MemsL2Summary(
                **identity,
                content=f"L2 summary {tenant}/{user}/{path}",
                source_l1_ids=[source_id],
                last_verified_at=now,
            )
        )
        session.add(
            MemsL2ProfileItem(
                **identity,
                category="preference",
                key="language",
                value="Chinese",
                source_l1_ids=[source_id],
                version=3,
            )
        )
        session.add(
            MemsL2Fact(
                **identity, subject="PRIVATE FACT", predicate="is", object="not in default response"
            )
        )
        event = MemsOutbox(
            **identity,
            event_type="vector_sync",
            aggregate_id="PRIVATE CANONICAL " + namespace,
            payload={"content": "PRIVATE PAYLOAD"},
            status="pending",
            attempts=2,
            last_error="PRIVATE ERROR /server/archive.jsonl secret=abc",
        )
        session.add(event)
        batch = MemsL3Archive(
            **identity,
            time_period="2026-11",
            summary_text="PRIVATE ARCHIVE SUMMARY",
            file_path="/server/private/archive.jsonl",
            record_count=7,
        )
        session.add(batch)
        session.commit()
        return {"source": source_id, "event": event.id, "archive": batch.id, "namespace": namespace}


def test_console_contract_and_privacy(console_app):
    app, engine, _, _ = console_app
    own = seed(engine)
    other = seed(engine, tenant="org-b")
    with TestClient(app) as client:
        for endpoint in ("overview", "agents", "pipeline", "archives", "outbox-events", "services"):
            response = client.get("/v1/console/" + endpoint)
            assert response.status_code == 200, response.text
            assert response.headers["cache-control"] == "no-store"
            assert response.json()["organization_id"] == "org-a"
            assert response.json()["all_tenants"] is False
            assert response.json()["generated_at"]
            assert response.json()["checks"]["database"]["status"] == "healthy", response.text
            assert "org-b" not in response.text
            for private in (
                "PRIVATE",
                "file_path",
                "messages_json",
                'last_error"',
                'payload"',
                "sort_key",
            ):
                assert private not in response.text
        overview = client.get("/v1/console/overview").json()
        assert overview["memory_counts"]["l1_total"] == 1
        assert overview["knowledge_counts"] == {"profile": 1, "fact": 1, "event": 0, "summary": 1}
        assert overview["layers"][0]["total"] is None
        agents = client.get("/v1/console/agents").json()["items"]
        assert len(agents) == 1
        assert agents[0]["l1_count"] == 1
        assert agents[0]["source_count"] == 1
        assert agents[0]["summary"] == "L2 summary org-a/alice/()"
        assert agents[0]["version"] == 3
        knowledge = client.get(
            "/v1/console/agents/support/knowledge", params={"user_id": "alice"}
        ).json()
        assert len(knowledge["items"]) == 1
        assert knowledge["items"][0]["kind"] == "summary"
        assert knowledge["items"][0]["source_l1_ids"] == [own["source"]]
        assert knowledge["items"][0]["version"] is None  # Summary has no version column.
        assert client.get("/v1/console/outbox-events/" + str(other["event"])).status_code == 404
        detail = client.get("/v1/console/outbox-events/" + str(own["event"])).json()
        assert detail["last_error_category"] == "processing_failed"
        assert detail["aggregate_id"].startswith("ref:")
        assert "PRIVATE" not in str(detail)


def test_console_identity_and_namespace_are_exact(console_app):
    app, engine, _, _ = console_app
    default = seed(engine)
    project = seed(engine, path=("projects", "demo"))
    seed(engine, path=("projects", "demo", "child"))
    seed(engine, user="bob")
    tenantless = seed(engine, tenant=None)
    no_user = seed(engine, user=None)
    with TestClient(app) as client:
        base = "/v1/console/agents/support/knowledge"
        assert client.get(base).json()["items"][0]["source_l1_ids"] == [no_user["source"]]
        assert client.get(base, params={"user_id": "alice"}).json()["items"][0][
            "source_l1_ids"
        ] == [default["source"]]
        params = [("user_id", "alice"), ("namespace", "projects"), ("namespace", "demo")]
        items = client.get(base, params=params).json()["items"]
        assert len(items) == 1
        assert items[0]["source_l1_ids"] == [project["source"]]
        assert tenantless["source"] not in [
            source for item in items for source in item["source_l1_ids"]
        ]
        for endpoint in ("overview", "pipeline", "archives", "outbox-events"):
            response = client.get(
                "/v1/console/" + endpoint, params=[("agent_id", "support"), *params]
            )
            assert response.status_code == 200
            if endpoint in ("archives", "outbox-events"):
                assert len(response.json()["items"]) == 1
            else:
                assert response.json()["memory_counts"]["l1_total"] == 1
        assert client.get("/v1/console/agents", params={"tenant_id": "org-b"}).status_code == 403
        assert (
            client.get("/v1/console/pipeline", params={"namespace": "projects"}).status_code == 422
        )
        assert client.get(base, params={"user_id": "alice", "namespace": " "}).status_code == 422


def test_console_pagination_and_invalid_cursors(console_app):
    app, engine, _, _ = console_app
    seed(engine, agent="a")
    seed(engine, agent="a", user="bob")
    seed(engine, agent="a", path=("projects", "demo"))
    seed(engine, agent="a", user=None)
    seed(engine, agent="a", user="")
    seed(engine, agent="b")
    with TestClient(app) as client:
        for endpoint in ("agents", "archives", "outbox-events"):
            seen = []
            cursor = None
            for _ in range(8):
                params = {"limit": 1, **({"cursor": cursor} if cursor else {})}
                page = client.get("/v1/console/" + endpoint, params=params).json()
                assert page["checks"]["database"]["status"] == "healthy", page
                seen.extend([item.get("key", item.get("id")) for item in page["items"]])
                cursor = page["next_cursor"]
                if cursor is None:
                    break
            assert len(seen) == len(set(seen)) == 6
        page = client.get("/v1/console/agents", params={"limit": 1}).json()
        cursor = page["next_cursor"]
        decoded = json.loads(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))
        assert json.loads(decoded["key"][0]) == "org-a"
        assert json.loads(decoded["key"][2]) is None
        assert json.loads(decoded["key"][3]) == []
        assert "memories" not in str(decoded)
        assert (
            client.get(
                "/v1/console/agents", params={"cursor": page["next_cursor"], "query": "b"}
            ).status_code
            == 422
        )
        for endpoint in ("agents", "archives", "outbox-events", "agents/a/knowledge"):
            for params in ({"cursor": "bad!!!"}, {"limit": 0}, {"limit": 101}):
                assert client.get("/v1/console/" + endpoint, params=params).status_code == 422


def test_console_authentication_and_disabled_routes(console_app, monkeypatch):
    app, _, _, _ = console_app
    monkeypatch.setattr(settings, "CONSOLE_ACCESS_TOKEN", SecretStr("console-test-token"))
    with TestClient(app) as client:
        assert client.get("/v1/console/overview").status_code == 401
        assert (
            client.get(
                "/v1/console/services", headers={"Authorization": "Bearer wrong"}
            ).status_code
            == 401
        )
        assert (
            client.get(
                "/v1/console/services", headers={"Authorization": "Bearer console-test-token"}
            ).status_code
            == 200
        )
        monkeypatch.setattr(settings, "APP_ENV", "production")
        monkeypatch.setattr(settings, "CONSOLE_ACCESS_TOKEN", SecretStr(""))
        assert client.get("/v1/console/overview").status_code == 503
        monkeypatch.setattr(settings, "CONSOLE_ENABLED", False)
        assert client.get("/v1/console/overview").status_code == 404


def test_console_database_degrades_without_leaking_errors(console_app):
    app, _, _, _ = console_app

    class FailingHealth:
        def healthcheck(self):
            raise RuntimeError("PRIVATE database credentials")

    class NoReads:
        def __getattr__(self, name):
            pytest.fail("SQL reads must be skipped on a failed healthcheck: " + name)

    app.dependency_overrides[dependencies.get_database_health] = FailingHealth
    app.dependency_overrides[get_console_repository] = NoReads
    with TestClient(app) as client:
        for endpoint in (
            "overview",
            "agents",
            "archives",
            "pipeline",
            "outbox-events",
            "services",
            "agents/support/knowledge",
        ):
            response = client.get("/v1/console/" + endpoint)
            assert response.status_code == 200
            assert response.json()["status"] == "degraded"
            assert "PRIVATE" not in response.text
            if endpoint in ("overview", "pipeline"):
                assert response.json()["memory_counts"]["l1_total"] is None
        assert client.get("/v1/console/outbox-events/1").status_code == 503


def test_console_agent_identifiers_and_archive_dates(console_app):
    app, engine, _, _ = console_app
    seed(engine, agent="support/中文 agent")
    with TestClient(app) as client:
        response = client.get(
            "/v1/console/agents/" + quote("support/中文 agent", safe="") + "/knowledge",
            params={"user_id": "alice"},
        )
        assert response.status_code == 200
        assert len(response.json()["items"]) == 1
        assert (
            client.get(
                "/v1/console/archives",
                params={"start_date": "2026-11-30", "end_date": "2026-11-01"},
            ).status_code
            == 422
        )
        assert (
            client.get(
                "/v1/console/archives",
                params={"start_date": "2000-01-01", "end_date": "2000-01-02"},
            ).json()["items"]
            == []
        )
        assert client.post("/v1/console/pipeline").status_code == 405


def test_console_observes_the_real_write_and_distill_pipeline(console_app):
    app, _, _, _ = console_app
    with TestClient(app) as client:
        write = client.post(
            "/v1/mems/write",
            json={
                "tenant_id": "org-a",
                "user_id": "alice",
                "agent_id": "support",
                "content": "I like Python",
                "importance_score": 0.9,
            },
        )
        assert write.status_code == 200
        source = write.json()["l1_id"]
        before = client.get("/v1/console/overview").json()
        assert before["memory_counts"]["l1_total"] == 1
        assert before["memory_counts"]["pending_vector"] == 1
        assert before["outbox_counts"]["distill_agent"]["pending"] == 1
        asyncio.run(build_outbox_worker().run_once())
        after = client.get("/v1/console/overview").json()
        assert after["memory_counts"]["pending_distill"] == 0
        assert after["knowledge_counts"]["summary"] == 1
        knowledge = client.get(
            "/v1/console/agents/support/knowledge", params={"user_id": "alice"}
        ).json()
        assert knowledge["items"][0]["source_l1_ids"] == [source]
        assert "payload" not in str(knowledge)


def test_unset_tenant_observes_all_tenants_and_global_events(console_app, monkeypatch):
    app, engine, _, _ = console_app
    own = seed(engine)
    other = seed(engine, tenant="org-b")
    unassigned = seed(engine, tenant=None)
    with Session(engine) as session:
        global_event = MemsOutbox(event_type="distill_due", aggregate_id="global")
        session.add(global_event)
        session.commit()
        global_id = global_event.id
    monkeypatch.setattr(settings, "CONSOLE_TENANT_ID", None)
    with TestClient(app) as client:
        overview = client.get("/v1/console/overview").json()
        assert overview["memory_counts"]["l1_total"] == 3
        assert overview["organization_id"] is None
        assert overview["all_tenants"] is True
        assert overview["knowledge_counts"]["summary"] == 3
        assert overview["outbox_counts"]["distill_due"]["pending"] == 1
        assert {item["tenant_id"] for item in overview["traces"]} == {None, "org-a", "org-b"}
        for endpoint in ("agents", "archives", "outbox-events"):
            data = client.get("/v1/console/" + endpoint).json()
            assert data["all_tenants"] is True
            assert len(data["items"]) == (4 if endpoint == "outbox-events" else 3)
        assert client.get("/v1/console/services").json()["all_tenants"] is True
        assert client.get("/v1/console/outbox-events/" + str(global_id)).status_code == 200
        for params, selected in (
            ({"tenant_id": "org-a"}, own),
            ({"tenant_id": "org-b"}, other),
            ({"tenant_is_null": True}, unassigned),
        ):
            data = client.get("/v1/console/overview", params=params).json()
            assert data["all_tenants"] is False
            assert data["memory_counts"]["l1_total"] == 1
            assert "distill_due" not in data["outbox_counts"]
            events = client.get("/v1/console/outbox-events", params=params).json()
            assert [item["id"] for item in events["items"]] == [selected["event"]]
            assert (
                client.get("/v1/console/outbox-events/" + str(global_id), params=params).status_code
                == 404
            )


def test_global_agent_identity_and_cursor_include_tenant(console_app, monkeypatch):
    app, engine, _, _ = console_app
    sources = {}
    for tenant in (None, "org-a", "org-b"):
        sources[tenant] = seed(engine, tenant=tenant)
        seed(engine, tenant=tenant, path=("projects", "demo"))
    monkeypatch.setattr(settings, "CONSOLE_TENANT_ID", None)
    with TestClient(app) as client:
        seen = []
        cursor = None
        first_cursor = None
        for _ in range(8):
            params = {"limit": 1, **({"cursor": cursor} if cursor else {})}
            page = client.get("/v1/console/agents", params=params).json()
            assert page["checks"]["database"]["status"] == "healthy", page
            seen.extend(item["key"] for item in page["items"])
            cursor = page["next_cursor"]
            first_cursor = first_cursor or cursor
            if cursor is None:
                break
        assert len(seen) == len(set(seen)) == 6
        assert (
            client.get(
                "/v1/console/agents", params={"cursor": first_cursor, "tenant_id": "org-a"}
            ).status_code
            == 422
        )
        for tenant, source in sources.items():
            params = {"tenant_id": tenant} if tenant is not None else {"tenant_is_null": True}
            params["user_id"] = "alice"
            knowledge = client.get("/v1/console/agents/support/knowledge", params=params)
            assert knowledge.status_code == 200
            assert [item["source_l1_ids"] for item in knowledge.json()["items"]] == [
                [source["source"]]
            ]
            pipeline = client.get(
                "/v1/console/pipeline", params={"agent_id": "support", **params}
            ).json()
            assert pipeline["memory_counts"]["l1_total"] == 1
        assert client.get("/v1/console/agents/support/knowledge").status_code == 422
        assert (
            client.get(
                "/v1/console/overview", params={"tenant_id": "org-a", "tenant_is_null": True}
            ).status_code
            == 422
        )
        monkeypatch.setattr(settings, "CONSOLE_TENANT_ID", "org-a")
        assert client.get("/v1/console/agents", params={"tenant_is_null": True}).status_code == 403
        assert client.get("/v1/console/agents", params={"tenant_id": "org-b"}).status_code == 403


def test_knowledge_pagination_profiles_and_l2_only_agents(console_app):
    app, engine, _, _ = console_app
    own = seed(engine)
    identity = dict(
        tenant_id="org-a", user_id="alice", agent_id="support", namespace=own["namespace"]
    )
    with Session(engine) as session:
        for index in range(3):
            session.add(MemsL2Summary(**identity, content=f"summary {index}"))
        session.add(
            MemsL2ProfileItem(
                **identity,
                category="preference",
                key="language",
                value="OLD PRIVATE PROFILE",
                status="superseded",
                version=2,
            )
        )
        session.add(
            MemsL2Summary(
                tenant_id="org-a", agent_id="knowledge-only", content="Archive-derived summary"
            )
        )
        session.commit()
    with TestClient(app) as client:
        base = "/v1/console/agents/support/knowledge"
        first = client.get(base, params={"user_id": "alice", "limit": 2}).json()
        second = client.get(
            base, params={"user_id": "alice", "limit": 2, "cursor": first["next_cursor"]}
        ).json()
        assert len({item["id"] for item in first["items"] + second["items"]}) == 4
        assert second["next_cursor"] is None
        profile = client.get(base, params={"user_id": "alice", "type": "profile"}).json()
        assert len(profile["items"]) == 1
        assert profile["items"][0]["version"] == 3
        assert "OLD PRIVATE PROFILE" not in str(profile)
        assert (
            client.get(
                base, params={"user_id": "alice", "type": "profile", "cursor": first["next_cursor"]}
            ).status_code
            == 422
        )
        assert {item["agent_id"] for item in client.get("/v1/console/agents").json()["items"]} == {
            "support",
            "knowledge-only",
        }
        assert client.get("/v1/console/agents", params={"query": "%"}).json()["items"] == []


def test_sql_read_failure_returns_unknown_and_safe_error(console_app):
    app, _, _, _ = console_app

    class FailingReads:
        def metrics(self, *args):
            raise RuntimeError("PRIVATE SQL parameters and credentials")

        def rollback(self):
            pass

    app.dependency_overrides[get_console_repository] = FailingReads
    with TestClient(app) as client:
        response = client.get("/v1/console/overview")
        assert response.status_code == 200
        assert response.json()["memory_counts"]["l1_total"] is None
        assert response.json()["status"] == "degraded"
        assert "PRIVATE" not in response.text


def test_external_failure_preserves_sql_metrics(console_app, monkeypatch):
    app, engine, store, _ = console_app
    seed(engine)

    async def fail_ping():
        raise RuntimeError("PRIVATE Redis credentials")

    monkeypatch.setattr(store, "ping", fail_ping)
    with TestClient(app) as client:
        response = client.get("/v1/console/overview")
        assert response.json()["status"] == "degraded"
        assert response.json()["memory_counts"]["l1_total"] == 1
        assert response.json()["checks"]["redis"]["status"] == "unavailable"
        assert "PRIVATE" not in response.text


def test_console_never_logs_response_bodies(caplog):
    from fastapi import FastAPI

    app = FastAPI()
    app.add_middleware(RequestContextMiddleware, log_bodies=True)

    @app.get("/v1/console/test")
    def example():
        return {"summary": "PRIVATE CONSOLE SUMMARY"}

    with caplog.at_level(logging.INFO, logger="mems.http"), TestClient(app) as client:
        assert client.get("/v1/console/test").status_code == 200
    http_records = [record for record in caplog.records if record.name == "mems.http"]
    assert http_records
    assert all(not hasattr(record, "response_body") for record in http_records)


def test_console_static_deep_links_and_missing_assets(tmp_path):
    from starlette.applications import Starlette
    from starlette.routing import Mount

    (tmp_path / "index.html").write_text("<html>Mems Console</html>")
    app = Starlette(routes=[Mount("/console", app=ConsoleStaticFiles(directory=tmp_path))])
    with TestClient(app) as client:
        for path in ("", "profiles", "pipeline", "archives", "services"):
            response = client.get("/console/" + path)
            assert response.status_code == 200
            assert "Mems Console" in response.text
        assert client.get("/console/assets/missing.js").status_code == 404
        assert client.get("/console/missing-page").status_code == 404
