"""Thin HTTP router for the Mems public API."""

from __future__ import annotations

import logging
from uuid import uuid4
from typing import Annotated

from fastapi import APIRouter, Body, Depends, HTTPException, Path, Query, Request, Response
from fastapi.responses import JSONResponse

from mems.application.commands import (
    MemsSearchResponse,
    MemsWriteResponse,
    SearchResultItem,
    MemoryResponse,
    MonitorStatusResponse,
)
from mems.application.search_service import SearchMemoryService
from mems.application.memory_read_service import ReadMemoryService
from mems.application.status_service import StatusApplicationService
from mems.application.write_service import WriteMemoryService
from mems.domain.identity import MemoryIdentity
from mems.interfaces.api.resource_urls import resource_url
from mems.interfaces.api.dependencies import (
    get_search_service,
    get_memory_read_service,
    get_status_service,
    get_write_service,
)
from mems.interfaces.api.schemas import (
    MemsSearchRequest,
    MemsWriteRequest,
    MemoryReadRequest,
)


logger = logging.getLogger(__name__)
router = APIRouter(prefix="/v1/memories", tags=["Memories"])
monitor_router = APIRouter(prefix="/v1/mems", tags=["System"])


def _request_id(request: Request) -> str:
    request_id = getattr(request.state, "request_id", None)
    if not request_id:
        request_id = request.headers.get("x-request-id")
    return request_id or uuid4().hex


def _internal_error(request: Request) -> JSONResponse:
    return JSONResponse(
        status_code=500,
        headers={"Cache-Control": "no-store"},
        content={
            "detail": "Internal server error",
            "request_id": _request_id(request),
        },
    )


WRITE_MEMORY_EXAMPLE = {
    "summary": "Remember memory content / 写入记忆内容",
    "value": {
        "tenant_id": "tenant_demo",
        "user_id": "user_alice",
        "agent_id": "support_agent",
        "session_id": "session_20260401_001",
        "namespace": ["projects", "prj_demo"],
        "content": "The user likes Rust and concise answers.",
        "messages": [
            {
                "role": "user",
                "content": "Remember that I like Rust and concise answers.",
            },
            {"role": "assistant", "content": "Stored. I will keep replies concise."},
        ],
        "ttl_seconds": 1800,
        "importance_score": 0.5,
    },
}

SEARCH_MEMORY_EXAMPLE = {
    "summary": "Hybrid memory search / 混合记忆检索",
    "value": {
        "tenant_id": "tenant_demo",
        "user_id": "user_alice",
        "agent_id": "support_agent",
        "namespace": ["projects", "prj_demo"],
        "query": "What programming language does the user prefer?",
        "top_k": 5,
    },
}

WRITE_MEMORY_RESPONSE_EXAMPLE = {
    "content": {
        "application/json": {
            "example": {
                "success": True,
                "tenant_id": "tenant_demo",
                "user_id": "user_alice",
                "agent_id": "support_agent",
                "session_id": "session_20260401_001",
                "namespace": ["projects", "prj_demo"],
                "importance_score": 0.5,
                "content": "The user likes Rust and concise answers.",
                "messages": [
                    {
                        "role": "user",
                        "content": "Remember that I like Rust and concise answers.",
                    },
                    {
                        "role": "assistant",
                        "content": "Stored. I will keep replies concise.",
                    },
                ],
                "appended_count": 2,
                "persisted_to_l1": True,
                "hot_cache_written": True,
                "id": 101,
                "l1_id": 101,
                "message": "Memory remembered and persisted to L1",
            }
        }
    }
}

MEMS_STATUS_RESPONSE_EXAMPLE = {
    "content": {
        "application/json": {
            "example": {
                "status": "healthy",
                "version": "0.1.0",
                "timestamp": "2026-04-01T10:00:00Z",
                "checks": {
                    "database": {"status": "healthy", "detail": None},
                    "redis": {"status": "healthy", "detail": None},
                    "qdrant": {"status": "healthy", "detail": None},
                    "scheduler": {"status": "healthy", "detail": None},
                },
                "pipeline": {
                    "pending_distill": 3,
                    "pending_archive": 1,
                    "recent_failures": 0,
                    "l0_pipeline_enabled": False,
                    "profile_items": 12,
                    "fact_items": 24,
                    "summary_items": 4,
                    "conflict_count": 1,
                    "stale_profile_items": 0,
                    "stale_fact_items": 2,
                    "stale_summary_items": 0,
                },
            }
        }
    }
}

SEARCH_MEMORY_RESPONSE_EXAMPLE = {
    "content": {
        "application/json": {
            "example": {
                "query": "What programming language does the user prefer?",
                "results": [
                    {
                        "source": "l2_profile",
                        "content": "like technology Rust",
                        "score": 1.0,
                        "source_l1_ids": [101],
                        "created_at": "2026-04-01T10:00:00Z",
                        "tenant_id": "tenant_demo",
                        "user_id": "user_alice",
                    },
                    {
                        "source": "l1_episodic",
                        "content": "user: Remember that I like Rust and concise answers.",
                        "score": 0.8,
                        "source_l1_ids": [101],
                        "session_id": "session_20260401_001",
                        "created_at": "2026-04-01T10:00:00Z",
                        "tenant_id": "tenant_demo",
                        "user_id": "user_alice",
                    },
                ],
                "total": 2,
            }
        }
    }
}

TURN_WRITE_RESPONSE_EXAMPLE = {
    "content": {
        "application/json": {
            "example": {
                "success": True,
                "tenant_id": "tenant_demo",
                "user_id": "user_alice",
                "agent_id": "support_agent",
                "session_id": "session_20260401_001",
                "namespace": ["projects", "prj_demo"],
                "importance_score": 0.5,
                "content": "user: Please answer in Chinese.\nassistant: 好的，我会继续使用中文回答。",
                "messages": [
                    {"role": "user", "content": "Please answer in Chinese."},
                    {"role": "assistant", "content": "好的，我会继续使用中文回答。"},
                ],
                "appended_count": 2,
                "persisted_to_l1": True,
                "hot_cache_written": True,
                "id": 102,
                "l1_id": 102,
                "message": "Memory remembered and persisted to L1",
            }
        }
    }
}


def _to_write_command(request: MemsWriteRequest):
    from mems.application.commands import WriteMemoryCommand

    return WriteMemoryCommand(
        tenant_id=request.tenant_id,
        user_id=request.user_id,
        agent_id=request.agent_id,
        session_id=request.session_id,
        namespace=request.namespace,
        content=request.content,
        messages=[message.model_dump() for message in request.messages],
        ttl_seconds=request.ttl_seconds,
        importance_score=request.importance_score,
    )


def _to_search_command(request: MemsSearchRequest):
    from mems.application.commands import SearchMemoryCommand

    return SearchMemoryCommand(
        tenant_id=request.tenant_id,
        user_id=request.user_id,
        agent_id=request.agent_id,
        namespace=request.namespace,
        query=request.query,
        top_k=request.top_k,
        max_context_chars=request.max_context_chars,
    )


@router.post(
    "",
    status_code=201,
    name="create_memory",
    response_model=MemsWriteResponse,
    summary="Remember memory / 写入记忆",
    description=(
        "Persist the primary L1 SQL record and Outbox events, then update L0 hot memory on a best-effort basis. "
        "Optional namespace path segments select an exact partition; authorize the business context before sending them. "
        "Mems stores memories and leaves runtime state to the caller.\n\n"
        "可选 namespace 路径段用于精确选择分区；传入前应由调用方完成业务授权。Mems 只处理记忆，运行时状态由调用方管理。"
    ),
    responses={
        413: {"description": "Request body exceeds the configured size limit"},
        500: {"description": "Memory persistence failed"},
        201: {
            "description": "Memory resource created; Location identifies its exact scope.",
            "headers": {"Location": {"schema": {"type": "string"}}},
            **TURN_WRITE_RESPONSE_EXAMPLE,
        }
    },
)
async def create_memory(
    http_request: Request,
    response: Response,
    request: MemsWriteRequest = Body(
        openapi_examples={"basic": WRITE_MEMORY_EXAMPLE},  # type: ignore[dict-item]
    ),
    service: WriteMemoryService = Depends(get_write_service),
):
    try:
        result = await service.remember(_to_write_command(request))
        if not result.persisted_to_l1 or result.l1_id is None:
            raise RuntimeError("Memory was not persisted")
        identity = MemoryIdentity(
            tenant_id=request.tenant_id, user_id=request.user_id, agent_id=request.agent_id,
            namespace_segments=tuple(request.namespace),
        )
        response.headers["Location"] = resource_url(f"/v1/memories/{result.l1_id}", identity)
        response.headers["Cache-Control"] = "no-store"
        return MemsWriteResponse(id=result.l1_id, **result.model_dump())
    except Exception as exc:
        logger.error(
            "Failed to write memory",
            exc_info=True,
            extra={"event": "memory.write.failed", "error_type": type(exc).__name__},
        )
        return _internal_error(http_request)


@router.post(
    "/search",
    operation_id="search",
    response_model=MemsSearchResponse,
    summary="Search memories / 记忆检索",
    description=(
        "Search L0/L1/L2 using exact BM25 and hierarchical RRF with vector and complete-entity candidates. By default L2 vector hits support existing L1 candidates, frequent entities receive less weight and L2 knowledge can still be returned directly. Optional server modes protect complementary L2 results and discount conflicting named subjects. Optional max_context_chars bounds whole records (default 32000 Unicode characters including separators); top_k remains 5. "
        "Use the same optional namespace path used for writes; it selects one exact partition. Archived L1 records are excluded from default online recall.\n\n"
        "跨 L0/L1/L2 使用精确 BM25、向量及完整实体候选分层 RRF 召回。默认用 L2 向量命中为已有 L1 来源加分，降低高频实体权重并保留知识直返。可选服务端模式补充缺失来源的 L2 知识并降低主体冲突项的直返分。去重后按字符预算返回完整正文；max_context_chars 默认使用服务端 32000 上限。"
        "查询应使用写入时相同的可选 namespace 路径，精确检索对应分区。默认不会召回已归档的 L1 记录。"
    ),
    responses={
        413: {"description": "Request body exceeds the configured size limit"},
        500: {"description": "Memory search failed"},
        200: {
            "description": "Ranked hybrid memory results.",
            **SEARCH_MEMORY_RESPONSE_EXAMPLE,
        }
    },
)
async def search(
    http_request: Request,
    response: Response,
    request: MemsSearchRequest = Body(
        openapi_examples={"basic": SEARCH_MEMORY_EXAMPLE},  # type: ignore[dict-item]
    ),
    service: SearchMemoryService = Depends(get_search_service),
):
    try:
        response.headers["Cache-Control"] = "no-store"
        result = await service.search(_to_search_command(request))
        items = [
            SearchResultItem(
                source=item.source,
                content=item.content,
                score=item.score,
                created_at=item.created_at,
                source_l1_ids=item.source_l1_ids,
                session_id=item.session_id,
                tenant_id=item.tenant_id,
                user_id=item.user_id,
            )
            for item in result.items
        ]
        return MemsSearchResponse(query=result.query, results=items, total=result.total)
    except Exception as exc:
        logger.error(
            "Failed to search memories",
            extra={"event": "memory.search.failed", "error_type": type(exc).__name__},
        )
        return _internal_error(http_request)


@router.get(
    "/{memory_id}", response_model=MemoryResponse, name="get_memory",
    summary="Read one memory / 读取一条记忆",
    description="Read the persisted L1 resource, including archived records, in one exact identity and namespace.",
    responses={404: {"description": "Memory not found in this partition"}, 500: {"description": "Memory unavailable"}},
)
def get_memory(
    http_request: Request, response: Response,
    memory_id: Annotated[int, Path(gt=0, le=2**63 - 1)],
    scope: Annotated[MemoryReadRequest, Query()],
    service: ReadMemoryService = Depends(get_memory_read_service),
):
    response.headers["Cache-Control"] = "no-store"
    identity = MemoryIdentity(
        tenant_id=scope.tenant_id, user_id=scope.user_id, agent_id=scope.agent_id,
        namespace_segments=tuple(scope.namespace),
    )
    try:
        result = service.read(memory_id, identity)
    except Exception as exc:
        logger.error("Failed to read memory", extra={"event": "memory.read.failed", "error_type": type(exc).__name__})
        return _internal_error(http_request)
    if result is None:
        raise HTTPException(status_code=404, detail="Memory not found", headers={"Cache-Control": "no-store"})
    return result


@monitor_router.get(
    "/status",
    response_model=MonitorStatusResponse,
    summary="System status / 系统状态",
    description=(
        "Return component health checks together with memory-pipeline metrics such as pending distillation, pending archive, and stale knowledge counts.\n\n"
        "返回组件健康检查结果，以及记忆流水线指标，例如待蒸馏数量、待归档数量和陈旧知识数量。"
    ),
    responses={
        200: {
            "description": "Component health checks and pipeline metrics.",
            **MEMS_STATUS_RESPONSE_EXAMPLE,
        }
    },
)
async def mems_status(
    service: StatusApplicationService = Depends(get_status_service),
):
    return await service.status()


@monitor_router.get("/health")
async def health_check() -> dict[str, str]:
    return {"status": "healthy", "version": "0.1.0"}
