# Recall Memories

## Endpoint

| Item | Value |
| --- | --- |
| URI | `/v1/memories/search` |
| Method | `POST` |
| Content-Type | `application/json` |
| Default Base URL | `http://localhost:8210` |

Recall memories across L0 hot snapshots, active L1 episodic records, and L2
distilled knowledge. Mems returns **Memory Candidates**; deciding whether they
enter the context and how to present them belongs to the caller. Mems does not
manage session context.

For structured profile and summary browsing without a search question, use
[Read L2 Knowledge](/api/knowledge-read).

## Request Parameters

The request body is JSON:

| Field | Type | Required | Default | Constraint | Meaning |
| --- | --- | --- | --- | --- | --- |
| `agent_id` | string | yes | — | non-empty | agent boundary; every recall filters by this field |
| `query` | string | yes | — | non-empty, not blank, at most 8000 chars by default | search text used for semantic / lexical retrieval |
| `tenant_id` | string | no | `null` | — | tenant hard boundary; equality filter when provided |
| `user_id` | string | no | `null` | — | user hard boundary; pass it explicitly in multi-user scenarios |
| `namespace` | string[] | no | `[]` | up to 16 non-empty segments, each at most 128 chars | generic caller context for an exact storage partition |
| `top_k` | number | no | `5` | 1-100 | maximum number of candidates returned |
| `max_context_chars` | integer or null | no | server cap (default `32000`) | positive, within server cap | whole-record content budget including two newlines between records |

The canonical JSON key combining identity and namespace (including version labels and separators) must fit within **512 UTF-8 bytes**. Larger partitions return HTTP 422. This also applies to the default partition when namespace is omitted.

Use the same `namespace` path used for writes. It selects one exact partition and
does not imply wildcard or descendant search. The caller application must
authorize the business context first. The current request also does **not**
accept the following fields (semantics in the
[Memory Recall Protocol](/introduction/memory-recall-protocol)):

- `session_id`: write-side provenance; not a recall filter or isolation field;
- `memory_types`: source filter, planned; the default server mode spans
  L0/L1/L2;
- `time_range`: time range for archived L3 recall, planned;
- `state` / `messages` / `system_prompt` / `current_plan` / `tools` and other
  runtime state: explicit non-goal;
- `intent`, `max_tokens`, etc.: explicit non-goal.

### Example Request

```json
{
  "tenant_id": "tenant-001",
  "user_id": "user-001",
  "agent_id": "agent-001",
  "query": "What language does the user mainly use?",
  "top_k": 5
}
```

```bash
curl -X POST http://localhost:8210/v1/memories/search \
  -H "Content-Type: application/json" \
  -d '{
    "tenant_id": "tenant-001",
    "user_id": "user-001",
    "agent_id": "agent-001",
    "query": "What language does the user mainly use?",
    "top_k": 5
  }'
```

## Response

### HTTP 200

```json
{
  "query": "What language does the user mainly use?",
  "results": [
    {
      "source": "l2_profile",
      "content": "category: like\nkey: language\nvalue: Java",
      "score": 1.0,
      "source_l1_ids": [102, 231],
      "created_at": "2026-04-01T10:00:00Z",
      "tenant_id": "tenant-001",
      "user_id": "user-001"
    },
    {
      "source": "l1_episodic",
      "content": "user: I previously wrote an order system in Java\nassistant: Noted.",
      "score": 0.8,
      "source_l1_ids": [102],
      "session_id": "session-007",
      "created_at": "2026-03-20T08:00:00Z",
      "tenant_id": "tenant-001",
      "user_id": "user-001"
    }
  ],
  "total": 2
}
```

### Top-Level Fields

| Field | Type | Meaning |
| --- | --- | --- |
| `query` | string | echoed search text |
| `results` | array | ranked Memory Candidates, ordered by `score` descending |
| `total` | number | number of items actually returned, equal to `results.length`, always ≤ `top_k`; not the candidate-pool size or database match count |

### results Item Fields

| Field | Type | Meaning |
| --- | --- | --- |
| `source` | string | origin: `l0_hot` / `l1_episodic` / `l2_profile` / `l2_fact` / `l2_event` / `l2_summary` |
| `content` | string | readable memory text |
| `score` | number | normalized RRF and optional overlap penalty; meaningful only within this recall |
| `created_at` | string \| null | time context; absent for L0; for L2 Profile/Fact it is actually `last_verified_at` (see below) |
| `source_l1_ids` | number[] | evidence chain: L1 record ids backing this memory (L2 results for traceability; L1 results usually their own id) |
| `session_id` | string \| null | source session; only L0/L1 results carry a value |
| `tenant_id` | string \| null | identity context |
| `user_id` | string \| null | identity context |

The server derives immutable `MemoryNamespace` from validated identity
plus optional `namespace` path segments. The complete internal namespace is
never a query parameter. The caller application authorizes both identity and
business context before making the request; Mems uses them to constrain storage
queries.

> `id` (stable memory identifier) and `confidence` (trustworthiness component)
> are MRP target fields and are not returned yet.

### content and created_at Semantics by Source

| source | what `content` is | meaning of `created_at` |
| --- | --- | --- |
| `l0_hot` | memory text of the active session snapshot | none (not returned) |
| `l1_episodic` | original memory text (written `content` or folded messages) | record creation time |
| `l2_profile` | labeled subject/category/key/value fields | `last_verified_at` |
| `l2_fact` | fact text (subject/predicate/object joined) | `last_verified_at` |
| `l2_event` | labeled subject/action/object/time_hint fields | record creation, not occurrence time |
| `l2_summary` | summary content | summary creation time |

## Retrieval Behavior

All routes exactly match tenant, user, agent and canonical namespace, including
NULL identity values. Candidate count is independent of output count: each route
obtains `max(QUERY_CANDIDATE_K, top_k)` records (default 64) before fusion.

- L1 combines vector and exact BM25 rankings using equal-weight Reciprocal Rank
  Fusion (RRF), `sum(1 / (10 + rank))` by default.
- L2 first fuses BM25 over all active profiles/facts, events and summaries,
  vectors for every L2 knowledge type, and complete entity matches. It then becomes **one** global
  route alongside L1 vector, L1 BM25 and L0 BM25. There is no recent-80 prefilter.
  Confidence, importance, intent, verification decay and recency add no points.
- The service resolves each L2 vector hit back to the current
  SQL row under the exact tenant/user/agent/namespace, and inactive profiles or
  facts are excluded. Outbox synchronization is eventually consistent; new L2 records enqueue
  vector synchronization as part of their transaction.
- Event `time_hint` is searchable and returned in content. `created_at` remains
  record creation time, **not** event occurrence time.
- Entities come from explicit named subjects in profiles/facts/events and fact objects: NFKC, case
  folding, normalized whitespace, word boundaries and generic-pronoun exclusions.
  Candidate terms are indexed, followed by complete entity verification. There
  are no aliases, inferred entities, models or relationship traversal.
- One query embedding serves parallel L1 and L2 vector routes. Legacy L1 payloads without
  `memory_type` work. SQL removes orphan/archived vectors; bounded paging fills
  quotas where possible. Vector ties use UUID; lexical/fusion ties use type/ID.
- Exact record/text duplicates are removed; ties prefer durable records. Removed
  provenance never merges. Complementary text sharing sources remains. Hybrid
  selection normalizes fused scores by the candidate-pool maximum, then subtracts
  `0.15 × maximum source-set Jaccard` against selected results. L1-only mode has
  no overlap penalty. There is no automatic L2 source fetch.

`max_context_chars` counts Python Unicode code points in content joined with two
newlines, excluding metadata. Omitted/null uses the server cap. Selection keeps
whole records in rank order, skips records that do not fit and continues. It
never truncates text; an empty result is valid. `total` is the actual count after
deduplication and budget selection. Characters and UTF-8 bytes are not model
tokens. Scores are ranking signals, not probabilities or factual correctness.

### Server modes and PostgreSQL lexical index

`QUERY_RETRIEVAL_MODE=source_hybrid` enables three adjustments to the base ranking.

1. Before limiting the entity route, count documents matching each complete entity in the exact L2 partition. Each match contributes `1 / sqrt(df)` divided by the number of entities on that document. Their sum determines both entity rank and the weight of that route's internal RRF vote.
2. A vector match at one-based L2 rank `r` gives each of its `n` distinct SQL sources `1 / ((QUERY_RRF_CONSTANT + r) * n)`. Each existing L1 candidate gets its strongest such vote. Empty source lists give no vote. This adds no model calls or lookups for missing sources.
3. The first L2 BM25 match in the fused pool gains `1 / (QUERY_RRF_CONSTANT + 1)` if it has no sources or its sources are not fully covered by L1 in the provisional top_k. Selection still applies overlap, deduplication and the whole-record budget. No slot is reserved.

Two additional server modes build on `source_hybrid`.

- `protected_hybrid` runs provisional selection with the request's actual context budget, overlap and deduplication rules. It considers only the first two matches in the internal L2 fusion. The first unselected match whose text fits the total budget, differs from the selected text and adds a source in its partition gains one extra `1 / (QUERY_RRF_CONSTANT + 1)` vote. Selection runs again with the same limits. This does not guarantee a slot.
- `subject_hybrid` also checks complete names from the scoped L2 candidates before provisional selection. If exactly one explicit named subject matches the query, other named subjects receive half their direct score, including any lexical bonus, and cannot receive the supplemental vote. This leaves L1 source votes intact. Only named profiles, facts and events supply subjects. Speakers, fact objects, summaries, owner and unknown records supply no such signal. Names alone cannot establish event roles. Ambiguous or absent matches leave scores unchanged.

Use `hybrid` for the original unweighted hierarchical RRF without those adjustments, or `l1_hybrid` for L1 vector and BM25 alone. Restart the API to change modes. Neither the request nor stored data changes.

`QUERY_LEXICAL_BACKEND=indexed` uses a transactional derived projection
and native GIN arrays. Incomplete or version-mismatched indexes explicitly fall
back to scan; `QUERY_LEXICAL_BACKEND=scan` is the reference and operational rollback.
These are server settings, not request fields.

Exact BM25 uses ASCII whole words and contiguous CJK bigrams, document term
frequency and unique query terms (`k1=1.2, b=0.75`). L1 and effective L2 are
separate corpora. OR matches are scored before limiting candidates. All eligible
documents, including zero-token documents, count toward N and average length.
Readiness, statistics, DF and scores share one SQL statement snapshot; business
bodies/provenance are hydrated afterward. This targets at most 10,000 records in
one exact identity/namespace partition. Metadata aggregation still examines the
scoped corpus; frequent terms may score many matches.
See [Lexical index behavior](/development/lexical-index).

## Errors

| Scenario | HTTP | Notes |
| --- | --- | --- |
| missing `agent_id` / `query` | `422` | FastAPI validation; response body is a `detail` array |
| `query` is blank or exceeds `QUERY_MAX_CHARS` | `422` | rejected after server-side trimming |
| request body exceeds `HTTP_REQUEST_MAX_BYTES` | `413` | hard byte limit applies before JSON parsing |
| `top_k` outside 1-100 | `422` | validation failed |
| non-positive/excessive `max_context_chars` | `422` | budget validation failed |
| internal service exception | `500` | generic internal-error response; diagnostic details are logged server-side |

> Redis failures skip L0 while durable L1/L2 recall continues. Embedding or
> vector-search failures skip vector candidates; SQL-backed L2 sources still
> participate. SQL failures return a generic HTTP 500 response.

Archived L1 vector replicas are deleted through the transactional Outbox.
Before cleanup completes, query validates candidates against SQL and fetches
additional vector pages within a bounded scan budget, so stale archived hits
do not consume the initial candidate window.

## Notes

- Query returns candidates; context assembly, prompt construction, and final
  memory selection belong to the caller;
- use `source_l1_ids` to trace back to L1 originals when presenting evidence;
- exact returned text is deduplicated across hot and persistent sources;
- there is no built-in auth header today; enforce authentication at the gateway
  layer.
