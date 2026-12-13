"""Global or tenant-scoped projections for the operations console."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any, cast

from sqlalchemy import and_, func, literal, or_, select, tuple_, union_all

from mems.domain.console import (
    ConsoleAgentItem,
    ConsoleArchiveItem,
    ConsoleKnowledgeItem,
    ConsoleOutboxDetail,
    ConsoleOutboxItem,
    ConsoleScope,
    ConsoleTraceRecord,
)
from mems.domain.identity import MemoryNamespace
from mems.infrastructure.persistence import models
from mems.infrastructure.persistence.repositories.base import SqlRepository

orm = cast(Any, models)
IDENTITY_COLUMNS = ("tenant_id", "user_id", "agent_id", "namespace")
KNOWLEDGE_MODELS = (
    (orm.MemsL2Profile, "profile", "last_verified_at"),
    (orm.MemsL2Fact, "fact", "last_verified_at"),
    (orm.MemsL2Event, "event", "created_at"),
    (orm.MemsL2Summary, "summary", "last_verified_at"),
)


def namespace_segments(row: Any) -> list[str]:
    """Never return the internal canonical storage key to the browser."""
    if not row.namespace:
        return []
    try:
        namespace = MemoryNamespace.from_key(row.namespace)
        expected = MemoryNamespace.build(
            tenant_id=row.tenant_id, user_id=row.user_id, agent_id=row.agent_id or ""
        )
        if namespace.segments[:8] == expected.segments:
            return [part for part in namespace.segments[8:] if isinstance(part, str)]
    except (TypeError, ValueError):
        pass
    return []


class SqlConsoleReadRepository(SqlRepository):
    """No ORM entity containing raw memories or Outbox payloads is hydrated."""

    def rollback(self) -> None:
        self._session.rollback()

    def _where(self, model: Any, scope: ConsoleScope) -> list[Any]:
        predicates = (
            [] if scope.all_tenants else [model.tenant_id.is_not_distinct_from(scope.tenant_id)]
        )
        # Global triggers appear only in global observation, never as tenant-owned work.
        if model is orm.MemsOutbox and not scope.all_tenants:
            predicates.append(model.agent_id.is_not(None))
        # A selected agent always binds user=None exactly, never all users.
        if scope.user_id is not None or scope.agent_id is not None:
            predicates.append(model.user_id.is_not_distinct_from(scope.user_id))
        if scope.agent_id is not None:
            predicates.append(model.agent_id == scope.agent_id)
            key = MemoryNamespace.build(
                tenant_id=scope.tenant_id,
                user_id=scope.user_id,
                agent_id=scope.agent_id,
                path=scope.namespace_segments,
            ).key
            partition = model.namespace == key
            # Legacy NULL partitions are the same identity's default only.
            if not scope.namespace_segments:
                partition = or_(partition, model.namespace.is_(None))
            predicates.append(partition)
        return predicates

    def _active(self, model: Any, kind: str) -> list[Any]:
        return [model.status == "active"] if kind in {"profile", "fact"} else []

    def _groups(self, scope: ConsoleScope, query: str | None = None):
        branches = []
        sources = [
            (orm.MemsL1Episodic, "l1", "created_at"),
            *KNOWLEDGE_MODELS,
            (orm.MemsL3Archive, "l3", "archived_at"),
        ]
        kinds = ("l1", "profile", "fact", "event", "summary", "l3")
        for model, kind, timestamp in sources:
            identity = [getattr(model, name) for name in IDENTITY_COLUMNS]
            predicates = self._where(model, scope) + self._active(model, kind)
            if query:
                # Treat wildcard characters literally, not as unbounded patterns.
                escaped = query.replace("!", "!!").replace("%", "!%").replace("_", "!_")
                predicates.append(model.agent_id.ilike(f"%{escaped}%", escape="!"))
            branches.append(
                select(
                    *identity,
                    *[
                        (func.count() if name == kind else literal(0)).label(name + "_count")
                        for name in kinds
                    ],
                    func.max(getattr(model, timestamp)).label("last_activity_at"),
                    (func.max(model.version) if kind == "profile" else literal(None)).label(
                        "version"
                    ),
                )
                .where(*predicates)
                .group_by(*identity)
            )
        records = union_all(*branches).subquery()
        identity = [records.c[name] for name in IDENTITY_COLUMNS]
        return select(
            *identity,
            *[func.sum(records.c[name + "_count"]).label(name + "_count") for name in kinds],
            func.max(records.c.last_activity_at).label("last_activity_at"),
            func.max(records.c.version).label("version"),
        ).group_by(*identity)

    def metrics(
        self, scope: ConsoleScope, since: datetime, archive_cutoff: datetime, now: datetime
    ) -> dict[str, Any]:
        l1 = orm.MemsL1Episodic
        row = (
            self._session.execute(
                select(
                    func.count().label("l1_total"),
                    func.count().filter(l1.created_at >= since).label("l1_new"),
                    func.count()
                    .filter(l1.vector_status == "pending", l1.is_archived.is_(False))
                    .label("pending_vector"),
                    func.count()
                    .filter(l1.vector_status == "failed", l1.is_archived.is_(False))
                    .label("failed_vector"),
                    func.count()
                    .filter(l1.is_distilled.is_(False), l1.is_archived.is_(False))
                    .label("pending_distill"),
                    func.count()
                    .filter(l1.created_at < archive_cutoff, l1.is_archived.is_(False))
                    .label("pending_archive"),
                    func.count().filter(l1.is_archived.is_(True)).label("archived_l1"),
                ).where(*self._where(l1, scope))
            )
            .mappings()
            .one()
        )
        memory = dict(row)
        knowledge = {}
        for model, kind, _timestamp in KNOWLEDGE_MODELS:
            knowledge[kind] = self._session.execute(
                select(func.count())
                .select_from(model)
                .where(*self._where(model, scope), *self._active(model, kind))
            ).scalar_one()
        archive = orm.MemsL3Archive
        archived = (
            self._session.execute(
                select(
                    func.count().label("archive_batches"),
                    func.coalesce(func.sum(archive.record_count), 0).label("archive_records"),
                    func.count().filter(archive.archived_at >= since).label("archive_batches_new"),
                ).where(*self._where(archive, scope))
            )
            .mappings()
            .one()
        )
        memory.update(archived)
        outbox = orm.MemsOutbox
        rows = self._session.execute(
            select(
                outbox.event_type,
                outbox.status,
                func.count().label("count"),
            )
            .where(*self._where(outbox, scope))
            .group_by(outbox.event_type, outbox.status)
        ).all()
        distribution: dict[str, dict[str, int]] = {}
        for event_type, status, count in rows:
            distribution.setdefault(event_type, {})[status] = count
        oldest = self._session.execute(
            select(func.min(outbox.created_at)).where(
                *self._where(outbox, scope), outbox.status == "pending", outbox.dead.is_(False)
            )
        ).scalar_one()
        memory["recent_failures"] = self._session.execute(
            select(func.count())
            .select_from(outbox)
            .where(*self._where(outbox, scope), outbox.dead.is_(True), outbox.dead_at >= since)
        ).scalar_one()
        return {
            "memory": memory,
            "knowledge": knowledge,
            "outbox": distribution,
            "oldest_pending_at": oldest,
        }

    def agents(
        self, scope: ConsoleScope, query: str | None, limit: int, after: list[str] | None
    ) -> list[ConsoleAgentItem]:
        grouped = self._groups(scope, query).subquery()
        # Include the tenant and nullness to distinguish identical cross-tenant identities.
        order = [
            func.coalesce(grouped.c.tenant_id, ""),
            grouped.c.tenant_id.is_not(None),
            grouped.c.agent_id,
            func.coalesce(grouped.c.user_id, ""),
            grouped.c.user_id.is_not(None),
            func.coalesce(grouped.c.namespace, ""),
        ]
        statement = select(grouped)
        if after is not None:
            tenant = json.loads(after[0])
            user = json.loads(after[2])
            namespace = (
                MemoryNamespace.build(
                    tenant_id=tenant,
                    user_id=user,
                    agent_id=after[1],
                    path=tuple(json.loads(after[3])),
                ).key
                if after[3]
                else ""
            )
            statement = statement.where(
                tuple_(*order)
                > (
                    tenant or "",
                    tenant is not None,
                    after[1],
                    user or "",
                    user is not None,
                    namespace,
                )
            )
        rows = self._session.execute(statement.order_by(*order).limit(limit)).all()
        if not rows:
            return []

        def current_page(model: Any):
            return or_(
                *[
                    and_(
                        *[
                            getattr(model, name).is_not_distinct_from(getattr(row, name))
                            for name in IDENTITY_COLUMNS
                        ]
                    )
                    for row in rows
                ]
            )

        summary = orm.MemsL2Summary
        ranked = (
            select(
                *[getattr(summary, name) for name in IDENTITY_COLUMNS],
                summary.content,
                summary.last_verified_at,
                func.row_number()
                .over(
                    partition_by=[getattr(summary, name) for name in IDENTITY_COLUMNS],
                    order_by=[summary.last_verified_at.desc(), summary.id.desc()],
                )
                .label("position"),
            )
            .where(current_page(summary))
            .subquery()
        )
        latest = self._session.execute(select(ranked).where(ranked.c.position == 1)).all()
        summary_map = {
            tuple(getattr(row, name) for name in IDENTITY_COLUMNS): row for row in latest
        }
        evidence = union_all(
            *[
                select(
                    *[getattr(model, name) for name in IDENTITY_COLUMNS],
                    func.jsonb_array_elements_text(model.source_l1_ids).label("source_id"),
                ).where(current_page(model), *self._active(model, kind))
                for model, kind, _ in KNOWLEDGE_MODELS
            ]
        ).subquery()
        ids = [evidence.c[name] for name in IDENTITY_COLUMNS]
        sources = self._session.execute(
            select(
                *ids, func.count(func.distinct(evidence.c.source_id)).label("source_count")
            ).group_by(*ids)
        ).all()
        source_map = {
            tuple(getattr(row, name) for name in IDENTITY_COLUMNS): row.source_count
            for row in sources
        }
        result = []
        for row in rows:
            identity = tuple(getattr(row, name) for name in IDENTITY_COLUMNS)
            preview = summary_map.get(identity)
            result.append(
                ConsoleAgentItem(
                    key=hashlib.sha256(
                        json.dumps(identity, ensure_ascii=False).encode()
                    ).hexdigest(),
                    # Cursors contain public identity fields, never canonical storage keys.
                    sort_key=[
                        json.dumps(row.tenant_id, ensure_ascii=False),
                        row.agent_id,
                        json.dumps(row.user_id, ensure_ascii=False),
                        json.dumps(namespace_segments(row), ensure_ascii=False)
                        if row.namespace is not None
                        else "",
                    ],
                    organization_id=row.tenant_id,
                    tenant_id=row.tenant_id,
                    user_id=row.user_id,
                    agent_id=row.agent_id,
                    namespace_segments=namespace_segments(row),
                    l1_count=row.l1_count,
                    profile_count=row.profile_count,
                    fact_count=row.fact_count,
                    event_count=row.event_count,
                    summary_count=row.summary_count,
                    l2_count=row.profile_count
                    + row.fact_count
                    + row.event_count
                    + row.summary_count,
                    source_count=source_map.get(identity, 0),
                    summary=preview.content if preview else None,
                    version=row.version,
                    last_activity_at=row.last_activity_at,
                    updated_at=preview.last_verified_at if preview else None,
                )
            )
        return result

    def knowledge(
        self, scope: ConsoleScope, kind: str, limit: int, before_id: int | None
    ) -> list[ConsoleKnowledgeItem]:
        model = orm.MemsL2Profile if kind == "profile" else orm.MemsL2Summary
        fields = [
            model.id,
            model.tenant_id,
            model.user_id,
            model.agent_id,
            model.namespace,
            model.source_l1_ids,
            model.last_verified_at,
        ]
        if kind == "profile":
            fields.extend([model.value.label("summary"), model.first_seen_at, model.version, model.subject, model.subject_kind])
        else:
            fields.extend(
                [
                    model.content.label("summary"),
                    model.created_at.label("first_seen_at"),
                    literal(None).label("version"),
                    literal(None).label("subject"), literal(None).label("subject_kind"),
                ]
            )
        predicates = self._where(model, scope) + self._active(model, kind)
        if before_id is not None:
            predicates.append(model.id < before_id)
        rows = self._session.execute(
            select(*fields).where(*predicates).order_by(model.id.desc()).limit(limit)
        ).all()
        return [
            ConsoleKnowledgeItem(
                id=row.id,
                kind=kind,
                summary=row.summary,
                subject=row.subject, subject_kind=row.subject_kind,
                source_l1_ids=row.source_l1_ids or [],
                first_seen_at=row.first_seen_at,
                last_verified_at=row.last_verified_at,
                version=row.version,
                tenant_id=row.tenant_id,
                user_id=row.user_id,
                agent_id=row.agent_id,
                namespace_segments=namespace_segments(row),
            )
            for row in rows
        ]

    def archives(
        self,
        scope: ConsoleScope,
        start: datetime | None,
        end: datetime | None,
        limit: int,
        before_id: int | None,
    ) -> list[ConsoleArchiveItem]:
        model = orm.MemsL3Archive
        predicates = self._where(model, scope)
        if start is not None:
            predicates.append(model.archived_at >= start)
        if end is not None:
            predicates.append(model.archived_at < end)
        if before_id is not None:
            predicates.append(model.id < before_id)
        rows = self._session.execute(
            select(
                model.id,
                model.tenant_id,
                model.user_id,
                model.agent_id,
                model.namespace,
                model.time_period,
                model.record_count,
                model.archived_at,
            )
            .where(*predicates)
            .order_by(model.id.desc())
            .limit(limit)
        ).all()
        return [
            ConsoleArchiveItem(
                id=row.id,
                tenant_id=row.tenant_id,
                user_id=row.user_id,
                agent_id=row.agent_id,
                namespace_segments=namespace_segments(row),
                time_period=row.time_period,
                record_count=row.record_count,
                archived_at=row.archived_at,
            )
            for row in rows
        ]

    def _outbox_statement(self, scope: ConsoleScope):
        model = orm.MemsOutbox
        return select(
            model.id,
            model.event_type,
            model.aggregate_id,
            model.tenant_id,
            model.user_id,
            model.agent_id,
            model.namespace,
            model.status,
            model.attempts,
            model.available_at,
            model.created_at,
            model.dead,
            model.dead_at,
            model.owner.is_not(None).label("owner_present"),
            model.last_error.is_not(None).label("has_error"),
        ).where(*self._where(model, scope))

    def _outbox_item(self, row: Any) -> ConsoleOutboxItem:
        return ConsoleOutboxItem(
            id=row.id,
            event_type=row.event_type,
            aggregate_id="ref:" + hashlib.sha256(row.aggregate_id.encode()).hexdigest()[:16],
            tenant_id=row.tenant_id,
            user_id=row.user_id,
            agent_id=row.agent_id,
            namespace_segments=namespace_segments(row),
            status=row.status,
            attempts=row.attempts,
            available_at=row.available_at,
            created_at=row.created_at,
            dead=row.dead,
            dead_at=row.dead_at,
            owner_present=row.owner_present,
            last_error_category="processing_failed" if row.has_error else None,
        )

    def outbox_events(
        self,
        scope: ConsoleScope,
        status: str | None,
        event_type: str | None,
        limit: int,
        before_id: int | None,
    ) -> list[ConsoleOutboxItem]:
        model = orm.MemsOutbox
        statement = self._outbox_statement(scope)
        if status:
            statement = statement.where(model.status == status)
        if event_type:
            statement = statement.where(model.event_type == event_type)
        if before_id is not None:
            statement = statement.where(model.id < before_id)
        rows = self._session.execute(statement.order_by(model.id.desc()).limit(limit)).all()
        return [self._outbox_item(row) for row in rows]

    def outbox_event(self, scope: ConsoleScope, event_id: int) -> ConsoleOutboxDetail | None:
        row = self._session.execute(
            self._outbox_statement(scope).where(orm.MemsOutbox.id == event_id)
        ).first()
        if row is None:
            return None
        return ConsoleOutboxDetail(
            **self._outbox_item(row).model_dump(),
            lease_until=row.available_at if row.status == "claimed" else None,
        )

    def traces(self, scope: ConsoleScope, limit: int) -> list[ConsoleTraceRecord]:
        model = orm.MemsL1Episodic
        rows = self._session.execute(
            select(
                model.id,
                model.agent_id,
                model.tenant_id,
                model.user_id,
                model.namespace,
                model.created_at,
                model.vector_status,
                model.archive_status,
                model.is_distilled,
                model.is_archived,
            )
            .where(*self._where(model, scope))
            .order_by(model.id.desc())
            .limit(limit)
        ).all()
        result = []
        for row in rows:
            failed = row.vector_status == "failed" or row.archive_status == "failed"
            step = (
                "L3 已归档"
                if row.is_archived
                else "L2 已蒸馏"
                if row.is_distilled
                else "向量已同步"
                if row.vector_status == "ready"
                else "向量同步"
            )
            result.append(
                ConsoleTraceRecord(
                    id=str(row.id),
                    agent=row.agent_id,
                    tenant_id=row.tenant_id,
                    user_id=row.user_id,
                    namespace_segments=namespace_segments(row),
                    step=step,
                    status="处理失败"
                    if failed
                    else "完成"
                    if row.is_archived
                    else "已蒸馏"
                    if row.is_distilled
                    else "已同步"
                    if row.vector_status == "ready"
                    else "待同步",
                    steps=[
                        f"L1 主记录已提交 · {row.created_at.isoformat()}",
                        f"向量副本 · {row.vector_status}",
                        "L2 蒸馏 · " + ("已完成" if row.is_distilled else "尚未完成"),
                        "L3 归档 · " + ("已完成" if row.is_archived else row.archive_status),
                    ],
                )
            )
        return result
