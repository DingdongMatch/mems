from __future__ import annotations

from urllib.parse import parse_qsl, urlencode, urlsplit

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlmodel import Session, select

from mems.application.commands import RedistillResponse
from mems.infrastructure.persistence.models import MemsL1Episodic, MemsRedistillationRun
from mems.interfaces.api import dependencies, memories
from mems.interfaces.api.schemas import RedistillRequest

IDENTITY = {"tenant_id": "tenant / one", "user_id": "user+1", "agent_id": "agent?1"}


def replace_query(url, **changes):
    parts = urlsplit(url)
    params = [(key, value) for key, value in parse_qsl(parts.query) if key not in changes]
    params.extend((key, value) for key, value in changes.items() if value is not None)
    return parts.path + "?" + urlencode(params)


@pytest.mark.parametrize("identity", [IDENTITY, {"agent_id": "null-owner"}])
def test_memory_location_reads_created_resource_with_exact_scope(test_app, identity):
    app, engine, _, _ = test_app
    with TestClient(app) as client:
        created = client.post("/v1/memories", json={
            **identity, "namespace": ["projects", "中文 / +"], "content": "I like Rust.",
        })
        assert created.status_code == 201
        assert created.json()["id"] == created.json()["l1_id"]
        location = created.headers["location"]
        response = client.get(location)
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        assert response.json()["content"] == "I like Rust."
        assert response.json()["namespace"] == ["projects", "中文 / +"]
        assert "vector_id" not in response.json()
        assert client.get(replace_query(location, tenant_id="other")).status_code == 404
        assert client.get(replace_query(location, user_id="other")).status_code == 404
        assert client.get(replace_query(location, agent_id="other")).status_code == 404
        assert client.get(replace_query(location, namespace=None)).status_code == 404
        with Session(engine) as session:
            row = session.get(MemsL1Episodic, created.json()["id"])
            row.is_archived = True
            session.add(row)
            session.commit()
        assert client.get(location).json()["is_archived"] is True


def test_memory_cache_failure_still_creates_readable_resource(test_app, monkeypatch):
    app, _, store, _ = test_app

    async def fail(**kwargs):
        raise RuntimeError("private cache diagnostic")

    monkeypatch.setattr(store, "append_messages", fail)
    with TestClient(app) as client:
        response = client.post("/v1/memories", json={"agent_id": "a", "content": "durable"})
        assert response.status_code == 201
        assert response.json()["persisted_to_l1"] is True
        assert response.json()["hot_cache_written"] is False
        assert client.get(response.headers["location"]).json()["content"] == "durable"


@pytest.mark.parametrize("partial", [False, True])
def test_run_location_persists_result_and_get_never_resolves_models(test_app, partial):
    app, engine, _, _ = test_app

    class Processor:
        async def run(self, identity, **kwargs):
            return RedistillResponse(
                success=not partial, attempted=2, failed=int(partial), processed=2-int(partial),
                created=1, updated=0, skipped=0, message="done",
            )

    def unavailable():
        pytest.fail("Reading a run must not resolve model providers")

    app.dependency_overrides[dependencies.get_redistill_service] = Processor
    with TestClient(app) as client:
        created = client.post("/v1/redistillation-runs", json={**IDENTITY, "namespace": ["project"]})
        assert created.status_code == 201
        assert created.json()["status"] == ("partially_failed" if partial else "completed")
        app.dependency_overrides[dependencies.get_llm_port] = unavailable
        app.dependency_overrides[dependencies.get_redistill_service] = unavailable
        location = created.headers["location"]
        response = client.get(location)
        assert response.status_code == 200
        assert response.json() == created.json()
        assert client.get(replace_query(location, tenant_id="other")).status_code == 404
        assert client.get(replace_query(location, user_id="other")).status_code == 404
        assert client.get(replace_query(location, agent_id="other")).status_code == 404
        assert client.get(replace_query(location, namespace=None)).status_code == 404
    with Session(engine) as session:
        assert len(session.exec(select(MemsRedistillationRun)).all()) == 1


def test_failed_run_has_error_status_and_readable_failure_resource(test_app):
    app, _, _, _ = test_app

    class Processor:
        async def run(self, identity, **kwargs):
            raise RuntimeError("private runtime diagnostic")

    app.dependency_overrides[dependencies.get_redistill_service] = Processor
    with TestClient(app) as client:
        response = client.post("/v1/redistillation-runs", json=IDENTITY)
        assert response.status_code == 500
        assert response.json()["status"] == "failed"
        assert response.json()["error_code"] == "run_failed"
        assert response.json()["request_id"] == response.headers["x-request-id"]
        assert "private runtime diagnostic" not in response.text
        stored = client.get(response.headers["location"])
        assert stored.status_code == 200
        assert stored.json()["status"] == "failed"


@pytest.mark.parametrize("start,end", [
    ("2026-12-07T00:00:00Z", "2026-12-01T00:00:00Z"),
    ("2026-12-07T00:00:00", "2026-12-06T23:59:59Z"),
    ("2026-12-07T09:00:00+08:00", "2026-12-07T00:00:00Z"),
])
def test_invalid_run_dates_are_rejected_before_run_creation(test_app, start, end):
    app, engine, _, _ = test_app
    response = TestClient(app).post("/v1/redistillation-runs", json={
        **IDENTITY, "start_date": start, "end_date": end,
    })
    assert response.status_code == 422
    with Session(engine) as session:
        assert session.exec(select(MemsRedistillationRun)).all() == []


def test_equal_date_bounds_and_naive_utc_normalization():
    request = RedistillRequest(**IDENTITY, start_date="2026-12-07T00:00:00", end_date="2026-12-07T08:00:00+08:00")
    assert request.start_date == request.end_date
    assert request.start_date.utcoffset().total_seconds() == 0
    with pytest.raises(ValidationError):
        RedistillRequest(**IDENTITY, start_date="invalid")


def test_openapi_exposes_resource_contract_and_search_method(test_app):
    app, _, _, _ = test_app
    schema = app.openapi()
    paths = schema["paths"]
    assert "201" in paths["/v1/memories"]["post"]["responses"]
    assert paths["/v1/memories/search"]["post"]["operationId"] == "search"
    assert memories.search.__name__ == "search"
    assert "requestBody" not in paths["/v1/knowledge"]["get"]
    assert all(param["in"] == "query" for param in paths["/v1/knowledge"]["get"]["parameters"])
    assert "503" in paths["/v1/redistillation-runs"]["post"]["responses"]
    assert "get" in paths["/v1/redistillation-runs/{run_id}"]
    assert "get" in paths["/v1/memories/{memory_id}"]
    assert all(not path.startswith("/v1/mems/") for path in paths if path not in {"/v1/mems/status", "/v1/mems/health"})
