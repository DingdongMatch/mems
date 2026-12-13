"""Create synchronous re-distillation runs and retain their observable outcomes."""

from datetime import datetime
import logging

from mems.application.commands import RedistillationRunResponse, RedistillResponse
from mems.application.redistill_service import (
    RedistillApplicationService, RedistillationFailed, RedistillationUnavailable,
)
from mems.domain.identity import MemoryIdentity
from mems.domain.ports import Clock, RedistillationRunRepository, UnitOfWork
from mems.domain.redistillation import RedistillationRun

logger = logging.getLogger(__name__)


def run_response(run: RedistillationRun) -> RedistillationRunResponse:
    result = run.result or {
        "success": False, "attempted": 0, "failed": 0, "processed": 0,
        "created": 0, "updated": 0, "skipped": 0, "message": "Run in progress",
    }
    return RedistillationRunResponse(
        **result, id=run.id, status=run.status, tenant_id=run.tenant_id,
        user_id=run.user_id, agent_id=run.agent_id,
        namespace=list(run.identity.namespace_segments), model=run.model,
        created_at=run.created_at, completed_at=run.completed_at, error_code=run.error_code,
    )


class RedistillationRunFailed(Exception):
    def __init__(self, run: RedistillationRunResponse):
        super().__init__("Re-distillation run failed")
        self.run = run


class ReadRedistillationRunService:
    def __init__(self, runs: RedistillationRunRepository):
        self._runs = runs

    def read(self, run_id: str, identity: MemoryIdentity) -> RedistillationRunResponse | None:
        run = self._runs.get(run_id, identity)
        return run_response(run) if run is not None else None


class CreateRedistillationRunService:
    def __init__(
        self, processor: RedistillApplicationService, runs: RedistillationRunRepository,
        uow: UnitOfWork, clock: Clock, model: str, enabled: bool,
    ):
        self._processor, self._runs, self._uow = processor, runs, uow
        self._clock, self._model, self._enabled = clock, model, enabled

    async def create(
        self, identity: MemoryIdentity, *, start: datetime | None = None,
        end: datetime | None = None, min_importance: float = 0.0,
        batch_size: int | None = None,
    ) -> RedistillationRunResponse:
        if not self._enabled:
            raise RedistillationUnavailable("LLM is not configured; distillation is disabled")
        if identity.tenant_id is None or identity.user_id is None:
            raise ValueError("Re-distillation requires tenant_id and user_id")
        run = RedistillationRun(
            tenant_id=identity.tenant_id, user_id=identity.user_id, agent_id=identity.agent_id,
            namespace=identity.namespace_key, model=self._model, created_at=self._clock.now(),
            parameters={
                "start_date": start.isoformat() if start is not None else None,
                "end_date": end.isoformat() if end is not None else None,
                "min_importance": min_importance, "batch_size": batch_size,
            },
        )
        self._runs.add(run)
        self._uow.commit()
        try:
            result = await self._processor.run(
                identity, start=start, end=end, min_importance=min_importance, batch_size=batch_size,
            )
            run.status = "completed" if result.success else "partially_failed"
        except RedistillationFailed as exc:
            result = exc.result
            run.status, run.error_code = "failed", "run_failed"
        except Exception as exc:
            self._uow.rollback()
            logger.error("Re-distillation run failed", extra={
                "event": "redistillation_run.failed", "error_type": type(exc).__name__,
            })
            result = RedistillResponse(
                success=False, processed=0, created=0, updated=0, skipped=0,
                message="Re-distillation failed",
            )
            run.status = "failed"
            run.error_code = "llm_unavailable" if isinstance(exc, RedistillationUnavailable) else "run_failed"
        run.result = result.model_dump(mode="json")
        run.completed_at = self._clock.now()
        self._runs.save(run)
        self._uow.commit()
        response = run_response(run)
        if run.status == "failed":
            raise RedistillationRunFailed(response)
        return response
