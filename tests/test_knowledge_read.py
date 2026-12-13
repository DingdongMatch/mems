from __future__ import annotations

import base64
import json
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlmodel import Session

from mems.domain.identity import MemoryNamespace
from mems.infrastructure.persistence.models import MemsL2Profile, MemsL2Summary
from mems.interfaces.api import dependencies

URL = "/v1/knowledge"
IDENTITY = {"tenant_id": "org", "user_id": "alice", "agent_id": "support"}
NOW = datetime(2026, 11, 29, 1, tzinfo=timezone.utc)


def seed(engine, *, identity=None, path=(), prefix="", count=3):
    identity = identity if identity is not None else IDENTITY
    partition = dict(
        **identity,
        namespace=MemoryNamespace.build(**identity, path=path).key,
    )
    with Session(engine) as session:
        # Deliberately insert in a different order from the public profile order.
        for index in reversed(range(count)):
            session.add(
                MemsL2Profile(
                    **partition,
                    category="preference" if index < 2 else "work",
                    key=f"key-{index}",
                    value=f"{prefix}profile-{index}",
                    confidence=0.9,
                    version=2,
                    source_l1_ids=[101],
                    first_seen_at=NOW,
                    last_verified_at=NOW,
                )
            )
            session.add(
                MemsL2Summary(
                    **partition,
                    content=f"{prefix}summary-{index}",
                    # Include ties so pagination must use both timestamp and ID.
                    created_at=NOW + timedelta(days=index // 2),
                    last_verified_at=NOW,
                    source_l1_ids=[101],
                    vector_status="failed",
                    last_sync_error="PRIVATE ERROR",
                )
            )
        session.add(
            MemsL2Profile(
                **partition,
                category="preference",
                key="old",
                value="PRIVATE SUPERSEDED",
                status="superseded",
            )
        )
        session.commit()


def test_read_projects_public_fields_and_independent_pages(test_app):
    app, engine, _, _ = test_app
    seed(engine)
    with TestClient(app) as client:
        first = client.get(
            URL,
            params={
                **IDENTITY,
                'profiles_limit': 1,
                'summaries_limit': 2,
            },
        )
        assert first.status_code == 200
        assert first.headers["cache-control"] == "no-store"
        data = first.json()
        assert data["namespace"] == []
        assert data["profiles"]["items"][0]["value"] == "profile-0"
        assert data["profiles"]["items"][0]["version"] == 2
        assert data["profiles"]["items"][0]["source_l1_ids"] == [101]
        assert [x["content"] for x in data["summaries"]["items"]] == ["summary-2", "summary-0"]
        assert data["profiles"]["has_more"] and data["summaries"]["has_more"]
        assert set(data["profiles"]["items"][0]) == {
            "subject", "subject_kind",
            "id",
            "category",
            "key",
            "value",
            "confidence",
            "version",
            "first_seen_at",
            "last_verified_at",
            "source_l1_ids",
        }
        assert set(data["summaries"]["items"][0]) == {
            "id",
            "summary_type",
            "content",
            "created_at",
            "last_verified_at",
            "source_l1_ids",
        }
        second = client.get(
            URL,
            params={
                **IDENTITY,
                'profiles_limit': 2, 'profiles_cursor': data["profiles"]["next_cursor"],
                'summaries_limit': 2, 'summaries_cursor': data["summaries"]["next_cursor"],
            },
        ).json()
        assert [x["value"] for x in second["profiles"]["items"]] == ["profile-1", "profile-2"]
        assert [x["content"] for x in second["summaries"]["items"]] == ["summary-1"]
        for section in ("profiles", "summaries"):
            assert second[section]["has_more"] is False
            assert second[section]["next_cursor"] is None


def test_read_exact_identity_namespace_and_null_tenant(test_app):
    app, engine, _, _ = test_app
    scopes = [
        (IDENTITY, (), "default-"),
        (IDENTITY, ("projects", "one"), "project-"),
        ({**IDENTITY, "tenant_id": "other"}, (), "other-tenant-"),
        ({**IDENTITY, "user_id": "bob"}, (), "other-user-"),
        ({**IDENTITY, "agent_id": "other"}, (), "other-agent-"),
        ({**IDENTITY, "tenant_id": None}, (), "no-tenant-"),
    ]
    for identity, path, prefix in scopes:
        seed(engine, identity=identity, path=path, prefix=prefix, count=1)
    with TestClient(app) as client:
        for identity, path, prefix in scopes:
            request = {**identity, "namespace": list(path)}
            if identity["tenant_id"] is None:
                del request["tenant_id"]
            response = client.get(URL, params=request)
            assert response.status_code == 200
            data = response.json()
            assert data["tenant_id"] == identity["tenant_id"]
            assert [x["value"] for x in data["profiles"]["items"]] == [prefix + "profile-0"]
            assert [x["content"] for x in data["summaries"]["items"]] == [prefix + "summary-0"]


def test_empty_sections_are_success_not_not_found(test_app):
    app, _, _, _ = test_app
    with TestClient(app) as client:
        response = client.get(URL, params=IDENTITY)
        assert response.status_code == 200
        for section in ("profiles", "summaries"):
            assert response.json()[section] == {
                "items": [],
                "has_more": False,
                "next_cursor": None,
            }


@pytest.mark.parametrize("selected", ["profiles", "summaries"])
def test_include_only_reads_selected_section_without_external_services(test_app, selected):
    app, engine, _, _ = test_app
    seed(engine, count=1)

    def unavailable():
        raise AssertionError("External provider must not be resolved")

    for dependency in (
        dependencies.get_working_memory_store,
        dependencies.get_vector_store,
        dependencies.get_embedding_port,
    ):
        app.dependency_overrides[dependency] = unavailable
    statements = []

    def record(_conn, _cursor, statement, _params, _context, _many):
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", record)
    try:
        response = TestClient(app).get(URL, params={**IDENTITY, "include": [selected]})
    finally:
        event.remove(engine, "before_cursor_execute", record)
    assert response.status_code == 200
    assert selected in response.json()
    other = "summaries" if selected == "profiles" else "profiles"
    assert other not in response.json()
    forbidden_table = "mems_l2_summary" if selected == "profiles" else "mems_l2_profile"
    assert all(forbidden_table not in statement for statement in statements)
    assert len(statements) == 1
    assert "LIMIT" in statements[0]


@pytest.mark.parametrize(
    "patch",
    [
        {"tenant_id": "other"},
        {"user_id": "bob"},
        {"agent_id": "other"},
        {"namespace": ["projects", "one"]},
    ],
)
def test_cursor_rejects_changed_partition(test_app, patch):
    app, engine, _, _ = test_app
    seed(engine)
    with TestClient(app) as client:
        page = client.get(URL, params={**IDENTITY, 'profiles_limit': 1}).json()
        response = client.get(
            URL,
            params={
                **IDENTITY,
                **patch,
                'profiles_cursor': page["profiles"]["next_cursor"],
            },
        )
        assert response.status_code == 422


def test_cursor_rejects_cross_section_and_malformed_values(test_app):
    app, engine, _, _ = test_app
    seed(engine)
    with TestClient(app) as client:
        page = client.get(URL, params={**IDENTITY, 'profiles_limit': 1}).json()
        cursor = page["profiles"]["next_cursor"]
        assert (
            client.get(
                URL,
                params={
                    **IDENTITY,
                    "include": ["summaries"],
                    'summaries_cursor': cursor,
                },
            ).status_code
            == 422
        )
        decoded = json.loads(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))
        invalid_payloads = [[], None, 1, "str", {}, {**decoded, "v": True}]
        for key in (
            None,
            [],
            {},
            {"category": [], "key": "x", "id": 1},
            {"category": "a", "key": "\x00", "id": 1},
            {"category": "a", "key": "b", "id": True},
            {"category": "a", "key": "b", "id": 2**100},
        ):
            invalid_payloads.append({**decoded, "key": key})
        cursors = ["!", "a", "", "x" * 4097]
        cursors += [
            base64.urlsafe_b64encode(json.dumps(x).encode()).decode() for x in invalid_payloads
        ]
        for invalid in cursors:
            assert (
                client.get(
                    URL,
                    params={
                        **IDENTITY,
                        'profiles_cursor': invalid,
                    },
                ).status_code
                == 422
            )


def test_summary_cursor_requires_aware_valid_timestamp(test_app):
    app, engine, _, _ = test_app
    seed(engine)
    with TestClient(app) as client:
        page = client.get(URL, params={**IDENTITY, 'summaries_limit': 1}).json()
        cursor = page["summaries"]["next_cursor"]
        decoded = json.loads(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))
        for timestamp in ("bad", "2026-11-29T00:00:00", None):
            decoded["key"]["created_at"] = timestamp
            invalid = base64.urlsafe_b64encode(json.dumps(decoded).encode()).decode()
            assert (
                client.get(
                    URL,
                    params={
                        **IDENTITY,
                        'summaries_cursor': invalid,
                    },
                ).status_code
                == 422
            )


@pytest.mark.parametrize(
    "patch",
    [
        {"user_id": None},
        {"user_id": " "},
        {"agent_id": ""},
        {"tenant_id": " "},
        {"session_id": "s"},
        {"include": [""]},
        {"include": ["facts"]},
        {"include": ["profiles", "profiles"]},
        {"namespace": [" "]},
        {"namespace": ["中" * 128, "中" * 128]},
        {'profiles_limit': 0},
        {'summaries_limit': 101},
        {'profiles_unknown': True},
        {"include": ["profiles"], 'summaries_cursor': "x"},
    ],
)
def test_request_validation(test_app, patch):
    app, _, _, _ = test_app
    assert TestClient(app).get(URL, params={**IDENTITY, **patch}).status_code == 422


def test_request_requires_user_and_agent_query_parameters(test_app):
    app, _, _, _ = test_app
    client = TestClient(app)
    for body in ({}, {"agent_id": "a"}, {"user_id": "u"}):
        assert client.get(URL, params=body).status_code == 422
    assert client.get(URL).status_code == 422


def test_database_failure_is_error_with_request_id(test_app):
    app, _, _, _ = test_app

    class BrokenRepository:
        def read_profiles(self, *_args):
            raise RuntimeError("PRIVATE SQL ERROR")

    app.dependency_overrides[dependencies.get_knowledge_repository] = BrokenRepository
    response = TestClient(app).get(URL, params=IDENTITY, headers={"x-request-id": "read-error"})
    assert response.status_code == 500
    assert response.json() == {
        "detail": "Internal server error",
        "request_id": response.headers["x-request-id"],
    }
    assert response.headers["cache-control"] == "no-store"


def test_default_and_explicit_page_limits_are_bounded(test_app):
    app, engine, _, _ = test_app
    seed(engine, count=105)
    with TestClient(app) as client:
        for options in ({}, {'profiles_limit': 100, 'summaries_limit': 10}):
            response = client.get(URL, params={**IDENTITY, **options})
            assert response.status_code == 200
            data = response.json()
            assert len(data["profiles"]["items"]) == 100
            assert len(data["summaries"]["items"]) == 10
            assert data["profiles"]["has_more"]
            assert data["summaries"]["has_more"]
        cursor_only = client.get(
            URL,
            params={
                **IDENTITY,
                "include": ["summaries"],
                'summaries_cursor': data["summaries"]["next_cursor"],
            },
        ).json()
        assert len(cursor_only["summaries"]["items"]) == 10
        all_summaries = client.get(
            URL,
            params={
                **IDENTITY,
                "include": ["summaries"],
                'summaries_limit': 100,
            },
        ).json()
        assert len(all_summaries["summaries"]["items"]) == 100
        assert all_summaries["summaries"]["has_more"]
