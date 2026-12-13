"""Read persisted L2 knowledge with independent, scope-bound keyset pages."""

from __future__ import annotations

import base64
import hashlib
import json

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator

from mems.application.commands import (
    KnowledgePage,
    KnowledgeProfileItem,
    KnowledgeSummaryItem,
    MemsKnowledgeReadResponse,
    ReadKnowledgeCommand,
)
from mems.domain.identity import MemoryIdentity
from mems.domain.knowledge import ProfileReadPosition, SummaryReadPosition
from mems.domain.ports import KnowledgeRepository


class InvalidKnowledgeCursor(ValueError):
    """The cursor is malformed or belongs to a different partition or section."""


class _ProfileKey(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: str = Field(strict=True)
    key: str = Field(strict=True)
    id: int = Field(strict=True, ge=1, le=2**63 - 1)

    @field_validator("category", "key")
    @classmethod
    def validate_sql_text(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("Invalid cursor text")
        return value


class _SummaryKey(BaseModel):
    model_config = ConfigDict(extra="forbid")

    created_at: AwareDatetime
    id: int = Field(strict=True, ge=1, le=2**63 - 1)


class ReadKnowledgeService:
    def __init__(self, knowledge: KnowledgeRepository):
        self._knowledge = knowledge

    @staticmethod
    def _scope(identity: MemoryIdentity, kind: str) -> str:
        # Namespace contains the full identity. Version the ordering contract too.
        raw = json.dumps([1, identity.namespace_key, kind], ensure_ascii=False).encode()
        return hashlib.sha256(raw).hexdigest()

    @staticmethod
    def _encode(key: _ProfileKey | _SummaryKey, scope: str) -> str:
        raw = json.dumps(
            {
                "v": 1,
                "scope": scope,
                "key": key.model_dump(mode="json"),
            },
            ensure_ascii=False,
        ).encode()
        return base64.urlsafe_b64encode(raw).decode().rstrip("=")

    @staticmethod
    def _decode(cursor: str | None, scope: str) -> dict | None:
        if cursor is None:
            return None
        try:
            if not cursor or len(cursor) > 4096:
                raise ValueError
            raw = base64.b64decode(cursor + "=" * (-len(cursor) % 4), altchars=b"-_", validate=True)
            value = json.loads(raw)
            if (
                not isinstance(value, dict)
                or type(value.get("v")) is not int
                or value["v"] != 1
                or value.get("scope") != scope
                or not isinstance(value.get("key"), dict)
            ):
                raise ValueError
            return value["key"]
        except (ValueError, TypeError, UnicodeError, RecursionError) as exc:
            raise InvalidKnowledgeCursor(
                "Invalid cursor for the current identity, namespace or section"
            ) from exc

    def read(self, command: ReadKnowledgeCommand) -> MemsKnowledgeReadResponse:
        identity = MemoryIdentity(
            tenant_id=command.tenant_id,
            user_id=command.user_id,
            agent_id=command.agent_id,
            namespace_segments=tuple(command.namespace),
        )
        profile_scope = self._scope(identity, "profiles")
        summary_scope = self._scope(identity, "summaries")
        # Validate both selected cursors before performing any reads.
        after = None
        before = None
        try:
            if "profiles" in command.include:
                key = self._decode(command.profiles.cursor, profile_scope)
                if key is not None:
                    after = ProfileReadPosition(**_ProfileKey.model_validate(key).model_dump())
            if "summaries" in command.include:
                key = self._decode(command.summaries.cursor, summary_scope)
                if key is not None:
                    before = SummaryReadPosition(**_SummaryKey.model_validate(key).model_dump())
        except ValueError as exc:
            raise InvalidKnowledgeCursor(
                "Invalid cursor for the current identity, namespace or section"
            ) from exc

        result = MemsKnowledgeReadResponse(
            tenant_id=command.tenant_id,
            user_id=command.user_id,
            agent_id=command.agent_id,
            namespace=command.namespace,
        )
        if "profiles" in command.include:
            limit = command.profiles.limit
            rows = self._knowledge.read_profiles(identity, limit + 1, after)
            items = [KnowledgeProfileItem.model_validate(row.model_dump()) for row in rows[:limit]]
            more = len(rows) > limit
            result.profiles = KnowledgePage[KnowledgeProfileItem](
                items=items,
                has_more=more,
                next_cursor=self._encode(
                    _ProfileKey(
                        category=items[-1].category,
                        key=items[-1].key,
                        id=items[-1].id,
                    ),
                    profile_scope,
                )
                if more
                else None,
            )
        if "summaries" in command.include:
            limit = command.summaries.limit
            rows_summary = self._knowledge.read_summaries(identity, limit + 1, before)
            summary_items = [
                KnowledgeSummaryItem.model_validate(row.model_dump())
                for row in rows_summary[:limit]
            ]
            more = len(rows_summary) > limit
            result.summaries = KnowledgePage[KnowledgeSummaryItem](
                items=summary_items,
                has_more=more,
                next_cursor=self._encode(
                    _SummaryKey(
                        created_at=summary_items[-1].created_at,
                        id=summary_items[-1].id,
                    ),
                    summary_scope,
                )
                if more
                else None,
            )
        return result
