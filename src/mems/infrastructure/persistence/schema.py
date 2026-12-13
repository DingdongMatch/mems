"""Explicit schema creation/reset and read-only startup validation.

This module takes an engine explicitly and does not load application settings.
"""

from __future__ import annotations

import re
from typing import Any, cast

from sqlalchemy import REAL, Float, UniqueConstraint, inspect, select, text
from sqlalchemy.engine import Connection, Engine
from sqlmodel import SQLModel

from mems.domain.services.retrieval import TOKENIZER_VERSION
from mems.infrastructure.persistence import models
from mems.infrastructure.persistence.distillation_schema import SCHEMA_VERSION, schema_plan

orm = cast(Any, models)
_SCHEMA_LOCK = 736481026125  # Serialize explicit initialization and reset.
_GUIDANCE = (
    "Run 'uv run python scripts/init_db.py' for an empty database; "
    "This experimental project has no schema upgrade path. "
    "Use scripts/reset_dev_state.py --yes only for disposable development data."
)


class DatabaseSchemaError(RuntimeError):
    def __init__(self, issues: list[str]):
        self.issues = issues
        super().__init__("Database schema check failed: " + "; ".join(issues) + ". " + _GUIDANCE)


def mems_tables() -> list[Any]:
    """Only registered Mems tables belong to this application's lifecycle."""
    return [table for table in SQLModel.metadata.sorted_tables if table.name.startswith("mems_")]


def _column_names(index: Any) -> list[str | None]:
    names = []
    for expression in index.expressions:
        name = getattr(expression, "name", None)
        if name is None:
            words = str(expression).split()
            if len(words) == 2 and words[1].upper() in {"ASC", "DESC"}:
                name = words[0]
        names.append(name)
    return names


def _type_name(sql_type: Any, connection: Connection) -> str:
    # PostgreSQL reflects an unqualified FLOAT as DOUBLE PRECISION.
    if isinstance(sql_type, Float):
        if isinstance(sql_type, REAL) or (sql_type.precision is not None and sql_type.precision <= 24):
            return "REAL"
        return "DOUBLE PRECISION"
    return str(sql_type.compile(dialect=connection.dialect))


def _predicate_signature(predicate: Any) -> tuple[Any, ...]:
    """Normalize our predicates and PostgreSQL's deparsed spelling, keeping Boolean groups."""
    if predicate is None:
        return ()
    tokens = re.findall(r"""'(?:''|[^'])*'|"(?:""|[^"])*"|::|[a-zA-Z_]\w*|[^\s]""", str(predicate))
    tokens = [token if token.startswith(("'", '"')) else token.lower() for token in tokens]
    # VARCHAR operands and literals acquire text casts during PostgreSQL reflection.
    normalized = []
    position = 0
    while position < len(tokens):
        if tokens[position:position + 2] == ["::", "text"]:
            position += 2
        elif tokens[position:position + 3] == ["::", "character", "varying"]:
            position += 3
        else:
            normalized.append(tokens[position])
            position += 1
            continue
        if tokens[position:position + 2] == ["[", "]"]:
            position += 2

    def signature(parts: list[str]) -> tuple[Any, ...]:
        while parts and parts[0] == "(" and parts[-1] == ")":
            depth = 0
            for i, token in enumerate(parts):
                depth += (token == "(") - (token == ")")
                if depth == 0:
                    break
            if i != len(parts) - 1:
                break
            parts = parts[1:-1]
        for operator in ("or", "and"):
            depth = 0
            groups = []
            start = 0
            for i, token in enumerate(parts):
                depth += (token in {"(", "["}) - (token in {")", "]"})
                if depth == 0 and token == operator:
                    groups.append(signature(parts[start:i]))
                    start = i + 1
            if groups:
                return (operator, *groups, signature(parts[start:]))
        # The remaining atoms are comparisons/IS NULL/IN; their operand parentheses
        # are redundant. IN is deparsed by PostgreSQL as = ANY (ARRAY[...]).
        atom = [token for token in parts if token not in {"(", ")"}]
        if "in" in atom:
            i = atom.index("in")
            atom = [*atom[:i], "=", "any", "array", "[", *atom[i + 1:], "]"]
        return tuple(atom)

    return signature(normalized)


def _schema_issues(connection: Connection) -> list[str]:
    inspector = inspect(connection)
    existing = set(inspector.get_table_names())
    issues: list[str] = []
    for table in mems_tables():
        if table.name not in existing:
            issues.append(f"missing table {table.name}")
            continue
        columns = {column["name"]: column for column in inspector.get_columns(table.name)}
        for column in table.columns:
            actual = columns.get(column.name)
            if actual is None:
                issues.append(f"missing column {table.name}.{column.name}")
            elif (
                _type_name(column.type, connection) != _type_name(actual["type"], connection)
                or column.nullable != actual["nullable"]
            ):
                issues.append(f"incompatible column {table.name}.{column.name}")
        primary_key = inspector.get_pk_constraint(table.name).get("constrained_columns", [])
        if primary_key != [column.name for column in table.primary_key.columns]:
            issues.append(f"incompatible primary key {table.name}")
        unique_keys = {
            tuple(constraint["column_names"])
            for constraint in inspector.get_unique_constraints(table.name)
        }
        for constraint in table.constraints:
            if isinstance(constraint, UniqueConstraint):
                if tuple(column.name for column in constraint.columns) not in unique_keys:
                    issues.append(f"missing unique constraint {table.name}.{constraint.name or ','.join(c.name for c in constraint.columns)}")
        indexes = {index["name"]: index for index in inspector.get_indexes(table.name)}
        for index in table.indexes:
            actual_index = indexes.get(index.name)
            if actual_index is None:
                issues.append(f"missing index {index.name}")
                continue
            options = actual_index.get("dialect_options", {})
            expected = index.dialect_options["postgresql"]
            if (
                bool(actual_index["unique"]) != bool(index.unique)
                or actual_index["column_names"] != _column_names(index)
                or options.get("postgresql_using", "btree") != (expected["using"] or "btree")
                or list(options.get("postgresql_include", [])) != list(expected["include"] or [])
                or bool(options.get("postgresql_nulls_not_distinct", False)) != bool(expected["nulls_not_distinct"])
                or _predicate_signature(options.get("postgresql_where")) != _predicate_signature(expected["where"])
            ):
                issues.append(f"incompatible index {index.name}")
    # Avoid querying marker columns until all tables/columns are known to exist.
    if not issues:
        distillation = schema_plan(connection)
        if not distillation["ok"]:
            issues.append("incompatible distillation V2 schema or version marker")
        lexical = orm.MemsLexicalState.__table__
        if connection.execute(select(lexical.c.id).where(lexical.c.id == 1)).scalar_one_or_none() is None:
            issues.append("missing lexical state marker")
        # An older tokenizer/preparing index is allowed: retrieval uses scan.
    return issues


def _validate(connection: Connection) -> None:
    issues = _schema_issues(connection)
    if issues:
        raise DatabaseSchemaError(issues)


def validate_database(target_engine: Engine) -> None:
    """Check the complete current schema without DDL, DML, or marker repair."""
    with target_engine.connect() as connection:
        _validate(connection)


def _create_schema(connection: Connection) -> None:
    SQLModel.metadata.create_all(connection, tables=mems_tables())
    connection.execute(orm.MemsDistillationSchema.__table__.insert().values(id=1, version=SCHEMA_VERSION))
    connection.execute(orm.MemsLexicalState.__table__.insert().values(
        id=1, tokenizer_version=TOKENIZER_VERSION, status="ready", progress={},
    ))
    _validate(connection)


def initialize_database(target_engine: Engine) -> None:
    """Create an empty database once; existing Mems schemas are only checked."""
    with target_engine.begin() as connection:
        connection.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": _SCHEMA_LOCK})
        if any(name.startswith("mems_") for name in inspect(connection).get_table_names()):
            _validate(connection)
        else:
            _create_schema(connection)


def rebuild_database(target_engine: Engine) -> None:
    """Replace all Mems-prefixed tables atomically, including current seed markers."""
    with target_engine.begin() as connection:
        connection.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": _SCHEMA_LOCK})
        registered = {table.name for table in mems_tables()}
        existing = set(inspect(connection).get_table_names())
        SQLModel.metadata.drop_all(connection, tables=mems_tables())
        preparer = connection.dialect.identifier_preparer
        for name in sorted(existing - registered):
            if name.startswith("mems_"):
                connection.exec_driver_sql(f"DROP TABLE {preparer.quote(name)}")
        _create_schema(connection)
