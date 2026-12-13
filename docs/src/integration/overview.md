# Integration Overview

Mems stores, recalls, distills, and archives memories. The caller owns authorization, sessions, prompts, task state, and final answers. The project is experimental; integrations should follow the current API documentation.

## 1. Run the local service

Follow [Quick Start](../quick-start.md): start PostgreSQL, Redis, and Qdrant, initialize the database, then start the API. The default address is `http://localhost:8210`.

- `GET /v1/mems/health`: process liveness, without external dependency checks.
- `GET /v1/mems/status`: storage health and pipeline metrics; no LLM or embedding calls.
- `/docs`: interactive Swagger documentation.

Embedding powers vector retrieval. The LLM is optional: leaving `LLM_PROVIDER` empty disables new distilled knowledge. These providers have independent settings; see `.env.example`.

The API runs an Outbox worker by default. To experiment with a separate worker, set `OUTBOX_WORKER_ENABLED=false` and run `uv run python -m mems.worker`. The archive scheduler enqueues work at 03:00 daily by default. Multi-replica deployment still needs validation.

## 2. Design identity and partitions

| Field | Purpose | Recommendation |
| --- | --- | --- |
| `tenant_id` | Optional tenant boundary | Derive from trusted authentication context |
| `user_id` | Optional user boundary | Send explicitly in multi-user systems |
| `agent_id` | Agent boundary | Required; insufficient alone for multi-user isolation |
| `namespace` | Business path within identity | Use the same path for write/read, such as ["projects", "p1"] |
| `session_id` | Write-session provenance | Optional; not a recall filter |

Omitted tenant/user values match only NULL. An omitted namespace selects only the default partition, never other users or child paths. Shared memories require the shared owner's identity; a matching namespace cannot cross identity boundaries. The full canonical key is limited to 512 UTF-8 bytes.

Authorize first, then pass trusted identity and namespace values. Public memory APIs do not currently provide built-in authentication; apply it at a gateway or reverse proxy. Console Bearer authentication and scope settings are separate and do not authorize memory calls. See [Identity and Namespace](./identity-model.md).

## 3. Integrate the memory loop

A common order is recall before answering, then remember useful new material. Writing before recall is also supported.

```text
Need history → Recall → caller constructs prompt → generate answer
                                                       ↓
                                   select useful content → Remember
```

### Remember

```bash
curl -X POST http://localhost:8210/v1/memories \
  -H "Content-Type: application/json" \
  -d '{
    "tenant_id": "acme",
    "user_id": "user-42",
    "agent_id": "demo-agent",
    "session_id": "session-001",
    "namespace": ["projects", "p1"],
    "content": "I like Rust and prefer concise answers."
  }'
```

Success is HTTP 201 with a resource Location. `content` is the retrieval/distillation text; `messages` preserves structured source messages. When only messages are supplied, the server folds them into role-prefixed text. When both are supplied, content is the memory text. See [Remember](../api/write.md) for fields.

### Recall

```bash
curl -X POST http://localhost:8210/v1/memories/search \
  -H "Content-Type: application/json" \
  -d '{
    "tenant_id": "acme",
    "user_id": "user-42",
    "agent_id": "demo-agent",
    "namespace": ["projects", "p1"],
    "query": "What do I like?",
    "top_k": 5
  }'
```

Success is HTTP 200. The caller chooses content from `results` and sends it to its own model. Scores are not factual correctness. `top_k` limits count; `max_context_chars` limits whole-record content, with a default server cap of 32000 characters. Records that do not fit are skipped rather than truncated; empty results are valid.

## 4. Understand asynchronous processing

```text
Write request
  → commit L1 + Outbox in one SQL transaction
  → attempt L0 update (failure never rolls back L1)

Outbox worker
  → synchronize Qdrant vectors
  → distill by threshold or high importance when LLM is enabled
  → consume archive jobs, write L3, and mark L1 archived
```

Ordinary records trigger per-agent distillation once the global pending count reaches `DISTILL_THRESHOLD` (default 100). Records at `DISTILL_HIGH_IMPORTANCE_THRESHOLD` (default 0.8) directly enqueue a targeted batch, default one record. Both are background events: a successful write does not mean L2 is ready.

L0 is a TTL snapshot with a bounded per-session message buffer, not a complete conversation context. L1 retains original material; vectors are replicas. Archive jobs can move records older than `ARCHIVE_DAYS` (default 30) into JSONL. Archived L1 leaves online recall but remains readable by resource ID.

## 5. Choose a read operation

| Need | Endpoint | Result |
| --- | --- | --- |
| Find relevant memories for a question | `POST /v1/memories/search` | Ranked L0/L1/L2 candidates |
| Inspect one original record | `GET /v1/memories/{id}` | Exact-partition L1 resource, including archived records |
| Browse stored profiles and summaries | `GET /v1/knowledge` | Two independently paginated sections, without a model call |
| Reprocess archived sources | `POST /v1/redistillation-runs` | Synchronous result and durable run Location |
| Inspect a re-distillation run | `GET /v1/redistillation-runs/{id}` | Stored status and counts |

Search `source` distinguishes snapshots, originals, and distilled knowledge. `source_l1_ids` enables evidence tracing; `created_at` has source-specific meanings. Search does not return confidence separately or add stored confidence, intent, or freshness to ranking. See [Recall](../api/query.md) for precise behavior.

Stored summaries describe their sources; they are not a complete user overview. Prefer [knowledge reads](../api/knowledge-read.md) for profile browsing or display.

## 6. Re-distill manually

After a model or extraction-pipeline change, explicitly [re-distill](../api/redistill.md) the same partition's L3 originals through current extraction and reconciliation. Deduplication uses content, model, pipeline, and context fingerprints. A model change never schedules the task automatically.

This is a knowledge operation, not a database upgrade. Development resets delete archives; see [database lifecycle](../development/database.md) after schema changes.

## 7. Troubleshoot and validate

| Symptom | Check first |
| --- | --- |
| Startup rejects the database | Initialization; reset development state if incompatible |
| Write succeeds but vectors are absent | Outbox worker and failed events |
| No L2 knowledge | LLM_PROVIDER/model settings, threshold, and worker state |
| Empty recall | Exact identity/namespace, lexical overlap, vector sync |
| Re-distillation skips sources | Archive availability and the four deduplication fingerprints |
| Users share unexpected data | Caller identity reuse and business authorization |

Responses include `X-Request-ID` for JSON-log correlation. Raw memories and model content are omitted by default. `LOG_HTTP_BODY_ENABLED=true` logs truncated JSON bodies, which can still include memory text. Console response bodies are always excluded.

Before integrating, verify exact partition matching, caller authorization, a running worker, and handling of nullable fields. Automated fake-provider tests do not replace evaluation on real models and representative data.
