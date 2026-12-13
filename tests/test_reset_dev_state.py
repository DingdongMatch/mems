from __future__ import annotations

import httpx
import pytest
from pydantic import SecretStr

from scripts import reset_dev_state as reset


@pytest.fixture
def dev_settings(monkeypatch, tmp_path):
    monkeypatch.setattr(reset.settings, "APP_ENV", "development")
    monkeypatch.setattr(reset.settings, "DATABASE_URL", "postgresql+psycopg://u:secret@localhost:5432/mems")
    monkeypatch.setattr(reset.settings, "ARCHIVE_STORAGE_PATH", str(tmp_path / "archive"))


def test_reset_dry_run_never_executes_steps(dev_settings, monkeypatch, capsys):
    def unexpected_step():
        raise AssertionError("dry run executed a step")

    for name in ("preflight", "reset_database", "reset_redis", "reset_qdrant", "reset_storage"):
        monkeypatch.setattr(reset, name, unexpected_step)
    assert reset.main([]) == 0
    output = capsys.readouterr().out
    assert "localhost:5432/mems" in output
    assert "secret" not in output
    assert "Dry run only" in output


def test_reset_refuses_production(monkeypatch, capsys):
    monkeypatch.setattr(reset.settings, "APP_ENV", "production")
    assert reset.main(["--yes"]) == 2
    assert "APP_ENV" in capsys.readouterr().err


def test_reset_test_database_requires_test_environment(dev_settings, monkeypatch):
    monkeypatch.setattr(reset.settings, "DATABASE_URL", "postgresql+psycopg://u:p@localhost:5432/mems_test")
    with pytest.raises(ValueError, match="APP_ENV=test"):
        reset.validate_environment()
    monkeypatch.setattr(reset.settings, "APP_ENV", "test")
    reset.validate_environment()


def test_reset_test_environment_rejects_non_test_database(dev_settings, monkeypatch):
    monkeypatch.setattr(reset.settings, "APP_ENV", "test")
    with pytest.raises(ValueError, match="ending with _test"):
        reset.validate_environment()


def test_reset_qdrant_url_takes_precedence_and_output_hides_credentials(dev_settings, monkeypatch):
    monkeypatch.setattr(reset.settings, "QDRANT_URL", "https://private-user:qdrant-secret@qdrant.remote:7333/prefix?token=secret")
    monkeypatch.setattr(reset.settings, "QDRANT_HOST", "ignored")
    assert reset.qdrant_base_url().startswith("https://private-user:")
    assert reset.reset_targets()["Qdrant (agent_* only)"] == "https://qdrant.remote:7333"


def test_reset_redis_is_bounded_and_preserves_other_keys(monkeypatch):
    captured = {}
    keys = {f"mems:l0:{index}": "value" for index in range(1003)}
    keys.update({"other:cache": "keep", "custom-events": "remove"})

    class FakeRedis:
        def __init__(self, **kwargs):
            captured.update(kwargs)

        def scan_iter(self, match, count):
            assert match == "mems:*" and count == 500
            return iter([key for key in keys if key.startswith("mems:")])

        def unlink(self, *batch):
            assert len(batch) <= 500
            for key in batch:
                keys.pop(key, None)

        def close(self):
            captured["closed"] = True

    monkeypatch.setattr(reset.redis, "Redis", FakeRedis)
    monkeypatch.setattr(reset.settings, "REDIS_PASSWORD", SecretStr("redis-secret"))
    monkeypatch.setattr(reset.settings, "L0_PIPELINE_STREAM", "custom-events")
    reset.reset_redis()
    reset.reset_redis()
    assert captured["password"] == "redis-secret" and captured["closed"] is True
    assert keys == {"other:cache": "keep"}


def test_reset_qdrant_preserves_other_collections_and_accepts_already_deleted(monkeypatch):
    deleted = []

    def handler(request):
        if request.method == "GET":
            return httpx.Response(200, json={"result": {"collections": [{"name": name} for name in ("agent_one", "shared", "agent_gone")]}})
        deleted.append(request.url.path)
        return httpx.Response(404 if request.url.path.endswith("agent_gone") else 200, json={"result": True})

    monkeypatch.setattr(reset, "_qdrant_client", lambda: httpx.Client(transport=httpx.MockTransport(handler)))
    reset.reset_qdrant()
    assert deleted == ["/collections/agent_one", "/collections/agent_gone"]


def test_storage_cleanup_does_not_follow_symlinks(dev_settings, tmp_path):
    archive = reset.storage_path()
    archive.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("keep")
    (archive / "link").symlink_to(outside, target_is_directory=True)
    (archive / "nested").mkdir()
    (archive / "nested" / "data.jsonl").write_text("{}")
    reset.reset_storage()
    reset.reset_storage()
    assert archive.is_dir() and list(archive.iterdir()) == []
    assert (outside / "keep.txt").read_text() == "keep"


@pytest.mark.parametrize("target", ["/", str(reset.ROOT), str(reset.ROOT.parent)])
def test_storage_refuses_root_or_project_parent(dev_settings, monkeypatch, target):
    monkeypatch.setattr(reset.settings, "ARCHIVE_STORAGE_PATH", target)
    with pytest.raises(ValueError, match="dedicated directory"):
        reset.validate_environment()


def test_preflight_failure_stops_before_any_cleanup(dev_settings, monkeypatch, capsys):
    calls = []

    def fail():
        raise RuntimeError("private-password")

    monkeypatch.setattr(reset, "preflight", fail)
    for name in ("reset_database", "reset_redis", "reset_qdrant", "reset_storage"):
        monkeypatch.setattr(reset, name, lambda name=name: calls.append(name))
    assert reset.main(["--yes"]) == 1
    assert calls == []
    assert "private-password" not in capsys.readouterr().err


def test_reset_runs_in_order_stops_on_failure_and_can_retry(dev_settings, monkeypatch):
    calls = []
    failing = True

    def qdrant():
        calls.append("reset_qdrant")
        if failing:
            raise RuntimeError("unavailable")

    for name in ("preflight", "reset_redis", "reset_storage", "reset_database"):
        monkeypatch.setattr(reset, name, lambda name=name: calls.append(name))
    monkeypatch.setattr(reset, "reset_qdrant", qdrant)
    assert reset.main(["--yes"]) == 1
    assert calls == ["preflight", "reset_redis", "reset_qdrant"]
    calls.clear()
    failing = False
    assert reset.main(["--yes"]) == 0
    assert calls == ["preflight", "reset_redis", "reset_qdrant", "reset_storage", "reset_database"]


def test_preflight_checks_services_without_creating_archive(test_app, dev_settings, monkeypatch):
    _, engine, _, _ = test_app
    monkeypatch.setattr(reset, "engine", engine)
    calls = []

    class FakeRedis:
        def ping(self):
            calls.append("redis")

        def close(self):
            pass

    def handler(request):
        assert request.method == "GET"
        calls.append("qdrant")
        return httpx.Response(200, json={"result": {"collections": []}})

    monkeypatch.setattr(reset, "_redis_client", FakeRedis)
    monkeypatch.setattr(reset, "_qdrant_client", lambda: httpx.Client(transport=httpx.MockTransport(handler)))
    reset.preflight()
    assert calls == ["redis", "qdrant"]
    assert not reset.storage_path().exists()
