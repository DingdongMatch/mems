"""Public, exact-partition L2 knowledge reads."""

from __future__ import annotations

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response

from mems.application.commands import MemsKnowledgeReadResponse, ReadKnowledgeCommand
from mems.application.knowledge_read_service import InvalidKnowledgeCursor, ReadKnowledgeService
from mems.interfaces.api.dependencies import get_knowledge_read_service
from mems.interfaces.api.memories import _internal_error
from mems.interfaces.api.schemas import MemsKnowledgeReadRequest

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/v1/knowledge", tags=["Knowledge"])


@router.get(
    "",
    response_model=MemsKnowledgeReadResponse,
    response_model_exclude_unset=True,
    summary="Read L2 profiles and summaries / 读取 L2 用户画像和摘要",
    description=(
        "Read active profiles and stored summaries directly from SQL in an exact "
        "tenant/user/agent/namespace partition. user_id and agent_id are required. "
        "Omitted tenant_id matches only NULL tenant; omitted namespace selects the default "
        "partition. Authorize identity and namespace in the caller application. "
        "Profile subject_kind is owner, named, or legacy_unknown; subject is the display name. "
        "Profiles sort by category/key/id ascending; summaries by created_at/id descending. "
        "Each section has its own cursor bound to the partition and section. "
        "Summary entries are source-derived summaries, not a complete user overview. "
        "Reads do not call an LLM or trigger distillation.\n\n"
        "精确读取指定分区的有效画像和已有摘要，独立游标分页。摘要列表不代表完整用户总览。"
    ),
    responses={
        422: {"description": "Invalid request or cursor / 请求或游标无效"},
        500: {"description": "Knowledge unavailable / 知识读取失败"},
    },
)
def read_knowledge(
    http_request: Request,
    response: Response,
    request: Annotated[MemsKnowledgeReadRequest, Query()],
    service: ReadKnowledgeService = Depends(get_knowledge_read_service),
):
    response.headers["Cache-Control"] = "no-store"
    try:
        return service.read(ReadKnowledgeCommand(
            tenant_id=request.tenant_id, user_id=request.user_id, agent_id=request.agent_id,
            namespace=request.namespace, include=request.include,
            profiles={"limit": request.profiles_limit, "cursor": request.profiles_cursor},
            summaries={"limit": request.summaries_limit, "cursor": request.summaries_cursor},
        ))
    except InvalidKnowledgeCursor as exc:
        raise HTTPException(
            status_code=422,
            detail=str(exc),
            headers={"Cache-Control": "no-store"},
        ) from exc
    except Exception as exc:
        logger.error(
            "Failed to read L2 knowledge",
            exc_info=True,
            extra={"event": "knowledge.read.failed", "error_type": type(exc).__name__},
        )
        error = _internal_error(http_request)
        error.headers["Cache-Control"] = "no-store"
        return error
