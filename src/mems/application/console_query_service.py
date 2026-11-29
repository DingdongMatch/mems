"""Read-only console use cases; depends only on domain contracts."""

from __future__ import annotations

import base64
import hashlib
import json
import logging
from dataclasses import asdict
from datetime import datetime, timedelta
from typing import Any, Callable, TypeVar

from mems.domain.console import (
    ConsoleAgentsResponse,
    ConsoleArchivesResponse,
    ConsoleEnvelope,
    ConsoleKnowledgeResponse,
    ConsoleOutboxDetail,
    ConsoleOutboxResponse,
    ConsoleOverviewResponse,
    ConsolePipelineLayer,
    ConsolePipelineResponse,
    ConsoleScope,
    ConsoleServiceItem,
    ConsoleServicesResponse,
)
from mems.domain.ports import Clock, ConsoleHealthPort, ConsoleReadRepository

logger = logging.getLogger(__name__)
T = TypeVar("T")


class InvalidConsoleCursor(ValueError):
    pass


class ConsoleQueryService:
    def __init__(
        self,
        repository: ConsoleReadRepository,
        health: ConsoleHealthPort,
        clock: Clock,
        *,
        archive_days: int,
        configuration: dict[str, Any],
    ) -> None:
        self._repository = repository
        self._health = health
        self._clock = clock
        self._archive_days = archive_days
        self._configuration = configuration

    def _fingerprint(self, scope: ConsoleScope, kind: str, filters: dict[str, Any]) -> str:
        value = json.dumps(
            [asdict(scope), kind, filters], sort_keys=True, ensure_ascii=False, default=str
        )
        return hashlib.sha256(value.encode()).hexdigest()

    def _decode_cursor(self, cursor: str | None, fingerprint: str, *, agent: bool = False) -> Any:
        if cursor is None:
            return None
        try:
            if len(cursor) > 4096:
                raise ValueError
            raw = base64.b64decode(cursor + "=" * (-len(cursor) % 4), altchars=b"-_", validate=True)
            value = json.loads(raw)
            if value["v"] != 2 or value["scope"] != fingerprint:
                raise ValueError
            key = value["key"]
            if agent:
                if (
                    not isinstance(key, list)
                    or len(key) != 4
                    or not all(isinstance(part, str) for part in key)
                ):
                    raise ValueError
                tenant = json.loads(key[0])
                user = json.loads(key[2])
                path = json.loads(key[3]) if key[3] else []
                if (
                    (tenant is not None and not isinstance(tenant, str))
                    or (user is not None and not isinstance(user, str))
                    or not isinstance(path, list)
                    or not all(isinstance(part, str) for part in path)
                ):
                    raise ValueError
            elif type(key) is not int or key < 1:
                raise ValueError
            return key
        except (ValueError, TypeError, KeyError, IndexError, UnicodeError) as exc:
            raise InvalidConsoleCursor("Invalid cursor for the current filters") from exc

    def _cursor(self, key: Any, fingerprint: str) -> str:
        raw = json.dumps({"v": 2, "scope": fingerprint, "key": key}, ensure_ascii=False).encode()
        return base64.urlsafe_b64encode(raw).decode().rstrip("=")

    async def _envelope(self, scope: ConsoleScope) -> ConsoleEnvelope:
        checks = await self._health.checks()
        return ConsoleEnvelope(
            generated_at=self._clock.now(),
            organization_id=scope.tenant_id,
            all_tenants=scope.all_tenants,
            checks=checks,
            status="degraded"
            if any(
                item["status"] in {"unhealthy", "unavailable", "degraded"}
                for item in checks.values()
            )
            else "healthy",
        )

    def _read(self, envelope: ConsoleEnvelope, operation: Callable[[], T]) -> T | None:
        if envelope.checks.get("database", {}).get("status") != "healthy":
            return None
        try:
            return operation()
        except Exception as exc:
            # Log only the error category: SQL parameters can contain private data.
            logger.error(
                "Console read unavailable",
                extra={"event": "console.read.failed", "error_type": type(exc).__name__},
            )
            try:
                self._repository.rollback()
            except Exception:
                pass
            envelope.status = "degraded"
            envelope.checks["database"] = {
                "status": "unavailable",
                "detail": "SQL metrics unavailable",
            }
            return None

    def _metrics(
        self, envelope: ConsoleEnvelope, scope: ConsoleScope, hours: int = 24
    ) -> dict[str, Any] | None:
        now = envelope.generated_at
        return self._read(
            envelope,
            lambda: self._repository.metrics(
                scope, now - timedelta(hours=hours), now - timedelta(days=self._archive_days), now
            ),
        )

    def _layers(
        self, metrics: dict[str, Any] | None, envelope: ConsoleEnvelope
    ) -> list[ConsolePipelineLayer]:
        memory = metrics["memory"] if metrics else {}
        knowledge = metrics["knowledge"] if metrics else {}
        redis = envelope.checks.get("redis", {}).get("status")

        def number(key: str) -> str:
            value = memory.get(key)
            return f"{value:,}" if value is not None else "—"

        total_l2 = sum(knowledge.values()) if metrics else None
        return [
            ConsolePipelineLayer(
                layer="L0",
                title="热缓存",
                technology="Redis",
                count="—",
                description="仅检查健康，不扫描会话",
                state="依赖状态",
                state_value="在线" if redis == "healthy" else "不可用",
                color="accent",
            ),
            ConsolePipelineLayer(
                layer="L1",
                title="记忆账本",
                technology="SQL + Qdrant",
                count=number("l1_total"),
                total=memory.get("l1_total"),
                pending=memory.get("pending_vector"),
                failed=memory.get("failed_vector"),
                description="情景记忆 · 向量副本",
                state="待同步",
                state_value=number("pending_vector") + " 条",
                color="blue",
            ),
            ConsolePipelineLayer(
                layer="L2",
                title="知识层",
                technology="自动蒸馏",
                count=f"{total_l2:,}" if total_l2 is not None else "—",
                total=total_l2,
                pending=memory.get("pending_distill"),
                description="有效画像 · 事实 · 事件 · 摘要",
                state="待蒸馏 L1",
                state_value=number("pending_distill") + " 条",
                color="purple",
            ),
            ConsolePipelineLayer(
                layer="L3",
                title="长期档案",
                technology="JSONL",
                count=number("archive_records"),
                total=memory.get("archive_records"),
                pending=memory.get("pending_archive"),
                description="已提交归档批次的记录数",
                state="归档批次",
                state_value=number("archive_batches") + " 批",
                color="green",
            ),
        ]

    async def overview(self, scope: ConsoleScope, window: str) -> ConsoleOverviewResponse:
        envelope = await self._envelope(scope)
        metrics = self._metrics(envelope, scope, {"24h": 24, "7d": 168, "30d": 720}[window])
        agents = self._read(envelope, lambda: self._repository.agents(scope, None, 6, None))
        traces = self._read(envelope, lambda: self._repository.traces(scope, 6))
        return ConsoleOverviewResponse(
            **envelope.model_dump(),
            window=window,
            memory_counts=metrics["memory"] if metrics else self._unknown_memory(),
            outbox_counts=metrics["outbox"] if metrics else {},
            knowledge_counts=metrics["knowledge"]
            if metrics
            else {key: None for key in ("profile", "fact", "event", "summary")},
            agents=agents or [],
            traces=traces or [],
            layers=self._layers(metrics, envelope),
        )

    def _unknown_memory(self) -> dict[str, None]:
        return {
            key: None
            for key in (
                "l1_total",
                "l1_new",
                "pending_vector",
                "failed_vector",
                "pending_distill",
                "pending_archive",
                "archived_l1",
                "archive_batches",
                "archive_records",
                "archive_batches_new",
                "recent_failures",
            )
        }

    async def agents(
        self, scope: ConsoleScope, query: str | None, limit: int, cursor: str | None
    ) -> ConsoleAgentsResponse:
        fingerprint = self._fingerprint(scope, "agents", {"query": query})
        after = self._decode_cursor(cursor, fingerprint, agent=True)
        envelope = await self._envelope(scope)
        rows = (
            self._read(envelope, lambda: self._repository.agents(scope, query, limit + 1, after))
            or []
        )
        more = len(rows) > limit
        items = rows[:limit]
        return ConsoleAgentsResponse(
            **envelope.model_dump(),
            items=items,
            has_more=more,
            next_cursor=self._cursor(items[-1].sort_key, fingerprint) if more else None,
        )

    async def knowledge(
        self, scope: ConsoleScope, kind: str, limit: int, cursor: str | None
    ) -> ConsoleKnowledgeResponse:
        fingerprint = self._fingerprint(scope, "knowledge", {"type": kind})
        before = self._decode_cursor(cursor, fingerprint)
        envelope = await self._envelope(scope)
        rows = (
            self._read(envelope, lambda: self._repository.knowledge(scope, kind, limit + 1, before))
            or []
        )
        more = len(rows) > limit
        items = rows[:limit]
        return ConsoleKnowledgeResponse(
            **envelope.model_dump(),
            items=items,
            has_more=more,
            next_cursor=self._cursor(items[-1].id, fingerprint) if more else None,
        )

    async def pipeline(self, scope: ConsoleScope) -> ConsolePipelineResponse:
        envelope = await self._envelope(scope)
        metrics = self._metrics(envelope, scope)
        traces = self._read(envelope, lambda: self._repository.traces(scope, 20))
        return ConsolePipelineResponse(
            **envelope.model_dump(),
            layers=self._layers(metrics, envelope),
            traces=traces or [],
            outbox_by_type_status=metrics["outbox"] if metrics else {},
            oldest_pending_at=metrics["oldest_pending_at"] if metrics else None,
            l0_available=envelope.checks.get("redis", {}).get("status") == "healthy",
            memory_counts=metrics["memory"] if metrics else self._unknown_memory(),
        )

    async def archives(
        self,
        scope: ConsoleScope,
        start: datetime | None,
        end: datetime | None,
        limit: int,
        cursor: str | None,
    ) -> ConsoleArchivesResponse:
        fingerprint = self._fingerprint(scope, "archives", {"start": start, "end": end})
        before = self._decode_cursor(cursor, fingerprint)
        envelope = await self._envelope(scope)
        rows = (
            self._read(
                envelope, lambda: self._repository.archives(scope, start, end, limit + 1, before)
            )
            or []
        )
        more = len(rows) > limit
        items = rows[:limit]
        return ConsoleArchivesResponse(
            **envelope.model_dump(),
            items=items,
            has_more=more,
            next_cursor=self._cursor(items[-1].id, fingerprint) if more else None,
        )

    async def outbox_events(
        self,
        scope: ConsoleScope,
        status: str | None,
        event_type: str | None,
        limit: int,
        cursor: str | None,
    ) -> ConsoleOutboxResponse:
        fingerprint = self._fingerprint(
            scope, "outbox", {"status": status, "event_type": event_type}
        )
        before = self._decode_cursor(cursor, fingerprint)
        envelope = await self._envelope(scope)
        rows = (
            self._read(
                envelope,
                lambda: self._repository.outbox_events(
                    scope, status, event_type, limit + 1, before
                ),
            )
            or []
        )
        more = len(rows) > limit
        items = rows[:limit]
        return ConsoleOutboxResponse(
            **envelope.model_dump(),
            items=items,
            has_more=more,
            next_cursor=self._cursor(items[-1].id, fingerprint) if more else None,
        )

    async def outbox_event(
        self, scope: ConsoleScope, event_id: int
    ) -> tuple[ConsoleOutboxDetail | None, bool]:
        envelope = await self._envelope(scope)
        result = self._read(envelope, lambda: self._repository.outbox_event(scope, event_id))
        return result, envelope.checks.get("database", {}).get("status") != "healthy"

    async def services(self, scope: ConsoleScope) -> ConsoleServicesResponse:
        envelope = await self._envelope(scope)
        names = {
            "api": "Mems API",
            "database": "PostgreSQL",
            "redis": "Redis · L0",
            "qdrant": "Qdrant",
            "worker": "Outbox Worker",
            "scheduler": "Scheduler",
            "embedding": "Embedding",
            "llm": "LLM 蒸馏",
        }
        items = [
            ConsoleServiceItem(
                name=names.get(name, name),
                status=item["status"],
                value=item.get("value", item["status"]),
                note=item.get("detail") or "检查通过",
                checked_at=envelope.generated_at,
            )
            for name, item in envelope.checks.items()
        ]
        return ConsoleServicesResponse(
            **envelope.model_dump(), services=items, configuration=self._configuration
        )
