"""Internal, global or tenant-scoped, read-only console endpoints."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal
import logging

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from starlette.responses import JSONResponse

from mems.application.console_query_service import ConsoleQueryService, InvalidConsoleCursor
from mems.domain.console import (
    ConsoleAgentsResponse,
    ConsoleArchivesResponse,
    ConsoleKnowledgeResponse,
    ConsoleOutboxDetail,
    ConsoleOutboxResponse,
    ConsoleOverviewResponse,
    ConsolePipelineResponse,
    ConsoleScope,
    ConsoleServicesResponse,
)
from mems.domain.outbox import OutboxEventType
from mems.interfaces.api.console_dependencies import get_console_scope, get_console_service

logger = logging.getLogger(__name__)


class ConsoleRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def handle(request):
            try:
                response = await handler(request)
            except InvalidConsoleCursor:
                response = JSONResponse(
                    status_code=422, content={"detail": "Invalid cursor for the current filters"}
                )
            except (HTTPException, RequestValidationError):
                raise
            except Exception as exc:
                logger.error(
                    "Console request failed",
                    extra={"event": "console.request.failed", "error_type": type(exc).__name__},
                )
                response = JSONResponse(
                    status_code=500,
                    content={
                        "detail": "Internal server error",
                        "request_id": getattr(request.state, "request_id", None),
                    },
                )
            response.headers["Cache-Control"] = "no-store"
            return response

        return handle


router = APIRouter(prefix="/v1/console", tags=["Console"], route_class=ConsoleRoute)


@router.get("/overview", response_model=ConsoleOverviewResponse)
async def overview(
    window: Literal["24h", "7d", "30d"] = "24h",
    scope: ConsoleScope = Depends(get_console_scope),
    service: ConsoleQueryService = Depends(get_console_service),
):
    return await service.overview(scope, window)


@router.get("/agents", response_model=ConsoleAgentsResponse)
async def agents(
    query: str | None = Query(default=None, max_length=128),
    limit: int = Query(default=20, ge=1, le=100),
    cursor: str | None = Query(default=None, max_length=4096),
    scope: ConsoleScope = Depends(get_console_scope),
    service: ConsoleQueryService = Depends(get_console_service),
):
    return await service.agents(scope, query, limit, cursor)


@router.get("/agents/{agent_id:path}/knowledge", response_model=ConsoleKnowledgeResponse)
async def agent_knowledge(
    agent_id: str,
    type: Literal["profile", "summary"] = "summary",
    limit: int = Query(default=20, ge=1, le=100),
    cursor: str | None = Query(default=None, max_length=4096),
    scope: ConsoleScope = Depends(get_console_scope),
    service: ConsoleQueryService = Depends(get_console_service),
):
    return await service.knowledge(scope, type, limit, cursor)


@router.get("/pipeline", response_model=ConsolePipelineResponse)
async def pipeline(
    scope: ConsoleScope = Depends(get_console_scope),
    service: ConsoleQueryService = Depends(get_console_service),
):
    return await service.pipeline(scope)


@router.get("/outbox-events", response_model=ConsoleOutboxResponse)
async def outbox_events(
    status: Literal["pending", "claimed", "done", "dead"] | None = None,
    event_type: OutboxEventType | None = None,
    limit: int = Query(default=20, ge=1, le=100),
    cursor: str | None = Query(default=None, max_length=4096),
    scope: ConsoleScope = Depends(get_console_scope),
    service: ConsoleQueryService = Depends(get_console_service),
):
    return await service.outbox_events(
        scope, status, event_type.value if event_type else None, limit, cursor
    )


@router.get("/outbox-events/{event_id}", response_model=ConsoleOutboxDetail)
async def outbox_event(
    event_id: int,
    scope: ConsoleScope = Depends(get_console_scope),
    service: ConsoleQueryService = Depends(get_console_service),
):
    item, unavailable = await service.outbox_event(scope, event_id)
    if unavailable:
        raise HTTPException(status_code=503, detail="Outbox status unavailable")
    if item is None:
        raise HTTPException(status_code=404, detail="Event not found")
    return item


@router.get("/archives", response_model=ConsoleArchivesResponse)
async def archives(
    start_date: datetime | None = None,
    end_date: datetime | None = None,
    limit: int = Query(default=20, ge=1, le=100),
    cursor: str | None = Query(default=None, max_length=4096),
    scope: ConsoleScope = Depends(get_console_scope),
    service: ConsoleQueryService = Depends(get_console_service),
):
    def utc(value: datetime | None):
        return (
            value.replace(tzinfo=timezone.utc)
            if value is not None and value.tzinfo is None
            else value
        )

    start, end = utc(start_date), utc(end_date)
    if start is not None and end is not None and start >= end:
        raise HTTPException(status_code=422, detail="start_date must precede end_date")
    return await service.archives(scope, start, end, limit, cursor)


@router.get("/services", response_model=ConsoleServicesResponse)
async def services(
    scope: ConsoleScope = Depends(get_console_scope),
    service: ConsoleQueryService = Depends(get_console_service),
):
    return await service.services(scope)
