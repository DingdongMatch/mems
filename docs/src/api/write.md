# Remember and Read a Memory

## Endpoint

| Item | Value |
| --- | --- |
| URI | `/v1/memories` |
| Method | `POST` |
| Content-Type | `application/json` |
| Default Base URL | `http://localhost:8210` |

Remember one memory: persist the L1 episodic master record and enqueue vector-sync
and distillation-trigger events in one transaction, then update the L0 hot cache
on a best-effort basis. If Redis is unavailable, the durable L1 write still
succeeds. Mems accepts only memory content and identity fields — never runtime
state (session context, task goals, active plans, etc. belong to the caller).

## Request Parameters

The request body is JSON:

| Field | Type | Required | Default | Constraint | Meaning |
| --- | --- | --- | --- | --- | --- |
| `agent_id` | string | yes | — | non-empty | agent boundary |
| `content` | string | conditional | `null` | non-empty, at most 32000 chars by default | memory text; at least one of `content` / `messages` must be provided |
| `messages` | array | conditional | `[]` | at most 100 items by default; item limits below | structured source messages; at least one of `content` / `messages` must be provided |
| `tenant_id` | string | no | `null` | — | tenant hard boundary |
| `user_id` | string | no | `null` | — | user hard boundary; pass it explicitly in multi-user scenarios |
| `session_id` | string | no | `null` | — | action provenance (not an isolation boundary) |
| `namespace` | string[] | no | `[]` | up to 16 non-empty segments, each at most 128 chars | generic caller context for a storage partition |
| `ttl_seconds` | number | no | `1800` | 1-604800 | TTL of the L0 hot snapshot (seconds); L1 records are not affected by this value |
| `importance_score` | number | no | `0.5` | 0-1 | importance, used for distillation priority |

The canonical JSON key combining identity and namespace (including version labels and separators) must fit within **512 UTF-8 bytes**. Larger partitions return HTTP 422. This also applies to the default partition when namespace is omitted.

`messages` item format:

| Field | Type | Required | Constraint | Meaning |
| --- | --- | --- | --- | --- |
| `role` | string | yes | 1-32 chars | message role (e.g. `user` / `assistant` / `system`) |
| `content` | string | yes | non-empty, at most 32000 chars by default | message content |

### Choosing Between content and messages

```text
only content  → content becomes the memory text (used for retrieval / distillation)
only messages → Mems folds the messages into memory text (role: content, one per line)
both          → content becomes the memory text; messages are kept as structured source
```

> Folding example: `[{"role": "user", "content": "I like Rust"}, ...]` produces
> memory text like `user: I like Rust`. Folding is read-only: the original
> messages always remain in `messages` / the L1 `messages_json`.

### Example Request

```json
{
  "tenant_id": "tenant-001",
  "user_id": "user-001",
  "agent_id": "agent-001",
  "session_id": "session-007",
  "content": "The user likes Rust and prefers concise answers.",
  "messages": [
    {"role": "user", "content": "Remember that I like Rust."},
    {"role": "assistant", "content": "Got it — I will keep replies concise."}
  ],
  "ttl_seconds": 1800,
  "importance_score": 0.8
}
```

```bash
curl -X POST http://localhost:8210/v1/memories \
  -H "Content-Type: application/json" \
  -d '{
    "tenant_id": "tenant-001",
    "user_id": "user-001",
    "agent_id": "agent-001",
    "session_id": "session-007",
    "content": "The user likes Rust and prefers concise answers.",
    "importance_score": 0.8
  }'
```

## Response

### HTTP 201

`Location` identifies the created resource: `GET /v1/memories/{id}` with the exact identity and namespace query parameters. The response adds `id` and retains `l1_id`.

```json
{
  "id": 101,
  "success": true,
  "tenant_id": "tenant-001",
  "user_id": "user-001",
  "agent_id": "agent-001",
  "session_id": "session-007",
  "importance_score": 0.8,
  "content": "The user likes Rust and prefers concise answers.",
  "messages": [
    {"role": "user", "content": "Remember that I like Rust."},
    {"role": "assistant", "content": "Got it — I will keep replies concise."}
  ],
  "appended_count": 2,
  "persisted_to_l1": true,
  "hot_cache_written": true,
  "l1_id": 101,
  "message": "Memory remembered and persisted to L1"
}
```

### Field Reference

| Field | Type | Meaning |
| --- | --- | --- |
| `id` | number | created memory resource ID, equal to `l1_id` |
| `success` | boolean | whether the request was handled successfully |
| `tenant_id` / `user_id` / `agent_id` / `session_id` | string \| null | echoed identity fields |
| `namespace` | string[] | caller's namespace path echoed by the service |
| `importance_score` | number | echoed importance |
| `content` | string | the memory text actually stored (given `content`, or folded from `messages`) |
| `messages` | array | structured messages from this request (not the merged full buffer) |
| `appended_count` | number | number of messages appended by this request |
| `persisted_to_l1` | boolean | whether the L1 master record was persisted |
| `hot_cache_written` | boolean | whether the L0 cache update succeeded; false still returns HTTP 201 when L1 is durable |
| `l1_id` | number \| null | id of the new L1 record |
| `message` | string | human-readable result message |

## Behavior After a Write

The API accepts optional `namespace` path segments, for example
`["projects", "prj_abc123"]`. Mems combines these segments with validated
identity to derive its immutable internal `MemoryNamespace`; callers do not
send the complete internal value. The caller application authorizes the project
before supplying its stable identifier. Omitting the field selects the default
partition for the identity.

### 1. L1 master record

This is the primary persistence step and happens before L0.

- every call inserts a new Episodic row (`mems_l1_episodic`) — it never
  overwrites an older record;
- in the same transaction it enqueues `vector_sync` (asynchronous Qdrant vector
  replica) and the distillation-trigger event;
- L1 records have no TTL; aging is handled by archiving (default: L3 JSONL after
  30 days).

### 2. L0 hot snapshot

L0 is updated only after the L1 transaction commits. Its key is composed from
identity + namespace + `session_id`; an Identity-level sorted index bounds recall reads.
- when a snapshot already exists for the same session, new messages are
  **appended**; once the short-term buffer exceeds 20 messages, the oldest are
  dropped (`DEFAULT_CONTEXT_WINDOW`);
- appending preserves the remaining TTL of the existing snapshot; a new session
  expires according to `ttl_seconds`;
- the snapshot `content` (memory text) becomes this request's `content` or the
  folded new messages; the short-term buffer appends new messages and trims the
  oldest.

### 3. Distillation triggers

```text
importance_score >= 0.8 (DISTILL_HIGH_IMPORTANCE_THRESHOLD)
      → an immediate batch=1 targeted distillation is enqueued after the write

otherwise
      → distill_due is enqueued; per-agent distillation expands once pending
        records reach DISTILL_THRESHOLD (default 100)
```

Distillation is asynchronous: when `POST /v1/memories` returns, L2 does not
exist yet — wait for the outbox worker to consume the event. When the LLM is not
configured, distillation is silently skipped (the current implementation emits
neither a log line nor an API-visible message), and the write itself is
unaffected.

## Read a memory

`GET /v1/memories/{memory_id}` accepts the write's identity and namespace as query parameters; repeat namespace for each segment. The write response Location already contains the exact partition and can be followed directly.

```bash
curl -G http://localhost:8210/v1/memories/101 \
  --data-urlencode 'tenant_id=tenant-001' \
  --data-urlencode 'user_id=user-001' \
  --data-urlencode 'agent_id=agent-001'
```

HTTP 200 returns id, identity, namespace, session_id, content, messages, importance_score, is_archived, and created_at. Archived records remain readable. An absent resource or mismatched partition returns 404. Internal vector IDs and raw exceptions are excluded; read failures return a generic 500.

## Errors

| Scenario | HTTP | Notes |
| --- | --- | --- |
| both `content` and `messages` missing/empty | `422` | model validation failed |
| missing `agent_id` | `422` | model validation failed |
| `messages` item missing `role`/`content` | `422` | model validation failed |
| `ttl_seconds` outside 1-604800 | `422` | model validation failed |
| `importance_score` outside 0-1 | `422` | model validation failed |
| field/body limits exceeded | `413` / `422` | body byte limit returns 413; field limits return 422 |
| internal database/service exception | `500` | generic error with a correlated request id |

> When Redis is unavailable after L1 commits, the request still returns HTTP 201
> with `persisted_to_l1=true`, `hot_cache_written=false`, and `appended_count=0`.
> A database failure never writes L0.

## Notes

- do not write runtime state as-is (`current_plan`, `tool_results`, full
  transcripts, etc.); write only content worth remembering in the short or long
  term;
- tune `importance_score` to business semantics: 0.8+ for explicit long-term
  preferences/key facts, ~0.5 for routine memories;
- when appending to the same session frequently, `messages` accumulate in the
  short-term buffer and the oldest are trimmed; keep the original transcript on
  your side if you need a complete audit trail;
- L0 is only a hot cache: after its TTL expires, the L1 master record remains
  (unless archived and later cleaned up by a future policy).
