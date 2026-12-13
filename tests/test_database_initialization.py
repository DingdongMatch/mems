from __future__ import annotations

import asyncio

import pytest
from sqlalchemy import event, func, inspect, select, text
from sqlmodel import Session

from mems.config import settings
from mems.infrastructure.persistence import database, schema
from mems.infrastructure.persistence.models import MemsL2Profile
from scripts import init_db as init_cli


def drop_mems(engine):
    with engine.begin() as connection:
        for table in reversed(schema.mems_tables()):
            table.drop(connection, checkfirst=True)


def add_memory(engine):
    with engine.begin() as connection:
        connection.execute(text("INSERT INTO mems_l1_episodic (agent_id,content,vector_id,version,importance_score,is_distilled,is_archived,vector_status,archive_status,created_at) VALUES ('a','keep me','v',1,0.5,false,false,'pending','pending',now())"))


def test_empty_database_initialization_is_complete_and_idempotent(test_app):
    _, engine, _, _ = test_app
    drop_mems(engine)
    schema.initialize_database(engine)
    schema.validate_database(engine)
    with engine.connect() as connection:
        assert set(inspect(connection).get_table_names()) >= {table.name for table in schema.mems_tables()}
        assert connection.execute(text("SELECT version FROM mems_distillation_schema WHERE id=1")).scalar_one() == 2
        assert connection.execute(text("SELECT status FROM mems_lexical_state WHERE id=1")).scalar_one() == "ready"
        for table in schema.mems_tables():
            expected = 1 if table.name in {"mems_distillation_schema", "mems_lexical_state"} else 0
            assert connection.execute(select(func.count()).select_from(table)).scalar_one() == expected
    add_memory(engine)
    schema.initialize_database(engine)
    with engine.connect() as connection:
        assert connection.execute(text("SELECT content FROM mems_l1_episodic")).scalar_one() == "keep me"


def test_obsolete_profile_table_requires_development_reset(test_app):
    _, engine, _, _ = test_app
    with Session(engine) as session:
        session.add(MemsL2Profile(agent_id="agent", category="like", key="language", value="Python"))
        session.commit()
    with engine.begin() as connection:
        connection.execute(text("ALTER TABLE mems_l2_profile RENAME TO mems_l2_profile_item"))
    with pytest.raises(schema.DatabaseSchemaError, match="missing table mems_l2_profile"):
        schema.validate_database(engine)
    with pytest.raises(schema.DatabaseSchemaError, match="missing table mems_l2_profile"):
        schema.initialize_database(engine)
    schema.rebuild_database(engine)
    schema.validate_database(engine)
    with engine.connect() as connection:
        assert not inspect(connection).has_table("mems_l2_profile_item")
        assert connection.execute(text("SELECT COUNT(*) FROM mems_l2_profile")).scalar_one() == 0


@pytest.mark.parametrize("damage,match", [
    ("DROP TABLE mems_redistillation_run", "mems_redistillation_run"),
    ("ALTER TABLE mems_l1_episodic DROP COLUMN archive_status", "archive_status"),
    ("ALTER TABLE mems_l1_episodic ALTER COLUMN content DROP NOT NULL", "content"),
    ("ALTER TABLE mems_l1_episodic ALTER COLUMN content TYPE text", "content"),
    ("DROP INDEX ix_lexical_terms", "ix_lexical_terms"),
    ("ALTER TABLE mems_l2_evidence DROP CONSTRAINT uq_l2_evidence_v2", "uq_l2_evidence_v2"),
    ("DELETE FROM mems_lexical_state", "lexical state marker"),
    ("UPDATE mems_distillation_schema SET version=1", "version marker"),
])
def test_old_or_incomplete_schema_is_rejected_without_repair(test_app, damage, match):
    _, engine, _, _ = test_app
    with engine.begin() as connection:
        connection.execute(text(damage))
    statements = []

    def capture(_conn, _cursor, statement, _params, _context, _many):
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", capture)
    try:
        with pytest.raises(schema.DatabaseSchemaError, match=match):
            schema.validate_database(engine)
        with pytest.raises(schema.DatabaseSchemaError, match=match):
            schema.initialize_database(engine)
    finally:
        event.remove(engine, "before_cursor_execute", capture)
    assert all(statement.lstrip().upper().startswith(("SELECT", "SHOW")) for statement in statements)


@pytest.mark.parametrize('index_name', ['uq_l2_profile_active_key', 'uq_l2_fact_active_exact'])
@pytest.mark.parametrize('damage', ['missing_predicate', 'wrong_predicate', 'nulls_distinct'])
def test_partial_uniqueness_damage_is_rejected_read_only(test_app, index_name, damage):
    from sqlalchemy.schema import CreateIndex

    _, engine, _, _ = test_app
    index = next(i for table in schema.mems_tables() for i in table.indexes if i.name == index_name)
    definition = str(CreateIndex(index).compile(dialect=engine.dialect))
    if damage == 'missing_predicate':
        definition = definition.split(' WHERE ', 1)[0]
    elif damage == 'wrong_predicate':
        definition = definition.replace("status = 'active'", "status = 'superseded'")
    else:
        definition = definition.replace('NULLS NOT DISTINCT', 'NULLS DISTINCT')
    with engine.begin() as connection:
        connection.execute(text(f'DROP INDEX {index_name}'))
        connection.execute(text(definition))
    statements = []

    def capture(_conn, _cursor, statement, _params, _context, _many):
        statements.append(statement)

    event.listen(engine, 'before_cursor_execute', capture)
    try:
        with pytest.raises(schema.DatabaseSchemaError, match=index_name):
            schema.validate_database(engine)
        with pytest.raises(schema.DatabaseSchemaError, match=index_name):
            schema.initialize_database(engine)
    finally:
        event.remove(engine, 'before_cursor_execute', capture)
    assert all(statement.lstrip().upper().startswith(('SELECT', 'SHOW')) for statement in statements)


@pytest.mark.parametrize('index_name,predicate', [
    ('ix_l1_pending_distill', 'is_distilled = false OR is_archived = false'),
    ('uq_outbox_active_identity', "dead = false AND status IN ('pending', 'CLAIMED')"),
    ('uq_outbox_active_identity', "(dead = false AND status = 'pending') OR status = 'claimed'"),
])
def test_check_rejects_changed_boolean_predicates_and_literals(test_app, index_name, predicate):
    from sqlalchemy.schema import CreateIndex

    _, engine, _, _ = test_app
    index = next(i for table in schema.mems_tables() for i in table.indexes if i.name == index_name)
    definition = str(CreateIndex(index).compile(dialect=engine.dialect)).split(' WHERE ', 1)[0]
    with engine.begin() as connection:
        connection.execute(text(f'DROP INDEX {index_name}'))
        connection.execute(text(f'{definition} WHERE {predicate}'))
    with pytest.raises(schema.DatabaseSchemaError, match=index_name):
        schema.validate_database(engine)


def test_check_accepts_existing_scan_fallback_without_rewriting_state(test_app):
    _, engine, _, _ = test_app
    with engine.begin() as connection:
        connection.execute(text("UPDATE mems_lexical_state SET status='preparing',tokenizer_version='older'"))
    schema.validate_database(engine)
    schema.initialize_database(engine)
    with engine.connect() as connection:
        assert tuple(connection.execute(text("SELECT status,tokenizer_version FROM mems_lexical_state")).one()) == ("preparing", "older")


def test_rebuild_preserves_unrelated_table_and_resets_only_mems(test_app):
    _, engine, _, _ = test_app
    add_memory(engine)
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE unrelated_reset_sentinel (value text)"))
        connection.execute(text("INSERT INTO unrelated_reset_sentinel VALUES ('keep')"))
        connection.execute(text("CREATE TABLE mems_legacy_reset_sentinel (value text)"))
        connection.execute(text("INSERT INTO mems_legacy_reset_sentinel VALUES ('remove')"))
    try:
        schema.rebuild_database(engine)
        schema.rebuild_database(engine)
        with engine.connect() as connection:
            assert connection.execute(text("SELECT value FROM unrelated_reset_sentinel")).scalar_one() == "keep"
            assert not inspect(connection).has_table("mems_legacy_reset_sentinel")
            assert connection.execute(text("SELECT COUNT(*) FROM mems_l1_episodic")).scalar_one() == 0
    finally:
        with engine.begin() as connection:
            connection.execute(text("DROP TABLE unrelated_reset_sentinel"))


def test_failed_rebuild_rolls_back_ddl_and_preserves_data(test_app, monkeypatch):
    _, engine, _, _ = test_app
    add_memory(engine)

    def fail(_connection):
        raise RuntimeError("simulated schema creation failure")

    monkeypatch.setattr(schema, "_create_schema", fail)
    with pytest.raises(RuntimeError, match="simulated"):
        schema.rebuild_database(engine)
    schema.validate_database(engine)
    with engine.connect() as connection:
        assert connection.execute(text("SELECT content FROM mems_l1_episodic")).scalar_one() == "keep me"


@pytest.mark.parametrize("entrypoint", ["api", "worker"])
def test_startup_rejects_empty_database_without_creating_tables(test_app, monkeypatch, entrypoint):
    from mems import main, worker

    _, engine, _, _ = test_app
    drop_mems(engine)
    monkeypatch.setattr(database, "engine", engine)
    monkeypatch.setattr(settings, "SCHEDULER_ENABLED", False)

    def unexpected_worker():
        pytest.fail("Worker must not start before database validation")

    module = main if entrypoint == "api" else worker
    monkeypatch.setattr(module, "build_outbox_worker", unexpected_worker)

    async def run():
        if entrypoint == "api":
            async with main.lifespan(main.app):
                pytest.fail("Uninitialized database must not start")
        else:
            await worker._run()

    with pytest.raises(schema.DatabaseSchemaError, match="init_db.py"):
        asyncio.run(run())
    with engine.connect() as connection:
        assert not set(inspect(connection).get_table_names()) & {t.name for t in schema.mems_tables()}


def test_cli_check_is_read_only_and_does_not_create_storage(test_app, monkeypatch, tmp_path, capsys):
    _, engine, _, _ = test_app
    monkeypatch.setattr(init_cli, "engine", engine)
    monkeypatch.setattr(settings, "ARCHIVE_STORAGE_PATH", str(tmp_path / "new-archives"))
    monkeypatch.setattr(settings, "DATABASE_URL", "postgresql+psycopg://private-user:secret-password@localhost:5432/mems_test")
    add_memory(engine)
    assert init_cli.main(["--check"]) == 0
    assert not (tmp_path / "new-archives").exists()
    assert "secret-password" not in capsys.readouterr().out
    assert init_cli.main([]) == 0
    assert (tmp_path / "new-archives").is_dir()
    with engine.connect() as connection:
        assert connection.execute(text("SELECT content FROM mems_l1_episodic")).scalar_one() == "keep me"
    drop_mems(engine)
    assert init_cli.main(["--check"]) == 1
    assert init_cli.main([]) == 0
    schema.validate_database(engine)


def test_cli_failure_does_not_expose_driver_details(monkeypatch, capsys):
    def fail(_engine):
        raise RuntimeError("private-password and memory text")

    monkeypatch.setattr(init_cli, "initialize_database", fail)
    assert init_cli.main([]) == 1
    output = capsys.readouterr()
    assert "private-password" not in output.out + output.err
    assert "RuntimeError" in output.err
