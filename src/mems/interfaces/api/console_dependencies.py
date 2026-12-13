"""Console access boundary and dependency composition."""

from __future__ import annotations

import logging
import secrets
import hashlib
import json

from fastapi import Depends, HTTPException, Query, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlmodel import Session

from mems.application.console_query_service import ConsoleQueryService
from mems.config import settings
from mems.domain.console import ConsolePrincipal, ConsoleScope
from mems.domain.identity import MemoryNamespace
from mems.domain.ports import (
    Clock,
    ConsoleHealthPort,
    ConsoleReadRepository,
    HealthCheckPort,
    SchedulerPort,
    VectorStorePort,
    WorkingMemoryStore,
)
from mems.infrastructure.external.console_health import ConsoleHealthProbe
from mems.infrastructure.persistence.database import get_session
from mems.infrastructure.persistence.repositories.console_read import SqlConsoleReadRepository
from mems.interfaces.api.dependencies import (
    get_clock_port,
    get_database_health,
    get_scheduler_port,
    get_vector_store,
    get_working_memory_store,
)

logger = logging.getLogger(__name__)
console_bearer = HTTPBearer(auto_error=False, scheme_name="ConsoleAccessToken")


def get_console_principal(
    credentials: HTTPAuthorizationCredentials | None = Depends(console_bearer),
) -> ConsolePrincipal:
    """Replaceable SSO boundary; shared bearer token supports internal deployments."""
    if not settings.CONSOLE_ENABLED:
        raise HTTPException(status_code=404, detail="Console is disabled")
    token = settings.CONSOLE_ACCESS_TOKEN.get_secret_value()
    if settings.APP_ENV == "production" and not token:
        raise HTTPException(status_code=503, detail="Console access is not configured")
    if token:
        if credentials is None or not secrets.compare_digest(
            credentials.credentials.encode(), token.encode()
        ):
            raise HTTPException(
                status_code=401,
                detail="Console authentication required",
                headers={"WWW-Authenticate": "Bearer"},
            )
    return ConsolePrincipal(
        organization_id=settings.CONSOLE_TENANT_ID,
        all_tenants=settings.CONSOLE_TENANT_ID is None,
    )


def get_console_scope(
    request: Request,
    principal: ConsolePrincipal = Depends(get_console_principal),
    tenant_id: str | None = Query(default=None, min_length=1, max_length=128),
    tenant_is_null: bool = Query(default=False),
    user_id: str | None = Query(default=None, min_length=1, max_length=128),
    query_agent: str | None = Query(default=None, alias="agent_id", min_length=1, max_length=128),
    namespace: list[str] | None = Query(default=None),
) -> ConsoleScope:
    if tenant_is_null and tenant_id is not None:
        raise HTTPException(status_code=422, detail="tenant_id and tenant_is_null conflict")
    if principal.all_tenants:
        selected_tenant = tenant_id
        all_tenants = tenant_id is None and not tenant_is_null
    else:
        if (tenant_id is not None and tenant_id != principal.organization_id) or (
            tenant_is_null and principal.organization_id is not None
        ):
            raise HTTPException(status_code=403, detail="Organization is outside the console scope")
        selected_tenant = principal.organization_id
        all_tenants = False
    agent_id = request.path_params.get("agent_id") or query_agent
    if request.path_params.get("agent_id") and query_agent and query_agent != agent_id:
        raise HTTPException(status_code=422, detail="Path and query agent_id must match")
    if any(
        value is not None and (not value.strip() or len(value) > 128)
        for value in (tenant_id, user_id, agent_id)
    ):
        raise HTTPException(status_code=422, detail="Invalid identity")
    segments = namespace or []
    if len(segments) > 16 or any(not part.strip() or len(part) > 128 for part in segments):
        raise HTTPException(status_code=422, detail="Invalid namespace segments")
    if segments and agent_id is None:
        raise HTTPException(
            status_code=422, detail="namespace requires agent_id and an exact identity"
        )
    if agent_id:
        if all_tenants:
            raise HTTPException(
                status_code=422,
                detail="Select tenant_id or tenant_is_null for an exact agent identity",
            )
        canonical = MemoryNamespace.build(
            tenant_id=selected_tenant,
            user_id=user_id,
            agent_id=agent_id,
            path=tuple(segments),
        )
        if len(canonical.key.encode("utf-8")) > 512:
            raise HTTPException(
                status_code=422, detail="canonical identity + namespace exceeds 512 UTF-8 bytes"
            )
    logger.info(
        "Console read",
        extra={
            "event": "console.read",
            "console_subject": principal.subject,
            "console_tenant_id": selected_tenant,
            "console_all_tenants": all_tenants,
            "console_user_id": user_id,
            "agent_id": agent_id,
            "console_namespace_hash": hashlib.sha256(json.dumps(segments).encode()).hexdigest()[
                :16
            ],
            "request_id": getattr(request.state, "request_id", None),
        },
    )
    return ConsoleScope(
        tenant_id=selected_tenant,
        user_id=user_id,
        agent_id=agent_id,
        namespace_segments=tuple(segments),
        all_tenants=all_tenants,
    )


def get_console_repository(session: Session = Depends(get_session)) -> ConsoleReadRepository:
    return SqlConsoleReadRepository(session)


def get_console_health(
    request: Request,
    database: HealthCheckPort = Depends(get_database_health),
    store: WorkingMemoryStore = Depends(get_working_memory_store),
    vector: VectorStorePort = Depends(get_vector_store),
    scheduler: SchedulerPort = Depends(get_scheduler_port),
) -> ConsoleHealthPort:
    task = getattr(request.app.state, "outbox_worker_task", None)
    return ConsoleHealthProbe(
        database,
        store,
        vector,
        scheduler,
        worker_enabled=settings.OUTBOX_WORKER_ENABLED,
        worker_running=task is not None and not task.done(),
        scheduler_enabled=settings.SCHEDULER_ENABLED,
        embedding_provider=settings.EMBEDDING_PROVIDER,
        llm_enabled=settings.LLM_PROVIDER == "openai"
        and bool(settings.OPENAI_LLM_API_KEY.get_secret_value()),
        archive_schedule=f"每日 {settings.ARCHIVE_CRON_HOUR:02d}:{settings.ARCHIVE_CRON_MINUTE:02d}（调度器时区）",
    )


def get_console_service(
    repository: ConsoleReadRepository = Depends(get_console_repository),
    health: ConsoleHealthPort = Depends(get_console_health),
    clock: Clock = Depends(get_clock_port),
) -> ConsoleQueryService:
    return ConsoleQueryService(
        repository,
        health,
        clock,
        archive_days=settings.ARCHIVE_DAYS,
        configuration={
            "environment": settings.APP_ENV,
            "outbox_worker_enabled": settings.OUTBOX_WORKER_ENABLED,
            "scheduler_enabled": settings.SCHEDULER_ENABLED,
            "archive_schedule": f"{settings.ARCHIVE_CRON_HOUR:02d}:{settings.ARCHIVE_CRON_MINUTE:02d}",
            "archive_days": settings.ARCHIVE_DAYS,
            "distill_threshold": settings.DISTILL_THRESHOLD,
            "distill_high_importance_threshold": str(settings.DISTILL_HIGH_IMPORTANCE_THRESHOLD),
            "request_max_bytes": settings.HTTP_REQUEST_MAX_BYTES,
            "memory_content_max_chars": settings.MEMORY_CONTENT_MAX_CHARS,
            "authentication": "bearer"
            if settings.CONSOLE_ACCESS_TOKEN.get_secret_value()
            else "local-development",
        },
    )
