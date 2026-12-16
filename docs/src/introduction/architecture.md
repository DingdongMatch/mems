# Architecture Overview

PostgreSQL holds authoritative online data, Redis caches recent snapshots, Qdrant holds vector replicas, and JSONL holds archives. This page describes the current experimental implementation.

## Storage layers

| Layer | Data | Retention and read behavior |
| --- | --- | --- |
| L0 / Redis | Snapshots by partition and session | TTL expiry; bounded active-snapshot reads |
| L1 / PostgreSQL | Originals, messages, identity, processing state | New row per write; archived resources remain readable by ID |
| L2 / PostgreSQL | Profiles, facts, events, summaries, evidence, conflicts | Transactional reconciliation, sources, and applicable version chains |
| Qdrant | L1 and effective L2 vectors | Derived replicas; hits are resolved against SQL |
| L3 / JSONL | Archived original records | Excluded from online search; available for manual re-distillation |

Identity and namespace select exact partitions consistently across storage. The caller authorizes business access. See [Identity](../integration/identity-model.md).

## Writes and background work

```mermaid
sequenceDiagram
    participant C as Caller
    participant A as Write API
    participant DB as SQL + Outbox
    participant R as Redis
    participant W as Outbox worker
    participant V as Qdrant
    C->>A: POST /v1/memories
    A->>DB: Commit L1 + Outbox in one transaction
    DB-->>A: Durable record
    A->>R: Best-effort L0 update
    A-->>C: HTTP 201 + Location
    W->>DB: Claim and read current source
    W->>V: Embed and synchronize vector
    W->>DB: Extract, reconcile, commit L2 when LLM enabled
```

An L0 failure never rolls back committed L1. The Outbox worker uses claims, owners, lease renewal, and retry backoff. It runs inside the API by default or as a separate process. L2 updates enqueue vector events transactionally; synchronization locks and reads the current SQL row.

Writes trigger distillation without cron: ordinary records enqueue a global threshold check; high-importance records directly enqueue a targeted batch. An empty LLM_PROVIDER disables new distillation events. See the [distillation contract](../development/distillation.md).

## Recall

```mermaid
flowchart LR
    Q[Question and exact partition] --> L1V[L1 vector]
    Q --> L1B[L1 BM25]
    Q --> L0[L0 BM25]
    Q --> L2[L2 BM25 + vectors + complete entities]
    L2 --> L2R[L2 internal RRF]
    L1V --> R[Global RRF]
    L1B --> R
    L0 --> R
    L2R --> R
    R --> B[Source support and direct L2 ranking]
    B --> S[Deduplication + source overlap + whole-record budget]
    S --> C[Memory candidates]
```

Each route gets at least top_k candidates, default 64. At most one query embedding is reused by both L1 and L2 vector searches. SQL content and exact partition filters are authoritative; archived L1 and inactive L2 are excluded. Confidence, importance, intent, recency, and verification decay add no ranking points.

Source changes update lexical projections in the same transaction. Incomplete or version-mismatched indexes fall back to scanning. Redis, embedding, or vector failures can skip the affected route; SQL failures produce a generic HTTP 500. See [Recall](../api/query.md) for ranking and budgets.

## Archive and manual re-distillation

The archive scheduler enqueues archive_agent at 03:00 daily by default. The worker writes eligible L1 sources to atomic JSONL batches, marks SQL archived, and enqueues vector_delete in the same SQL transaction. Synchronization and deletion coordinate through row locks to reduce stale-vector resurrection races.

Manual re-distillation reads the same partition's L3 originals and reuses extraction plus deterministic reconciliation. Content, model, pipeline, and context fingerprints control deduplication. Successful sources commit independently; run status and counts persist in SQL. Changing a model does not schedule a run. See [Re-distillation](../api/redistill.md).

## Code layers

| Directory | Responsibility | Dependency rule |
| --- | --- | --- |
| domain | Entities, value objects, pure rules, ports | No infrastructure dependencies |
| application | Remember, recall, distill, archive orchestration | Injected domain ports |
| infrastructure | SQL, Redis, Qdrant, model, and file adapters | Implements domain ports |
| interfaces | API, dependency injection, background wiring | Composes adapters and application services |

## Tables and development lifecycle

| Group | Main tables |
| --- | --- |
| L1 | mems_l1_episodic |
| L2 | mems_l2_profile / fact / event / summary / evidence / conflict_log |
| L3 | mems_l3_archive |
| Search projection | mems_lexical_document, mems_lexical_state |
| Background work and re-distillation | mems_outbox, mems_redistill_progress, mems_redistillation_run |
| Schema marker | mems_distillation_schema |

source_l1_ids and supersedes_id are logical references, not a guarantee of database foreign-key integrity. API/worker startup validates the current schema. Empty databases are initialized explicitly; incompatible development data is reset explicitly. See [database lifecycle](../development/database.md).

The default deployment is for single-node experiments. SQL tests require dedicated PostgreSQL _test databases; other external services use fakes. These tests do not measure real-model quality or production-scale performance.
