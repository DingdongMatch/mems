"""Read-only distillation schema checks without application settings."""
from __future__ import annotations

from typing import Any, cast

from sqlalchemy import inspect, text

from mems.infrastructure.persistence import models

orm = cast(Any, models)

SCHEMA_VERSION = 2
SUBJECT_TABLES = ("mems_l2_profile", "mems_l2_fact", "mems_l2_event")


def schema_plan(connection: Any) -> dict[str, Any]:
    inspector = inspect(connection)
    tables = set(inspector.get_table_names())
    missing: list[str] = []
    for table in SUBJECT_TABLES:
        columns = {c["name"] for c in inspector.get_columns(table)} if table in tables else set()
        needed = {"subject_kind", "subject_key"} | ({"subject"} if table == SUBJECT_TABLES[0] else set())
        missing.extend(f"{table}.{c}" for c in sorted(needed - columns))
    progress = "mems_redistill_progress"
    columns = {c["name"] for c in inspector.get_columns(progress)} if progress in tables else set()
    missing.extend(f"{progress}.{c}" for c in {"pipeline_version", "context_fingerprint"} - columns)
    for model in (orm.MemsL2Evidence, orm.MemsDistillationSchema):
        name = model.__tablename__
        if name not in tables:
            missing.append(name)
        else:
            actual = {c["name"] for c in inspector.get_columns(name)}
            missing.extend(f"{name}.{c.name}" for c in model.__table__.columns if c.name not in actual)
    if "mems_l2_evidence" in tables:
        if not any(c.get("name") == "uq_l2_evidence_v2" for c in inspector.get_unique_constraints("mems_l2_evidence")):
            missing.append("evidence_unique_key")
    version = None
    if "mems_distillation_schema" in tables and not any(m.startswith("mems_distillation_schema.") for m in missing):
        version = connection.execute(text("SELECT version FROM mems_distillation_schema WHERE id=1")).scalar()
    indexes = {}
    if "mems_l2_profile" in tables:
        indexes = {i["name"]: i for i in inspector.get_indexes("mems_l2_profile")}
        profile = indexes.get("uq_l2_profile_active_key", {})
        if "subject_key" not in profile.get("column_names", []):
            missing.append("profile_subject_unique_index")
    if "mems_l2_fact" in tables:
        definition = connection.execute(text("SELECT indexdef FROM pg_indexes WHERE schemaname=current_schema() AND indexname='uq_l2_fact_active_exact'")).scalar() or ""
        if "COALESCE(subject_key, subject)" not in definition or "subject_kind" not in definition:
            missing.append("fact_subject_unique_index")
    if progress in tables:
        constraints = inspector.get_unique_constraints(progress)
        if not any(c.get("column_names") == ["content_hash", "model", "pipeline_version", "context_fingerprint"] for c in constraints):
            missing.append("redistill_version_unique_key")
    return {"ok": not missing and version == SCHEMA_VERSION, "version": version,
            "required_version": SCHEMA_VERSION, "missing": missing}
