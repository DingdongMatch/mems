# Memory Recall Protocol draft

MRP records the intended semantics of memory recall. It is a working design document, not a published standard or a stable release contract. For a working integration, use the [Recall API](../api/query.md) and [identity model](../integration/identity-model.md).

## Current HTTP contract

`POST /v1/memories/search` accepts `query`, identity fields, an optional namespace path, `top_k`, and `max_context_chars`. It returns `query`, `results`, and `total`. Each result includes source, content, score, timestamps, and source references where available.

| Concept | Current meaning |
| --- | --- |
| Memory candidate | A potentially relevant record; the caller decides whether to use it |
| Identity | Exact tenant/user/agent boundaries, including omitted null values |
| Namespace | An exact partition path within identity; not a permission or wildcard |
| Session | Optional write provenance; not a recall filter |
| `top_k` | Maximum result count, from 1 to 100; not a token budget |
| `max_context_chars` | Whole-record content budget in Unicode characters, including separators |
| `total` | Actual count after deduplication and budget selection |
| `source_l1_ids` | Original L1 source references; not a guarantee that every claim is correct |
| `score` | Ranking signal for this request; not confidence, probability, or a cross-query metric |

Mems returns candidates. The caller constructs prompts, owns runtime state and context windows, checks permissions, and makes final decisions. Runtime state such as active plans or tool state is not part of the recall request.

## Current retrieval behavior

The default hybrid mode retrieves L0 snapshots, active L1 records, and L2 knowledge in the exact partition. SQL remains authoritative for current persistent content. Archived L1 is excluded from online search; an explicit [memory read](../api/write.md#read-a-memory) can still retrieve an archived resource.

L2 first fuses lexical, vector, and complete-entity matches. It then participates as one route alongside L1 vector, L1 BM25, and L0 BM25 in Reciprocal Rank Fusion. The single production ranking discounts frequent entities, boosts existing L1 candidates cited by L2 vector hits, protects a useful L2 knowledge match, and discounts explicitly conflicting named subjects. Confidence, importance, intent, recency, and verification decay do not add ranking points. Exact duplicates are removed; selection also reduces repeated evidence through source overlap. See the [Recall API](../api/query.md#retrieval-behavior) for exact behavior.

The character budget keeps whole records. Oversized records are skipped and selection continues; text is never truncated. Results can be empty even when candidate records exist.

## Evidence and time

L2 claims retain source IDs. Use `GET /v1/memories/{id}` with the same identity and namespace to inspect original material. A source reference supports traceability; model extraction can still be wrong. The knowledge-read API exposes stored profile confidence separately, while search does not return a confidence field.

Profiles and facts report last verification time in `created_at`. Events report record creation time; an event's occurrence expression is carried in its content. Summaries report generation time; L0 has no creation timestamp. These fields must not be treated as interchangeable event times.

Reconciliation writes version chains and conflict logs during distillation. Recall does not generate new conflict reasoning or an LLM-written explanation for ranking.

## Implemented and proposed capabilities

| Capability | Status |
| --- | --- |
| L0/L1/L2 hybrid recall and exact partitions | Implemented |
| Stable L1 resource read by ID | Implemented |
| Character budget and source references | Implemented |
| L3 re-distillation and persisted run reads | Implemented, separate from online recall |
| Source-type filters such as `memory_types` | Proposed; not accepted by the current API |
| Explicit archived recall with `time_range` | Proposed; not accepted by the current API |
| Stable IDs for every search result | Proposed |
| Separate search confidence field | Proposed |
| Protocol-version negotiation | Undecided |

Proposals describe possible future work, not a delivery commitment. They must not be sent as current request fields.

## Excluded responsibilities

Mems does not manage caller runtime state, construct the final context, choose the final answer, automatically search L3 as a fallback, or provide a token budget such as `max_tokens`. Callers do not supply ranking intents or ask for LLM-generated ranking reasons.

Keep this draft synchronized with the [Recall API](../api/query.md) when request fields, ranking, or evidence semantics change.
