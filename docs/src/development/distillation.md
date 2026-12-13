# Distillation contract

Distillation extracts L2 profiles, facts, events, and summaries from L1 sources. The LLM performs structured extraction; code performs deterministic reconciliation. The internal schema is named `ExtractionV2`. “V2” names this contract, not a second official product release.

## Language and subjects

Instructions are English; descriptions, names, mixed-language terms, and verbatim evidence retain their supporting source language.

Profiles, facts, and events distinguish `owner` and `named` subjects. The server binds owner to the exact identity/namespace. Named subjects require explicit attribution. Names use NFKC, case folding, and whitespace normalization; aliases are never inferred or merged. Unresolved attribution may remain in a faithful summary. The model retains `legacy_unknown` for unknown subjects and never automatically merges them into owner.

## Evidence and preceding context

Every candidate cites the current source with a nonempty, contiguous, verbatim quote. Extra references must belong to actual input records. Substring checks can catch invented quotations; they do not prove semantic entailment.

Context only disambiguates subjects, references, and time. It must be in the same exact partition and nonempty session, strictly before the current `(created_at, id)`. Read a contiguous suffix of at most four complete records / 8000 characters, stopping at the first oversized record. Never truncate the primary source or read future records or existing L2. A context read error fails the source. L3 uses only validated, already-read preceding records. Only cited context enters provenance.

## Relations and time

Only `birth_date`, `birth_place`, `primary_residence`, `primary_occupation`, and `primary_tool` are single-valued. Primary attributes require explicit primary/main wording. Other ownership, preferences, experiences, and unknown relations coexist. Plans, negation, hypothetical statements, and reported speech remain qualified.

Unknown event time is null. Supported explicit dates, months, years, and English/Chinese relative expressions are normalized deterministically while preserving source wording and precision. Ingestion and processing timestamps never substitute for occurrence time.

Specific experiences and substantive views may be retained. Pure greetings, empty agreement, and runtime state are discarded. A source without extractable content returns empty arrays, with no explanatory summary or vector event.

## Validation and commit

Strict schemas reject extra keys, numeric strings, empty required text, nonfinite/out-of-range confidence, and noninteger importance. Any invalid candidate fails the entire source; extraction has at most two attempts. L2, evidence audit, and source progress share a transaction/savepoint, with no partial results.

## Manual re-distillation

Deduplication uses content, model, pipeline, and context fingerprints. The pipeline fingerprint covers prompts, schema, relation rules, validation, and context code. Changing a model or pipeline never resets L1 progress, schedules a run, or automatically replaces historical L2. Trigger [L3 re-distillation](../api/redistill.md) explicitly.

See [database lifecycle](./database.md) for initialization/reset and [lexical index](./lexical-index.md) for retrieval projections.

## Verification limits

Automated tests use fake responses to check contracts, isolation, and transactions; they do not measure real extraction quality. See [Contributing](./contributing.md) for checks.
