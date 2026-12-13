"""Persist and read re-distillation runs without exposing source content."""

from sqlmodel import select

from mems.domain.identity import MemoryIdentity
from mems.domain.redistillation import RedistillationRun
from mems.infrastructure.persistence.mappers import redistillation_run_from_orm
from mems.infrastructure.persistence.models import MemsRedistillationRun
from mems.infrastructure.persistence.repositories.base import SqlRepository


class SqlRedistillationRunRepository(SqlRepository):
    def add(self, run: RedistillationRun) -> None:
        self._session.add(MemsRedistillationRun(**run.model_dump()))
        self._session.flush()

    def save(self, run: RedistillationRun) -> None:
        row = self._session.get(MemsRedistillationRun, run.id)
        if row is None:
            raise ValueError("Re-distillation run not found")
        row.sqlmodel_update(run.model_dump())
        self._session.add(row)
        self._session.flush()

    def get(self, run_id: str, identity: MemoryIdentity) -> RedistillationRun | None:
        model = MemsRedistillationRun
        row = self._session.exec(select(model).where(
            model.id == run_id, model.tenant_id == identity.tenant_id,
            model.user_id == identity.user_id, model.agent_id == identity.agent_id,
            model.namespace == identity.namespace_key,
        )).first()
        return redistillation_run_from_orm(row) if row is not None else None
