"""Re-distillation progress repository."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional, cast

from sqlalchemy.dialects.postgresql import insert
from sqlmodel import select

from mems.infrastructure.persistence import models
from mems.infrastructure.persistence.repositories.base import SqlRepository

orm = cast(Any, models)


class SqlRedistillProgressRepository(SqlRepository):
    """SQLModel-backed re-distillation progress repository."""

    def exists(self, content_hash: str, model: str, pipeline_version: str = "legacy", context_fingerprint: str = "legacy") -> bool:
        row = self._session.exec(
            select(orm.MemsRedistillProgress).where(
                orm.MemsRedistillProgress.content_hash == content_hash,
                orm.MemsRedistillProgress.model == model,
                orm.MemsRedistillProgress.pipeline_version == pipeline_version,
                orm.MemsRedistillProgress.context_fingerprint == context_fingerprint,
            )
        ).first()
        return row is not None

    def add(
        self,
        content_hash: str,
        model: str,
        l3_path: Optional[str],
        l3_line: Optional[int],
        pipeline_version: str = "legacy", context_fingerprint: str = "legacy",
    ) -> bool:
        result = self._session.execute(
            insert(orm.MemsRedistillProgress)
            .values(
                content_hash=content_hash,
                model=model, pipeline_version=pipeline_version, context_fingerprint=context_fingerprint,
                l3_path=l3_path,
                l3_line=l3_line,
                processed_at=datetime.now(timezone.utc),
            )
            .on_conflict_do_nothing()
            .returning(orm.MemsRedistillProgress.id)
        )
        return result.scalar_one_or_none() is not None
