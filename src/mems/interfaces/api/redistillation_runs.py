"""Create and inspect durable synchronous re-distillation runs."""

import logging
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse

from mems.application.commands import RedistillationRunResponse
from mems.application.redistill_service import RedistillationUnavailable
from mems.application.redistillation_runs_service import (
    CreateRedistillationRunService, ReadRedistillationRunService, RedistillationRunFailed,
)
from mems.domain.identity import MemoryIdentity
from mems.interfaces.api.dependencies import (
    get_redistillation_run_reader, get_redistillation_run_service,
)
from mems.interfaces.api.memories import _internal_error, _request_id
from mems.interfaces.api.resource_urls import resource_url
from mems.interfaces.api.schemas import RedistillationRunReadRequest, RedistillRequest

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/v1/redistillation-runs", tags=["Re-distillation"])


@router.post(
    "", status_code=201, response_model=RedistillationRunResponse,
    summary="Create a re-distillation run / 创建再蒸馏运行",
    description=(
        "Run synchronously and persist an inspectable result. Each source commits independently; "
        "completed batches with source failures return 201 with status=partially_failed. "
        "Run-level failures return 500 with committed counts and a Location; a disabled LLM returns 503. "
        "Identity and namespace select one exact partition. Date bounds are inclusive; "
        "naive timestamps use UTC and start_date must not exceed end_date. "
        "V2 preserves source language and verbatim evidence. No automatic historical rebuild occurs."
    ),
    responses={
        201: {"description": "Completed run created", "headers": {"Location": {"schema": {"type": "string"}}}},
        413: {"description": "Request too large"},
        500: {"description": "Run failed; existing progress is retained"},
        503: {"description": "Re-distillation is unavailable"},
    },
)
async def create_redistillation_run(
    http_request: Request, response: Response, request: RedistillRequest,
    service: CreateRedistillationRunService = Depends(get_redistillation_run_service),
):
    identity = MemoryIdentity(
        tenant_id=request.tenant_id, user_id=request.user_id, agent_id=request.agent_id,
        namespace_segments=tuple(request.namespace),
    )
    try:
        result = await service.create(
            identity, start=request.start_date, end=request.end_date,
            min_importance=request.min_importance, batch_size=request.batch_size,
        )
    except RedistillationUnavailable as exc:
        raise HTTPException(
            status_code=503, detail="Re-distillation is unavailable: LLM is disabled",
            headers={"Cache-Control": "no-store"},
        ) from exc
    except RedistillationRunFailed as exc:
        return JSONResponse(
            status_code=503 if exc.run.error_code == "llm_unavailable" else 500,
            content={
                **exc.run.model_dump(mode="json"), "detail": "Internal server error",
                "request_id": _request_id(http_request),
            },
            headers={
                "Cache-Control": "no-store",
                "Location": resource_url(f"/v1/redistillation-runs/{exc.run.id}", identity),
            },
        )
    except Exception as exc:
        logger.error("Failed to create re-distillation run", extra={
            "event": "memory.redistillation_run.failed", "error_type": type(exc).__name__,
        })
        return _internal_error(http_request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Location"] = resource_url(f"/v1/redistillation-runs/{result.id}", identity)
    return result


@router.get(
    "/{run_id}", response_model=RedistillationRunResponse,
    summary="Read a re-distillation run / 读取再蒸馏运行",
    responses={404: {"description": "Run not found in this partition"}, 500: {"description": "Run unavailable"}},
)
def get_redistillation_run(
    http_request: Request, response: Response, run_id: UUID,
    scope: Annotated[RedistillationRunReadRequest, Query()],
    service: ReadRedistillationRunService = Depends(get_redistillation_run_reader),
):
    identity = MemoryIdentity(
        tenant_id=scope.tenant_id, user_id=scope.user_id, agent_id=scope.agent_id,
        namespace_segments=tuple(scope.namespace),
    )
    response.headers["Cache-Control"] = "no-store"
    try:
        result = service.read(str(run_id), identity)
    except Exception as exc:
        logger.error("Failed to read re-distillation run", extra={
            "event": "memory.redistillation_run.read_failed", "error_type": type(exc).__name__,
        })
        return _internal_error(http_request)
    if result is None:
        raise HTTPException(status_code=404, detail="Run not found", headers={"Cache-Control": "no-store"})
    return result
