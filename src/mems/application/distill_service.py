"""Distillation application service."""

from __future__ import annotations

import json
import logging
import re
from time import perf_counter
from typing import Any, Callable, Dict, Optional
from uuid import uuid4

from sqlalchemy.exc import IntegrityError
from pydantic import SecretStr

from mems.application.commands import DistillResponse
from mems.domain.identity import MemoryIdentity, MemoryNamespace
from mems.domain.knowledge import DistillExtractionResult, DistillSource, Summary
from mems.domain.outbox import (
    OutboxEvent,
    OutboxEventType,
    outbox_aggregate_key,
)
from mems.domain.ports import (
    Clock,
    EpisodicRepository,
    KnowledgeRepository,
    LLMPort,
    OutboxRepository,
    UnitOfWork,
)
from mems.domain.services.distillation import MIN_DISTILL_IMPORTANCE, filter_record
from mems.domain.services.prompts import EXTRACTION_SYSTEM_PROMPT
from mems.domain.services.extraction import (
    CONTEXT_LIMIT, ExtractionV2, context_fingerprint, input_text, pipeline_fingerprint,
    select_context, validate_extraction,
)
from mems.domain.services.reconciliation import ReconciliationService
from mems.domain.services.knowledge_vectors import L2VectorRecord, l2_record_key


logger = logging.getLogger(__name__)


class DistillApplicationService:
    """Distill L1 episodic records into structured L2 knowledge."""

    def __init__(
        self,
        episodic: EpisodicRepository,
        knowledge: KnowledgeRepository,
        outbox: OutboxRepository,
        llm: LLMPort,
        clock: Clock,
        uow: UnitOfWork,
        enabled: bool | None = None,
    ) -> None:
        self._episodic = episodic
        self._knowledge = knowledge
        self._outbox = outbox
        self._llm = llm
        self._clock = clock
        self._uow = uow
        self._enabled = enabled

    def _has_llm_client(self) -> bool:
        if self._enabled is not None:
            return self._enabled
        from mems.config import settings

        api_key = settings.OPENAI_LLM_API_KEY
        api_key_text = (
            api_key.get_secret_value() if isinstance(api_key, SecretStr) else api_key
        )
        return settings.LLM_PROVIDER == "openai" and bool(api_key_text)

    @staticmethod
    def _append_source(existing_ids: list[int], source_id: int) -> list[int]:
        merged = list(existing_ids)
        if source_id not in merged:
            merged.append(source_id)
        return merged

    @staticmethod
    def _extract_json_payload(response: str) -> Dict[str, Any]:
        if not response or not response.strip():
            raise ValueError("Empty LLM response")

        fenced = re.search(r"```(?:json)?\s*([\s\S]*?)```", response)
        if fenced:
            response = fenced.group(1).strip()

        json_match = re.search(r"\{[\s\S]*\}", response)
        if json_match:
            response = json_match.group(0)

        payload = json.loads(response)
        if not isinstance(payload, dict) or not (
            payload.keys() & ExtractionV2.model_fields.keys()
        ):
            raise ValueError("LLM response contains no extraction fields")
        return payload

    def prepare_context(self, source: DistillSource, previous: list[DistillSource] | None = None) -> list[DistillSource]:
        if previous is None:
            previous = [] if source.l3_path else self._episodic.previous_sources(source, CONTEXT_LIMIT)
        return select_context(source, previous)

    @property
    def pipeline_version(self) -> str:
        return pipeline_fingerprint()

    async def _extract_candidates(
        self, agent_id: str, source: DistillSource, previous: list[DistillSource] | None = None,
    ) -> DistillExtractionResult:
        del agent_id
        previous = previous or []
        messages = [
            {"role": "system", "content": EXTRACTION_SYSTEM_PROMPT},
            {"role": "user", "content": input_text(source, previous)},
        ]
        for attempt in range(2):
            try:
                response = await self._llm.chat(messages=messages, temperature=0.1, json_mode=attempt == 0)
                payload = self._extract_json_payload(response)
                result = ExtractionV2.model_validate(payload)
                return validate_extraction(result, source, previous)
            except Exception as exc:
                logger.warning("Distillation extraction rejected", extra={
                    "event": "distill.extraction.rejected", "attempt": attempt + 1,
                    "error_type": type(exc).__name__, "result": "retrying" if attempt == 0 else "failed",
                })
                if attempt == 0:
                    messages = [*messages, {"role": "user", "content":
                        "The previous attempt failed VALIDATION_ERROR. Return a fresh object conforming to the schema and source evidence rules."}]
        raise RuntimeError("Distillation extraction failed validation after two attempts")

    def _audit(self, source: DistillSource, kind: str, record: Any,
               refs: list[dict[str, Any]], context_hash: str) -> None:
        if record is not None and refs:
            self._knowledge.save_evidence(source.identity, kind, record.id, refs,
                                          self.pipeline_version, context_hash)

    def _enqueue_l2_vector_sync(self, source: DistillSource, kind: str, record: L2VectorRecord | None) -> None:
        """Schedule a stable vector replica for one active L2 record."""
        if record is None or record.id is None or kind not in {"profile", "fact", "event"}:
            return
        record_key = l2_record_key(kind, record.id)
        self._outbox.add(
            OutboxEvent(
                event_type=OutboxEventType.VECTOR_SYNC,
                aggregate_id=outbox_aggregate_key(
                    OutboxEventType.VECTOR_SYNC,
                    tenant_id=source.tenant_id, user_id=source.user_id,
                    agent_id=source.agent_id, namespace=source.identity.namespace_key,
                    resource=f"l2:{record_key}",
                ),
                tenant_id=source.tenant_id, user_id=source.user_id,
                agent_id=source.agent_id, namespace=source.identity.namespace_key,
                payload={
                    "kind": kind,
                    "record_id": record.id,
                    "agent_id": source.agent_id,
                    "tenant_id": source.tenant_id,
                    "user_id": source.user_id,
                    "namespace": source.identity.namespace_key,
                },
            )
        )

    def _commit_summary(
        self,
        source: DistillSource,
        summary: str,
        source_id: int,
        refs: list[dict[str, Any]],
        context_hash: str,
    ) -> int:
        if not summary.strip():
            return 0

        existing = self._knowledge.list_summaries(source.identity)
        if existing and existing[-1].content == summary:
            existing[-1].last_verified_at = self._clock.now()
            existing[-1].source_l1_ids = list(dict.fromkeys([*existing[-1].source_l1_ids, source_id, *(r["source_id"] for r in refs)]))
            self._knowledge.save_summary(existing[-1])
            self._audit(source, "summaries", existing[-1], refs, context_hash)
            return 0

        vector_id = str(uuid4())
        summary_record = Summary(
            tenant_id=source.tenant_id,
            user_id=source.user_id,
            agent_id=source.agent_id,
            namespace=source.identity.namespace_key,
            summary_type="long_term",
            content=summary,
            vector_id=vector_id,
            vector_status="pending",
            source_l1_ids=list(dict.fromkeys([source_id, *(r["source_id"] for r in refs)])),
        )
        self._knowledge.save_summary(summary_record)
        self._audit(source, "summaries", summary_record, refs, context_hash)
        self._outbox.add(
            OutboxEvent(
                event_type=OutboxEventType.VECTOR_SYNC,
                aggregate_id=outbox_aggregate_key(
                    OutboxEventType.VECTOR_SYNC,
                    tenant_id=source.tenant_id,
                    user_id=source.user_id,
                    agent_id=source.agent_id,
                    namespace=source.identity.namespace_key,
                    resource=vector_id,
                ),
                tenant_id=source.tenant_id,
                user_id=source.user_id,
                agent_id=source.agent_id,
                namespace=source.identity.namespace_key,
                payload={
                    "kind": "summary",
                    "summary_id": summary_record.id,
                    "vector_id": vector_id,
                    "content": summary,
                    "agent_id": source.agent_id,
                    "tenant_id": source.tenant_id,
                    "user_id": source.user_id,
                    "namespace": source.identity.namespace_key,
                },
            )
        )
        return 1

    @staticmethod
    def _is_l2_unique_conflict(exc: IntegrityError) -> bool:
        diagnostic = getattr(exc.orig, "diag", None)
        return getattr(diagnostic, "constraint_name", None) in {
            "uq_l2_profile_active_key",
            "uq_l2_fact_active_exact",
        }

    def _reconcile_extracted(
        self,
        source: DistillSource,
        extracted: DistillExtractionResult,
        finalize: Optional[Callable[[], None]],
        context_hash: str = "",
    ) -> tuple[int, int]:
        reconciler = ReconciliationService(self._knowledge, self._clock)
        for attempt in range(3):
            created = 0
            updated = 0
            try:
                with self._uow.begin_nested():
                    for update in extracted.profile_updates:
                        c, u = reconciler.reconcile_profile(
                            source.identity, update, source.source_id, source.created_at
                        )
                        self._audit(source, "profiles", reconciler.last_record, update.evidence_refs, context_hash)
                        self._enqueue_l2_vector_sync(source, "profile", reconciler.last_record)
                        created += c
                        updated += u

                    for fact in extracted.facts:
                        c, u = reconciler.reconcile_fact(
                            source.identity, fact, source.source_id, source.created_at
                        )
                        self._audit(source, "facts", reconciler.last_record, fact.evidence_refs, context_hash)
                        self._enqueue_l2_vector_sync(source, "fact", reconciler.last_record)
                        created += c
                        updated += u

                    for event in extracted.events:
                        created += reconciler.commit_event(
                            source.identity, event, source.source_id
                        )
                        self._audit(source, "events", reconciler.last_record, event.evidence_refs, context_hash)
                        self._enqueue_l2_vector_sync(source, "event", reconciler.last_record)

                    created += self._commit_summary(
                        source, extracted.long_term_summary, source.source_id,
                        [ref for claim in extracted.summary_claims for ref in claim["evidence_refs"]], context_hash
                    )
                    if finalize is not None:
                        finalize()
                return created, updated
            except IntegrityError as exc:
                if not self._is_l2_unique_conflict(exc) or attempt == 2:
                    raise
                logger.warning(
                    "Concurrent L2 update detected; retrying reconciliation",
                    extra={
                        "event": "distill.l2_conflict.retry",
                        "source_l1_id": source.source_id,
                        "attempt": attempt + 1,
                    },
                )
        raise RuntimeError("L2 reconciliation retries exhausted")

    async def process_source(
        self,
        source: DistillSource,
        finalize: Optional[Callable[[], None]] = None,
        previous: list[DistillSource] | None = None,
    ) -> tuple[int, int]:
        """Extract first, then atomically reconcile L2 and finalize the source."""
        if not self._has_llm_client():
            raise RuntimeError("LLM is not configured; distillation is disabled")
        if filter_record(source.content):
            if finalize is not None:
                with self._uow.begin_nested():
                    finalize()
            return 0, 0

        previous = self.prepare_context(source, previous)
        extracted = await self._extract_candidates(source.agent_id, source, previous)
        return self._reconcile_extracted(source, extracted, finalize, context_fingerprint(previous))

    async def distill(
        self,
        agent_id: str,
        batch_size: int = 10,
        force: bool = False,
        min_importance: float = MIN_DISTILL_IMPORTANCE,
        tenant_id: str | None = None,
        user_id: str | None = None,
        namespace: str | None = None,
    ) -> DistillResponse:
        identity = MemoryIdentity(
            tenant_id=tenant_id,
            user_id=user_id,
            agent_id=agent_id,
            memory_namespace=(
                MemoryNamespace.from_key(namespace) if namespace else None
            ),
        )
        records = self._episodic.find_for_distill(
            agent_id,
            batch_size,
            force,
            min_importance,
            tenant_id=identity.tenant_id,
            user_id=identity.user_id,
            namespace=identity.namespace_key,
        )
        if not records:
            busy = self._episodic.has_pending_for_distill(
                agent_id,
                force,
                min_importance,
                tenant_id=identity.tenant_id,
                user_id=identity.user_id,
                namespace=identity.namespace_key,
            )
            return DistillResponse(
                success=not busy,
                distilled_count=0,
                l2_created=0,
                l2_updated=0,
                message="Distill records are busy" if busy else "No records to distill",
            )

        if not self._has_llm_client():
            return DistillResponse(
                success=False,
                distilled_count=0,
                l2_created=0,
                l2_updated=0,
                message="LLM is not configured; skipping distillation",
            )

        created_count = 0
        updated_count = 0
        distilled_count = 0

        for memory in records:
            if memory.id is None:
                continue
            source = DistillSource.from_episodic(memory)
            started = perf_counter()

            def finalize() -> None:
                memory.mark_distilled()
                self._episodic.save(memory)

            try:
                local_created, local_updated = await self.process_source(source, finalize=finalize)
            except Exception as exc:
                logger.error(
                    "Memory distillation failed",
                    extra={
                        "event": "distill.source.failed",
                        "source_l1_id": memory.id,
                        "error_type": type(exc).__name__,
                        "result": "failed",
                    },
                )
                continue

            created_count += local_created
            updated_count += local_updated
            distilled_count += 1
            logger.info(
                "Memory distillation completed",
                extra={
                    "event": "distill.source.completed",
                    "source_l1_id": memory.id,
                    "duration_ms": round((perf_counter() - started) * 1000, 2),
                    "l2_created": local_created,
                    "l2_updated": local_updated,
                    "result": "success",
                },
            )

        self._uow.commit()
        expected_count = sum(memory.id is not None for memory in records)
        success = distilled_count == expected_count
        return DistillResponse(
            success=success,
            distilled_count=distilled_count,
            l2_created=created_count,
            l2_updated=updated_count,
            message=(
                f"Distilled {distilled_count}/{expected_count} L1 records"
                if not success
                else f"Distilled {distilled_count} L1 records"
            ),
        )
