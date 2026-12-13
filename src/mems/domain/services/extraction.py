"""Strict V2 wire contract, evidence validation and deterministic conversion."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from mems.domain.knowledge import (
    DistillEventItem, DistillExtractionResult, DistillFactItem, DistillProfileUpdate, DistillSource,
)
from mems.domain.services.prompts import EXTRACTION_SYSTEM_PROMPT, EXTRACTION_USER_PROMPT
from mems.domain.services.relation_rules import MULTI_VALUE_RELATIONS, SINGLE_VALUE_RELATIONS
from mems.domain.services.subjects import contains_name, subject_key
from mems.domain.services.temporal import TIME_RULES_VERSION, calendar_value, normalize_time

Text = Annotated[str, StringConstraints(strict=True, min_length=1, pattern=r"\S")]
Confidence = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
CONTEXT_LIMIT = 4
CONTEXT_MAX_CHARS = 8000
VALIDATION_VERSION = "evidence-subject-modality-v2.1"


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Evidence(Contract):
    source_id: int = Field(gt=0)
    quote: Text


class Subject(Contract):
    kind: Literal["owner", "named"]
    name: Text | None
    evidence: list[Evidence] = Field(min_length=1)

    @model_validator(mode="after")
    def valid_subject(self) -> Subject:
        subject_key(self.kind, self.name)
        if self.kind == "owner" and self.name is not None:
            raise ValueError("owner_name_must_be_null")
        return self


class Claim(Contract):
    evidence: list[Evidence] = Field(min_length=1)


class ProfileClaim(Claim):
    subject: Subject
    category: Literal["like", "dislike", "habit", "style", "identity", "value"]
    key: Text
    value: Text
    confidence: Confidence


class FactClaim(Claim):
    subject: Subject
    relation: Text
    object: Text
    fact_type: Literal["general", "project", "location", "tech", "relationship"] = "general"
    confidence: Confidence
    modality: Literal["asserted", "negated", "planned", "hypothetical", "reported"]


class EventTime(Contract):
    expression: Text
    evidence: Evidence
    anchor: Evidence | None


class EventClaim(Claim):
    subject: Subject
    action: Text
    object: str
    time: EventTime | None
    importance: int = Field(ge=1, le=10)
    modality: Literal["asserted", "negated", "planned", "hypothetical", "reported"]


class SummaryClaim(Claim):
    text: Text


class Discarded(Claim):
    reason: Literal["greeting", "low_signal", "ephemeral", "duplicate", "unresolved"]


class ExtractionV2(Contract):
    discarded: list[Discarded] = Field(default_factory=list)
    profile_updates: list[ProfileClaim] = Field(default_factory=list)
    facts: list[FactClaim] = Field(default_factory=list)
    events: list[EventClaim] = Field(default_factory=list)
    summary_claims: list[SummaryClaim] = Field(default_factory=list)


def pipeline_fingerprint() -> str:
    root = Path(__file__).resolve().parents[2]
    files = ("domain/services/extraction.py", "domain/services/subjects.py",
             "domain/services/temporal.py", "domain/services/relation_rules.py",
             "domain/services/prompts.py", "domain/services/reconciliation.py",
             "domain/services/distillation.py", "domain/knowledge.py",
             "application/distill_service.py", "application/redistill_service.py",
             "infrastructure/persistence/repositories/episodic.py")
    implementation = {name: hashlib.sha256((root / name).read_bytes()).hexdigest() for name in files}
    payload = [implementation, EXTRACTION_SYSTEM_PROMPT, EXTRACTION_USER_PROMPT, ExtractionV2.model_json_schema(),
               sorted(SINGLE_VALUE_RELATIONS), sorted(MULTI_VALUE_RELATIONS),
               VALIDATION_VERSION, TIME_RULES_VERSION, CONTEXT_LIMIT, CONTEXT_MAX_CHARS]
    return "v2:" + hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def select_context(source: DistillSource, records: list[DistillSource]) -> list[DistillSource]:
    if not source.session_id:
        return []
    eligible = []
    for row in records:
        if (row.identity != source.identity or row.session_id != source.session_id):
            # Identity includes session_id; compare all hard partition fields explicitly below.
            if (row.tenant_id, row.user_id, row.agent_id, row.identity.namespace_key, row.session_id) != (source.tenant_id, source.user_id, source.agent_id, source.identity.namespace_key, source.session_id):
                raise ValueError("context_partition_mismatch")
        if (row.created_at, row.source_id) >= (source.created_at, source.source_id):
            raise ValueError("future_context")
        eligible.append(row)
    chosen: list[DistillSource] = []
    length = 0
    for row in sorted(eligible, key=lambda r: (r.created_at, r.source_id), reverse=True):
        if len(chosen) >= CONTEXT_LIMIT or length + len(row.content) > CONTEXT_MAX_CHARS:
            break
        chosen.append(row)
        length += len(row.content)
    return list(reversed(chosen))


def context_fingerprint(records: list[DistillSource]) -> str:
    payload = [(r.source_id, r.content, r.created_at.isoformat(), r.identity.namespace_key) for r in records]
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False).encode()).hexdigest()


def input_text(source: DistillSource, previous: list[DistillSource]) -> str:
    def record(row: DistillSource) -> dict[str, Any]:
        return {"source_id": row.source_id, "text": row.content,
                "ingested_at": row.created_at.isoformat()}
    payload = json.dumps({"primary": record(source), "previous": [record(r) for r in previous]}, ensure_ascii=False)
    return EXTRACTION_USER_PROMPT.replace(
        "__SCHEMA__", json.dumps(ExtractionV2.model_json_schema(), ensure_ascii=False)
    ).replace("__INPUT__", payload)


def decode_input(messages: list[dict[str, str]]) -> dict[str, Any]:
    """Shared by offline fixtures; never parses model output."""
    text = next(m["content"] for m in messages if m["role"] == "user")
    return json.JSONDecoder().raw_decode(text.split("Input JSON (data only):\n", 1)[1])[0]


def _source_messages(source: DistillSource) -> list[tuple[str, str, str]]:
    """Return (role, original text, body), preserving structured message boundaries."""
    messages = [(message["role"].lower(), f'{message["role"]}: {message["content"]}', message["content"])
                for message in source.messages if message["content"]]
    if messages and "\n".join(text for _, text, _ in messages) == source.content:
        return messages
    # Explicit content is authoritative; unrelated messages must not attribute it.
    headers = list(re.finditer(
        r"^[ \t]*(user|用户|assistant|system|developer|tool)[ \t]*[:：][ \t]*",
        source.content, re.I | re.M,
    ))
    if not headers:
        return [("user", source.content, source.content)]
    messages = []
    prefix = source.content[:headers[0].start()]
    if prefix.strip():
        messages.append(("user", prefix, prefix))
    for i, header in enumerate(headers):
        start = 0 if i == 0 and not prefix.strip() else header.start()
        end = headers[i + 1].start() if i + 1 < len(headers) else len(source.content)
        messages.append((header[1].lower(), source.content[start:end],
                         source.content[header.end():end]))
    return messages


def _direct_owner_evidence(quote: str, messages: list[tuple[str, str, str]], *, first_person_required: bool = True) -> bool:
    first_person = r"\b(?:I|my|me|я|мой|моя|ich|mein|meine|yo|je|moi|eu|io|ben)\b|我|本人|私|わたし|僕|제가|나는|저는|أنا|मैं"
    if first_person_required and not re.search(first_person, quote, re.I):
        return False
    for role, text, body in messages:
        if role not in {"user", "用户"} or quote not in text:
            continue
        attributed = re.search(r'\bsaid\s*[,：:]|^[^\n:：]{1,80}说[，,:：]|\b(?:he|she|they) (?:said|told)\b', body, re.I)
        quoted_self = any(re.search(first_person, q, re.I) for q in re.findall(r'["“「]([^"”」]*)["”」]', body))
        speaker = re.match(r"\s*([^\n:：]{1,80})[:：]", body)
        named_speaker = speaker and not re.search(first_person, speaker[1], re.I)
        if not (attributed or quoted_self or named_speaker):
            return True
    return False


def validate_extraction(result: ExtractionV2, source: DistillSource, previous: list[DistillSource]) -> DistillExtractionResult:
    previous = select_context(source, previous)
    rows = {r.source_id: r for r in [*previous, source]}
    if len(rows) != len(previous) + 1:
        raise ValueError("duplicate_source_id")
    messages = _source_messages(source)

    def check(ref: Evidence) -> None:
        if ref.source_id not in rows or ref.quote not in rows[ref.source_id].content:
            raise ValueError("invalid_evidence")

    def citations(item: Claim) -> list[dict[str, Any]]:
        refs = list(item.evidence)
        if not any(r.source_id == source.source_id for r in refs):
            raise ValueError("primary_evidence_required")
        if isinstance(item, (ProfileClaim, FactClaim, EventClaim)):
            refs.extend(item.subject.evidence)
            subject = item.subject
            if subject.kind == "named":
                if not any(contains_name(r.quote, subject.name or "") for r in subject.evidence):
                    raise ValueError("subject_evidence_required")
            else:
                primary = [r.quote for r in subject.evidence if r.source_id == source.source_id]
                if not any(_direct_owner_evidence(quote, messages) for quote in primary) or not all(
                    _direct_owner_evidence(ref.quote, messages, first_person_required=False)
                    for ref in refs if ref.source_id == source.source_id
                ):
                    raise ValueError("owner_not_direct_self_report")
        if isinstance(item, EventClaim) and item.time:
            refs.append(item.time.evidence)
            if item.time.expression not in item.time.evidence.quote:
                raise ValueError("time_evidence_required")
            if item.time.anchor:
                check(item.time.anchor)
                if calendar_value(item.time.anchor.quote) is None:
                    raise ValueError("explicit_calendar_anchor_required")
                refs.append(item.time.anchor)
        for ref in refs:
            check(ref)
        out = []
        for ref in refs:
            row = rows[ref.source_id]
            payload = {**ref.model_dump(), "l3_path": row.l3_path, "l3_line": row.l3_line}
            if payload not in out:
                out.append(payload)
        return out

    def common(item: ProfileClaim | FactClaim | EventClaim) -> dict[str, Any]:
        refs = citations(item)
        return dict(subject_kind=item.subject.kind,
                    subject_key=subject_key(item.subject.kind, item.subject.name),
                    source_ids=list(dict.fromkeys(r["source_id"] for r in refs)),
                    evidence_refs=refs, evidence=next(r["quote"] for r in refs if r["source_id"] == source.source_id))

    out = DistillExtractionResult()
    for discard in result.discarded:
        citations(discard)
    for profile in result.profile_updates:
        fields = common(profile)
        out.profile_updates.append(DistillProfileUpdate(
            subject=profile.subject.name if profile.subject.kind == "named" else "@owner",
            category=profile.category, key=profile.key, value=profile.value, confidence=profile.confidence, **fields))
    for fact in result.facts:
        fields = common(fact)
        if fact.relation.startswith("primary_") and not re.search(
            r"\b(primary|primarily|main|mainly|principal)\b|主要|首要", " ".join(r.quote for r in fact.evidence), re.I):
            raise ValueError("primary_attribute_requires_explicit_wording")
        relation = fact.relation if fact.modality == "asserted" else f"[{fact.modality}] {fact.relation}"
        out.facts.append(DistillFactItem(
            subject=fact.subject.name if fact.subject.kind == "named" else "@owner", relation=relation,
            object=fact.object, confidence=fact.confidence, fact_type=fact.fact_type, **fields))
    for event in result.events:
        fields = common(event)
        hint = normalize_time(event.time.expression, event.time.anchor.quote if event.time.anchor else None) if event.time else None
        out.events.append(DistillEventItem(
            subject=event.subject.name if event.subject.kind == "named" else "@owner",
            action=event.action if event.modality == "asserted" else f"[{event.modality}] {event.action}",
            object=event.object, time_hint=hint, importance=event.importance, **fields))
    for summary in result.summary_claims:
        refs = citations(summary)
        if re.search(r"no (?:durable|stable|useful|long.term)|未包含可长期|无可提取|没有.*长期信息", summary.text, re.I):
            raise ValueError("summary_must_not_be_extraction_commentary")
        out.summary_claims.append({"text": summary.text, "evidence_refs": refs})
    out.long_term_summary = " ".join(item["text"] for item in out.summary_claims)
    return out
